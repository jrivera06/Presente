"""Servicio de Recursos Humanos: personas, jornadas, reportes y firmas pendientes.

Lo usan el portal de RH (/rh) y la línea de comandos, para que ambas apliquen las mismas reglas.

Reglas clave:
- Las personas no se borran: se dan de baja (active=False). Retención mínima de 5 años.
- La jornada de cada persona tiene historial con fecha de vigencia (EmployeeSchedule). Un cambio
  de horario no altera periodos anteriores, y no puede empezar dentro de un periodo ya firmado.
- Una jornada que ya está asignada a alguien no se edita (se duplica y se reasigna con vigencia).
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from presente import audit
from presente.models import (
    SYSTEM_ROLES,
    Amendment,
    Employee,
    EmployeeSchedule,
    PeriodType,
    Punch,
    PunchKind,
    Role,
    Statement,
    StatementStatus,
    Status,
    WorkSchedule,
)
from presente.rules.policy import policy_for_year
from presente.security import hash_password
from presente.services.authority import (
    HR_CODE,
    SIS_CODE,
    SYSTEM_CODES,
    approvers_for,
    supervisor_available,
    would_create_cycle,
)

DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
DIAS_CORTOS = ["L", "M", "Mi", "J", "V", "S", "D"]
TIPO_CHECADA = {PunchKind.IN: "Entrada", PunchKind.BREAK_START: "Sale a comer",
                PunchKind.BREAK_END: "Regresa de comer", PunchKind.OUT: "Salida"}
MIN_PASSWORD = 12


class HRError(ValueError):
    pass


def hm(minutes: int) -> str:
    sign = "-" if minutes < 0 else ""
    minutes = abs(int(minutes))
    return f"{sign}{minutes // 60}:{minutes % 60:02d}"


def hours(minutes: int) -> str:
    return f"{minutes / 60:.2f}"


# ============================================================== Jornadas

def schedule_label(s: WorkSchedule | None) -> str:
    if s is None:
        return "Sin jornada"
    days = ",".join(DIAS_CORTOS[d] for d in sorted(s.weekday_set))
    meal = (f", comida {s.meal_start:%H:%M} ({s.meal_minutes} min"
            f"{', pagada' if s.meal_counts_as_work else ''})") if s.meal_start else ""
    return f"{s.name}: {days} {s.start_time:%H:%M}-{s.end_time:%H:%M}{meal}"


def weekly_minutes(s: WorkSchedule) -> int:
    from presente.services.timesheet import schedule_spec

    spec = schedule_spec(s)
    monday = date(2027, 1, 4)
    return sum(spec.scheduled_minutes(monday + timedelta(days=i)) for i in range(7))


def schedule_warnings(s: WorkSchedule, year: int | None = None) -> list[str]:
    year = year or max(date.today().year, 2027)
    pol = policy_for_year(year)
    mins = weekly_minutes(s)
    out = []
    if mins > pol.weekly_ordinary_max_h * 60:
        out.append(f"La jornada suma {hm(mins)} h por semana y el máximo legal en {year} es "
                   f"{pol.weekly_ordinary_max_h} h.")
    return out


def _validate_schedule(name: str, weekdays: set[int], start: time, end: time,
                       meal_start: time | None, meal_minutes: int) -> None:
    if not name.strip():
        raise HRError("Escribe un nombre para la jornada.")
    if not weekdays or not weekdays <= set(range(7)):
        raise HRError("Selecciona al menos un día laborable.")
    if start == end:
        raise HRError("La hora de entrada y la de salida no pueden ser iguales.")
    if meal_start is not None and not (0 < meal_minutes <= 180):
        raise HRError("La comida debe durar entre 1 y 180 minutos.")


def schedule_in_use(session: Session, schedule_id: int) -> bool:
    return bool(session.scalar(select(func.count(EmployeeSchedule.id)).where(
        EmployeeSchedule.schedule_id == schedule_id))) or bool(session.scalar(
            select(func.count(Employee.id)).where(Employee.schedule_id == schedule_id)))


def create_schedule(session: Session, *, name: str, weekdays: set[int], start: time, end: time,
                    meal_start: time | None, meal_minutes: int = 60,
                    meal_counts_as_work: bool = False, actor: str) -> WorkSchedule:
    _validate_schedule(name, weekdays, start, end, meal_start, meal_minutes)
    if session.scalar(select(WorkSchedule.id).where(WorkSchedule.name == name.strip())):
        raise HRError(f"Ya existe una jornada llamada '{name.strip()}'.")
    s = WorkSchedule(name=name.strip(), weekdays=",".join(str(d) for d in sorted(weekdays)),
                     start_time=start, end_time=end, meal_start=meal_start,
                     meal_minutes=meal_minutes, meal_counts_as_work=meal_counts_as_work)
    session.add(s)
    session.flush()
    audit.record(session, actor=actor, action="schedule.create", entity="schedule",
                 entity_id=s.id, payload={"label": schedule_label(s)})
    return s


def update_schedule(session: Session, s: WorkSchedule, *, name: str, weekdays: set[int],
                    start: time, end: time, meal_start: time | None, meal_minutes: int,
                    meal_counts_as_work: bool, actor: str) -> WorkSchedule:
    if schedule_in_use(session, s.id):
        raise HRError("Esta jornada ya está asignada: para no alterar cálculos anteriores no se "
                      "edita. Duplícala, ajusta la copia y asígnala con fecha de vigencia.")
    _validate_schedule(name, weekdays, start, end, meal_start, meal_minutes)
    other = session.scalar(select(WorkSchedule).where(WorkSchedule.name == name.strip()))
    if other is not None and other.id != s.id:
        raise HRError(f"Ya existe una jornada llamada '{name.strip()}'.")
    before = schedule_label(s)
    s.name, s.weekdays = name.strip(), ",".join(str(d) for d in sorted(weekdays))
    s.start_time, s.end_time, s.meal_start = start, end, meal_start
    s.meal_minutes, s.meal_counts_as_work = meal_minutes, meal_counts_as_work
    audit.record(session, actor=actor, action="schedule.update", entity="schedule",
                 entity_id=s.id, payload={"before": before, "after": schedule_label(s)})
    return s


def duplicate_schedule(session: Session, s: WorkSchedule, new_name: str, actor: str) -> WorkSchedule:
    return create_schedule(session, name=new_name, weekdays=s.weekday_set, start=s.start_time,
                           end=s.end_time, meal_start=s.meal_start, meal_minutes=s.meal_minutes,
                           meal_counts_as_work=s.meal_counts_as_work, actor=actor)


# ============================================================== Historial de jornada

def schedule_history(session: Session, emp_id: int) -> list[EmployeeSchedule]:
    return list(session.scalars(select(EmployeeSchedule).where(
        EmployeeSchedule.employee_id == emp_id).order_by(EmployeeSchedule.valid_from)))


def schedule_resolver(session: Session, emp: Employee):
    """Función día -> WorkSchedule vigente (o None)."""
    hist = schedule_history(session, emp.id)
    if not hist:
        current = emp.schedule
        return lambda _d: current

    def resolve(d: date) -> WorkSchedule | None:
        chosen = None
        for h in hist:
            if h.valid_from <= d:
                chosen = h.schedule
            else:
                break
        return chosen

    return resolve


def schedule_on(session: Session, emp: Employee, day: date) -> WorkSchedule | None:
    return schedule_resolver(session, emp)(day)


def next_schedule(session: Session, emp: Employee, today: date) -> tuple[WorkSchedule, date] | None:
    """Próxima jornada programada (vigencia futura), si la hay."""
    for h in schedule_history(session, emp.id):
        if h.valid_from > today and h.schedule is not None:
            return h.schedule, h.valid_from
    return None


def last_signed_day(session: Session, emp_id: int) -> date | None:
    return session.scalar(select(func.max(Statement.period_end)).where(
        Statement.employee_id == emp_id, Statement.status == StatementStatus.SIGNED))


def assign_schedule(session: Session, emp: Employee, schedule: WorkSchedule | None,
                    valid_from: date, actor: str, today: date | None = None) -> EmployeeSchedule:
    today = today or date.today()
    if emp.code in SYSTEM_CODES or emp.role in SYSTEM_ROLES:
        raise HRError("Las cuentas de sistema (Recursos Humanos, Sistemas) no llevan jornada.")
    signed = last_signed_day(session, emp.id)
    if signed is not None and valid_from <= signed:
        raise HRError(f"El periodo hasta {signed:%d/%m/%Y} ya está firmado por ambas partes: la "
                      f"nueva jornada puede regir a partir del {signed + timedelta(days=1):%d/%m/%Y}.")
    row = session.scalar(select(EmployeeSchedule).where(
        EmployeeSchedule.employee_id == emp.id, EmployeeSchedule.valid_from == valid_from))
    if row is None:
        if not schedule_history(session, emp.id) and emp.schedule_id is not None \
                and valid_from > date(2000, 1, 1):
            # Conserva la jornada que tenía antes del primer cambio registrado.
            session.add(EmployeeSchedule(employee_id=emp.id, schedule_id=emp.schedule_id,
                                         valid_from=date(2000, 1, 1), created_by="sistema"))
        row = EmployeeSchedule(employee_id=emp.id, valid_from=valid_from, created_by=actor)
        session.add(row)
    before = row.schedule_id
    row.schedule_id = schedule.id if schedule else None
    session.flush()
    session.expire(emp)
    current = schedule_on(session, emp, today)
    emp.schedule_id = current.id if current else None
    audit.record(session, actor=actor, action="employee.schedule", entity="employee",
                 entity_id=emp.id, payload={"from": valid_from, "before": before,
                                            "after": row.schedule_id})
    return row


# ============================================================== Personas

def _check_supervisor(session: Session, emp: Employee | None, sup_id: int | None) -> Employee | None:
    if sup_id is None:
        return None
    sup = session.get(Employee, sup_id)
    if sup is None or not sup.active:
        raise HRError("El supervisor seleccionado no existe o está dado de baja.")
    if sup.role != Role.SUPERVISOR:
        raise HRError(f"{sup.full_name} no tiene rol de supervisor.")
    if emp is not None:
        if sup.id == emp.id:
            raise HRError("Una persona no puede ser su propio supervisor.")
        if would_create_cycle(emp, sup):
            raise HRError(f"{sup.full_name} depende de {emp.full_name}: se formaría una cadena circular.")
    return sup


def _check_unique(session: Session, emp_id: int | None, code: str | None, email: str,
                  entra_id: str | None) -> None:
    conds = [Employee.email == email]
    if code:
        conds.append(Employee.code == code)
    if entra_id:
        conds.append(Employee.entra_object_id == entra_id)
    dup = session.scalar(select(Employee).where(or_(*conds), Employee.id != (emp_id or -1)))
    if dup:
        raise HRError("Ya existe una persona con ese código, correo o ID de Entra "
                      f"({dup.code}, {dup.email}).")


def create_employee(session: Session, *, code: str, name: str, email: str, role: Role,
                    supervisor_id: int | None = None, schedule_id: int | None = None,
                    valid_from: date | None = None, entra_id: str | None = None,
                    password: str | None = None, actor: str) -> Employee:
    code, name, email = code.strip(), name.strip(), email.strip().lower()
    entra_id = (entra_id or "").strip() or None
    if not code or not name or "@" not in email:
        raise HRError("Código, nombre y un correo válido son obligatorios.")
    _check_unique(session, None, code, email, entra_id)
    sup = _check_supervisor(session, None, supervisor_id)
    if password and len(password) < MIN_PASSWORD:
        raise HRError(f"La contraseña debe tener al menos {MIN_PASSWORD} caracteres.")
    emp = Employee(code=code, full_name=name, email=email, role=role,
                   supervisor_id=sup.id if sup else None, entra_object_id=entra_id,
                   password_hash=hash_password(password) if password else None)
    session.add(emp)
    session.flush()
    audit.record(session, actor=actor, action="employee.create", entity="employee",
                 entity_id=emp.id, payload={"code": code, "role": role, "email": email})
    if schedule_id:
        sch = session.get(WorkSchedule, schedule_id)
        if sch is None:
            raise HRError("La jornada seleccionada no existe.")
        assign_schedule(session, emp, sch, valid_from or date.today(), actor)
    return emp


def update_employee(session: Session, emp: Employee, *, name: str, email: str, role: Role,
                    supervisor_id: int | None, entra_id: str | None, actor: str) -> Employee:
    name, email = name.strip(), email.strip().lower()
    entra_id = (entra_id or "").strip() or None
    if not name or "@" not in email:
        raise HRError("Nombre y un correo válido son obligatorios.")
    if emp.code == HR_CODE and role != Role.ADMIN:
        raise HRError("La cuenta de Recursos Humanos siempre es administrador.")
    if emp.code == SIS_CODE or emp.role == Role.SYSTEMS or role == Role.SYSTEMS:
        raise HRError("La cuenta de Sistemas se administra desde el módulo de Sistemas.")
    _check_unique(session, emp.id, None, email, entra_id)
    if emp.role == Role.SUPERVISOR and role != Role.SUPERVISOR and team_size(session, emp.id):
        raise HRError("Esta persona tiene equipo a cargo: reasígnalo antes de cambiarle el rol.")
    sup = _check_supervisor(session, emp, supervisor_id)
    before = {"name": emp.full_name, "email": emp.email, "role": emp.role,
              "supervisor_id": emp.supervisor_id, "entra": emp.entra_object_id}
    emp.full_name, emp.email, emp.role = name, email, role
    emp.supervisor_id = sup.id if sup else None
    emp.entra_object_id = entra_id
    audit.record(session, actor=actor, action="employee.update", entity="employee",
                 entity_id=emp.id, payload={"before": before, "after": {
                     "name": name, "email": email, "role": role,
                     "supervisor_id": emp.supervisor_id, "entra": entra_id}})
    return emp


def team_size(session: Session, sup_id: int) -> int:
    return session.scalar(select(func.count(Employee.id)).where(
        Employee.supervisor_id == sup_id, Employee.active.is_(True))) or 0


def set_active(session: Session, emp: Employee, active: bool, actor: str) -> Employee:
    if emp.code in SYSTEM_CODES and not active:
        raise HRError("Las cuentas de sistema (Recursos Humanos, Sistemas) no se pueden dar de baja.")
    if not active and team_size(session, emp.id):
        raise HRError("Esta persona tiene equipo a cargo: reasígnalo antes de darla de baja.")
    emp.active = active
    audit.record(session, actor=actor, action="employee.activate" if active else "employee.deactivate",
                 entity="employee", entity_id=emp.id, payload={})
    return emp


def set_password(session: Session, emp: Employee, password: str, actor: str,
                 force_change: bool = True) -> None:
    """Otra persona asigna la contraseña: por defecto se obliga a cambiarla al entrar."""
    from presente.services.accounts import AccountError, set_password_by_admin

    if emp.code == SIS_CODE or emp.role == Role.SYSTEMS:
        raise HRError("La contraseña de Sistemas se cambia desde el módulo de Sistemas.")
    try:
        set_password_by_admin(session, emp, password, actor, force_change=force_change)
    except AccountError as exc:
        raise HRError(str(exc)) from None


def set_away(session: Session, emp: Employee, until: date | None, actor: str) -> None:
    before = emp.away_until
    emp.away_until = until
    audit.record(session, actor=actor, action="employee.away", entity="employee",
                 entity_id=emp.id, payload={"before": before, "after": until})


# ============================================================== Reportes

@dataclass
class OvertimeRow:
    employee: Employee
    supervisor: str
    worked_min: int = 0
    ordinary_min: int = 0
    ot_double_min: int = 0
    ot_triple_min: int = 0
    ot_over_limit_min: int = 0
    ot_unauthorized_min: int = 0
    days_with_ot: int = 0
    days_with_anomalies: int = 0


def _period_days(session: Session, emp: Employee, start: date, end: date, tz: ZoneInfo):
    """Días calculados de [start, end]; los topes semanales se cuentan desde el lunes."""
    from presente.services.timesheet import compute

    week_start = start - timedelta(days=start.weekday())
    summary = compute(session, emp, week_start, end, tz)
    return [d for d in summary.days if start <= d.day <= end]


def overtime_report(session: Session, start: date, end: date, tz: ZoneInfo,
                    supervisor_id: int | None = None) -> list[OvertimeRow]:
    if end < start:
        raise HRError("La fecha final no puede ser anterior a la inicial.")
    if (end - start).days > 186:
        raise HRError("El rango máximo es de 6 meses.")
    q = select(Employee).where(Employee.role.not_in(SYSTEM_ROLES)).order_by(Employee.full_name)
    if supervisor_id:
        q = q.where(Employee.supervisor_id == supervisor_id)
    rows = []
    for emp in session.scalars(q):
        days = _period_days(session, emp, start, end, tz)
        r = OvertimeRow(employee=emp, supervisor=emp.supervisor.full_name if emp.supervisor else "-")
        for d in days:
            r.worked_min += d.worked_min
            r.ordinary_min += d.ordinary_min
            r.ot_double_min += d.ot_double_min
            r.ot_triple_min += d.ot_triple_min
            r.ot_over_limit_min += d.ot_over_limit_min
            r.ot_unauthorized_min += d.ot_unauthorized_min
            r.days_with_ot += 1 if d.ot_authorized_min else 0
            r.days_with_anomalies += 1 if d.anomalies else 0
        if emp.active or r.worked_min:
            rows.append(r)
    return rows


@dataclass
class KardexDay:
    day: date
    weekday: str
    schedule: str
    punches: list[tuple[str, str, bool]] = field(default_factory=list)  # (tipo, hora, es_enmienda)
    worked_min: int = 0
    ordinary_min: int = 0
    ot_double_min: int = 0
    ot_triple_min: int = 0
    ot_unauthorized_min: int = 0
    anomalies: list[str] = field(default_factory=list)


@dataclass
class Kardex:
    employee: Employee
    start: date
    end: date
    days: list[KardexDay]
    statements: list[Statement]
    amendments: list[Amendment]

    def total(self, attr: str) -> int:
        return sum(getattr(d, attr) for d in self.days)


def kardex(session: Session, emp: Employee, start: date, end: date, tz: ZoneInfo) -> Kardex:
    if end < start:
        raise HRError("La fecha final no puede ser anterior a la inicial.")
    if (end - start).days > 400:
        raise HRError("El rango máximo del kardex es de 13 meses.")
    calc = {d.day: d for d in _period_days(session, emp, start, end, tz)}
    resolve = schedule_resolver(session, emp)
    a = datetime.combine(start, time(0), tzinfo=tz)
    b = datetime.combine(end + timedelta(days=1), time(0), tzinfo=tz)
    punches = session.scalars(select(Punch).where(
        Punch.employee_id == emp.id, Punch.ts >= a, Punch.ts < b).order_by(Punch.ts)).all()
    by_day: dict[date, list[Punch]] = {}
    for p in punches:
        by_day.setdefault(p.ts.astimezone(tz).date(), []).append(p)
    days = []
    d = start
    while d <= end:
        c = calc.get(d)
        sch = resolve(d)
        kd = KardexDay(day=d, weekday=DIAS[d.weekday()],
                       schedule=(f"{sch.start_time:%H:%M}-{sch.end_time:%H:%M}"
                                 if sch and d.weekday() in sch.weekday_set else "Descanso"))
        for p in by_day.get(d, []):
            kd.punches.append((TIPO_CHECADA[p.kind], f"{p.ts.astimezone(tz):%H:%M}",
                               p.source == "amendment"))
        if c:
            kd.worked_min, kd.ordinary_min = c.worked_min, c.ordinary_min
            kd.ot_double_min, kd.ot_triple_min = c.ot_double_min, c.ot_triple_min
            kd.ot_unauthorized_min = c.ot_unauthorized_min
            kd.anomalies = [x for x in c.anomalies
                            if not (x == "Sin registros en día laborable" and d >= date.today())]
        days.append(kd)
        d += timedelta(days=1)
    statements = list(session.scalars(select(Statement).where(
        Statement.employee_id == emp.id, Statement.period_end >= start,
        Statement.period_start <= end, Statement.status != StatementStatus.SUPERSEDED).order_by(
            Statement.period_start, Statement.period_type)))
    amendments = list(session.scalars(select(Amendment).where(
        Amendment.employee_id == emp.id, Amendment.requested_ts >= a,
        Amendment.requested_ts < b).order_by(Amendment.requested_ts)))
    return Kardex(employee=emp, start=start, end=end, days=days, statements=statements,
                  amendments=amendments)


@dataclass
class PendingSignature:
    statement: Statement
    employee: Employee
    waiting_for: str  # "employee" | "employer" | "disputed"
    who: str
    days_pending: int


def pending_signatures(session: Session, today: date | None = None) -> list[PendingSignature]:
    today = today or date.today()
    out = []
    q = select(Statement).where(Statement.status.in_([
        StatementStatus.PENDING_EMPLOYEE, StatementStatus.PENDING_EMPLOYER,
        StatementStatus.DISPUTED])).order_by(Statement.period_start)
    for st in session.scalars(q):
        emp = session.get(Employee, st.employee_id)
        if emp is None:
            continue
        since = st.period_end + timedelta(days=1)  # días desde que cerró el periodo
        if st.status == StatementStatus.PENDING_EMPLOYEE:
            kind, who = "employee", emp.full_name
        elif st.status == StatementStatus.PENDING_EMPLOYER:
            kind = "employer"
            sup = supervisor_available(emp, today)
            if sup:
                who = sup.full_name
            else:
                names = [a.full_name for a in approvers_for(session, emp, today)]
                who = ("Recursos Humanos" if names in ([], ["Recursos Humanos"])
                       else "Recursos Humanos (" + ", ".join(names) + ")")
        else:
            kind, who = "disputed", "Revisar inconformidad con la persona y su jefe"
        out.append(PendingSignature(statement=st, employee=emp, waiting_for=kind, who=who,
                                    days_pending=max((today - since).days, 0)))
    return out


def generate_statements(session: Session, ptype: PeriodType, ref: date, tz: ZoneInfo,
                        actor: str) -> int:
    from presente.services import statements

    n = 0
    for emp in session.scalars(select(Employee).where(Employee.active.is_(True),
                                                      Employee.role.not_in(SYSTEM_ROLES))):
        if schedule_on(session, emp, ref) is None:
            continue
        statements.generate(session, emp, ptype, ref, tz, actor=actor)
        n += 1
    return n


def pending_requests(session: Session) -> dict[str, int]:
    from presente.models import OvertimeAuthorization

    return {
        "amendments": session.scalar(select(func.count(Amendment.id)).where(
            Amendment.status == Status.PENDING)) or 0,
        "overtime": session.scalar(select(func.count(OvertimeAuthorization.id)).where(
            OvertimeAuthorization.status == Status.PENDING)) or 0,
    }


# ============================================================== CSV para Excel

def to_csv(headers: list[str], rows: list[list]) -> bytes:
    """CSV UTF-8 con BOM para que Excel en español abra bien acentos y columnas."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(headers)
    for r in rows:
        w.writerow(["" if v is None else v for v in r])
    return ("﻿" + buf.getvalue()).encode("utf-8")


def overtime_csv(rows: list[OvertimeRow], start: date, end: date) -> bytes:
    headers = ["Código", "Nombre", "Supervisor", "Desde", "Hasta", "Horas trabajadas",
               "Horas ordinarias", "Extra dobles (h)", "Extra triples (h)",
               "Rebasa tope legal (h)", "Fuera de jornada sin autorizar (h)",
               "Días con extra", "Días con observaciones"]
    data = [[r.employee.code, r.employee.full_name, r.supervisor, start.isoformat(),
             end.isoformat(), hours(r.worked_min), hours(r.ordinary_min),
             hours(r.ot_double_min), hours(r.ot_triple_min), hours(r.ot_over_limit_min),
             hours(r.ot_unauthorized_min), r.days_with_ot, r.days_with_anomalies] for r in rows]
    return to_csv(headers, data)


def kardex_csv(k: Kardex) -> bytes:
    headers = ["Código", "Nombre", "Fecha", "Día", "Horario", "Checadas",
               "Horas trabajadas", "Horas ordinarias", "Extra dobles (h)", "Extra triples (h)",
               "Fuera de jornada sin autorizar (h)", "Observaciones"]
    data = [[k.employee.code, k.employee.full_name, d.day.isoformat(), d.weekday, d.schedule,
             "; ".join(f"{t} {h}{' (enmienda)' if a else ''}" for t, h, a in d.punches),
             hours(d.worked_min), hours(d.ordinary_min), hours(d.ot_double_min),
             hours(d.ot_triple_min), hours(d.ot_unauthorized_min), "; ".join(d.anomalies)]
            for d in k.days]
    return to_csv(headers, data)


def pending_csv(items: list[PendingSignature]) -> bytes:
    labels = {"employee": "Persona trabajadora", "employer": "Patrón (jefe o RH)",
              "disputed": "Inconformidad"}
    headers = ["Código", "Nombre", "Periodo", "Desde", "Hasta", "Versión", "Falta firma de",
               "Quién", "Días pendiente"]
    data = [[p.employee.code, p.employee.full_name,
             "Semanal" if p.statement.period_type == PeriodType.WEEK else "Quincenal",
             p.statement.period_start.isoformat(), p.statement.period_end.isoformat(),
             p.statement.version, labels[p.waiting_for], p.who, p.days_pending] for p in items]
    return to_csv(headers, data)
