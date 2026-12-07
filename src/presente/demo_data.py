"""Datos de prueba realistas (100 % ficticios) para probar Presente de punta a punta.

Escenario:
- 2 supervisores y 10 personas en 2 equipos de 5, correos @demo.presente.test.
- 9 semanas completas de checadas (unos 2 meses) que terminan el domingo anterior a `today`:
  retardos, salidas tarde sin autorizar, checadas olvidadas, una falta, tiempo extra autorizado.
  El equipo A checa en Teams Turnos y el B en un reloj checador.
- Una persona cambia de jornada a mitad del periodo (vigencia).
- Resúmenes semanales y quincenales; los periodos anteriores quedan firmados por ambas partes.
- El supervisor del equipo B está **de vacaciones**: Recursos Humanos debe validar en su lugar.
  Cada persona del equipo B deja al menos 2 pendientes a RH (firmas, enmiendas o tiempo extra).
- El equipo A tiene pendientes para su supervisora, y una persona sin firmar su última semana.

No borra ni modifica datos existentes: se niega a correr si ya hay datos de prueba.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from presente.ingest.base import RawPunch
from presente.ingest.service import import_from_source
from presente.models import (
    Amendment,
    Employee,
    OvertimeAuthorization,
    PeriodType,
    PunchKind,
    Role,
    Statement,
    StatementStatus,
    Status,
    WorkSchedule,
)
from presente.services import hr, statements
from presente.services import workflow as wf
from presente.services.authority import ensure_hr_account
from presente.services.timesheet import fortnight_bounds

DOMAIN = "demo.presente.test"
# Contraseña común SOLO para cuentas ficticias de prueba (@demo.presente.test).
PASSWORD = "PruebaPresente-2026"  # noqa: S105
SEED = 2026

SUPERVISORS = [("S101", "Mariana Torres", "A"), ("S102", "Roberto Salinas", "B")]
EMPLOYEES = [
    ("E101", "Ana López", "A"), ("E102", "Bruno Castillo", "A"), ("E103", "Carla Méndez", "A"),
    ("E104", "Diego Herrera", "A"), ("E105", "Elena Vargas", "A"),
    ("E106", "Fernando Ríos", "B"), ("E107", "Gabriela Núñez", "B"), ("E108", "Hugo Paredes", "B"),
    ("E109", "Isabel Cruz", "B"), ("E110", "Jorge Medina", "B"),
]
MATUTINA = {"E104", "E109"}          # jornada matutina desde el inicio
CAMBIA_A_MATUTINA = "E103"           # cambia de Oficina a Matutina a mitad del periodo
FALTA = ("E108", 3)                  # (persona, semana) con un día sin registros


class DemoError(RuntimeError):
    pass


@dataclass
class DemoSummary:
    start: date
    end: date
    people: int = 0
    punches: int = 0
    statements: int = 0
    signed: int = 0
    pending_hr: dict[str, list[str]] = field(default_factory=dict)
    pending_sup: dict[str, list[str]] = field(default_factory=dict)
    accounts: list[tuple[str, str, str, str]] = field(default_factory=list)


def _email(name: str) -> str:
    import unicodedata

    base = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    first, last = base.split()[0], base.split()[-1]
    return f"{first}.{last}@{DOMAIN}"


class _Source:
    ref_type = "code"

    def __init__(self, name: str, punches: list[RawPunch]):
        self.name, self._p, self.rejected = name, punches, []

    def read(self):
        return self._p


def generate(session: Session, *, today: date, tz: ZoneInfo, actor: str = "datos-prueba") -> DemoSummary:
    if session.scalar(select(Employee.id).where(Employee.email.like(f"%@{DOMAIN}"))):
        raise DemoError("Ya existen datos de prueba (@demo.presente.test). Para generarlos de nuevo, "
                        "restaura el respaldo que se sacó antes de crearlos.")
    rnd = random.Random(SEED)  # noqa: S311 (horarios ficticios reproducibles, no criptografía)
    end = today - timedelta(days=today.weekday() + 1)        # domingo anterior
    start = end - timedelta(days=9 * 7 - 1)                   # lunes, 9 semanas antes
    switch_day = start + timedelta(days=6 * 7)                # inicio de la semana 7
    vacation_start = end - timedelta(days=6)                  # lunes de la última semana
    s = DemoSummary(start=start, end=end)

    rh, _ = ensure_hr_account(session, "rh@presente.local")

    # ------------------------------------------------------------ jornadas
    def schedule(name: str, **kw) -> WorkSchedule:
        found = session.scalar(select(WorkSchedule).where(WorkSchedule.name == name))
        return found or hr.create_schedule(session, name=name, actor=actor, **kw)

    oficina = schedule("Oficina demo", weekdays={0, 1, 2, 3, 4}, start=time(9), end=time(18),
                       meal_start=time(14), meal_minutes=60)
    matutina = schedule("Matutina demo", weekdays={0, 1, 2, 3, 4}, start=time(7), end=time(15),
                        meal_start=time(11), meal_minutes=30, meal_counts_as_work=True)

    # ------------------------------------------------------------ personas
    people: dict[str, Employee] = {}
    sups: dict[str, Employee] = {}
    for code, name, team in SUPERVISORS:
        e = hr.create_employee(session, code=code, name=name, email=_email(name),
                               role=Role.SUPERVISOR, schedule_id=oficina.id, valid_from=start,
                               password=PASSWORD, actor=actor)
        e.must_change_password = False
        people[code], sups[team] = e, e
    for code, name, team in EMPLOYEES:
        sch = matutina if code in MATUTINA else oficina
        e = hr.create_employee(session, code=code, name=name, email=_email(name),
                               role=Role.EMPLOYEE, supervisor_id=sups[team].id, schedule_id=sch.id,
                               valid_from=start, password=PASSWORD, actor=actor,
                               entra_id=f"00000000-0000-4000-8000-{int(code[1:]):012d}"
                               if team == "A" else None)
        e.must_change_password = False
        people[code] = e
    hr.assign_schedule(session, people[CAMBIA_A_MATUTINA], matutina, switch_day, actor, today=today)
    session.flush()
    s.people = len(people)
    team_of = {c: t for c, _, t in SUPERVISORS + EMPLOYEES}

    # ------------------------------------------------------------ checadas
    def at(d: date, t: time, minutes: int) -> datetime:
        return datetime.combine(d, t, tzinfo=tz) + timedelta(minutes=minutes)

    by_source: dict[str, list[RawPunch]] = {"teams_shifts": [], "zkteco": []}
    forgotten: list[tuple[str, date, PunchKind, datetime]] = []   # checadas olvidadas
    overtime: list[tuple[str, date, int]] = []                    # tiempo extra trabajado
    for code, emp in people.items():
        week_ot = {}
        d = start
        while d <= end:
            sch = hr.schedule_on(session, emp, d)
            week = (d - start).days // 7
            if sch is None or d.weekday() not in sch.weekday_set:
                d += timedelta(days=1)
                continue
            if (code, week) == FALTA and d.weekday() == 2:
                d += timedelta(days=1)
                continue
            late = rnd.random() < 0.06
            t_in = at(d, sch.start_time, rnd.randint(15, 35) if late else rnd.randint(-12, 6))
            b_start = at(d, sch.meal_start, rnd.randint(0, 10))
            b_end = b_start + timedelta(minutes=sch.meal_minutes + rnd.randint(-3, 6))
            roll = rnd.random()
            n_ot = week_ot.get(week, 0)
            if roll < 0.10 and n_ot < 2 and d.weekday() < 4:           # tiempo extra (2 h)
                t_out = at(d, sch.end_time, rnd.randint(118, 128))
                overtime.append((code, d, 120))
                week_ot[week] = n_ot + 1
            elif roll < 0.16:                                           # se queda sin autorización
                t_out = at(d, sch.end_time, rnd.randint(35, 70))
            else:
                t_out = at(d, sch.end_time, rnd.randint(0, 14))
            kinds = [(t_in, PunchKind.IN), (b_start, PunchKind.BREAK_START),
                     (b_end, PunchKind.BREAK_END), (t_out, PunchKind.OUT)]
            if rnd.random() < 0.025:                                    # olvidó checar salida
                forgotten.append((code, d, PunchKind.OUT, t_out))
                kinds = kinds[:3]
            src = "teams_shifts" if team_of[code] == "A" else "zkteco"
            for ts, k in kinds:
                by_source[src].append(RawPunch(code, ts, k, f"demo:{code}:{ts:%Y%m%d%H%M}:{k}"))
            d += timedelta(days=1)

    # Pendientes garantizados en la última semana (equipo B → RH; equipo A → su supervisora).
    last_mon = vacation_start
    must_forget = [("E107", last_mon + timedelta(days=1)), ("E110", last_mon + timedelta(days=3)),
                   ("E103", last_mon + timedelta(days=2))]
    for code, d in must_forget:
        if not any(f[0] == code and f[1] == d for f in forgotten):
            sch = hr.schedule_on(session, people[code], d)
            t_out = at(d, sch.end_time, 4)
            forgotten.append((code, d, PunchKind.OUT, t_out))
            src = "teams_shifts" if team_of[code] == "A" else "zkteco"
            by_source[src] = [p for p in by_source[src]
                              if not (p.employee_ref == code and p.kind == PunchKind.OUT
                                      and p.ts.astimezone(tz).date() == d)]
    for name, punches in by_source.items():
        r = import_from_source(session, _Source(name, punches), tz=tz, actor=f"{actor}:{name}")
        s.punches += r.imported

    # ------------------------------------------------------------ tiempo extra autorizado
    pending_ot = [("E106", last_mon + timedelta(days=1)), ("E108", last_mon + timedelta(days=2)),
                  ("E101", last_mon + timedelta(days=3))]
    for code, d, minutes in overtime:
        emp = people[code]
        if (code, d) in pending_ot or d >= vacation_start and team_of[code] == "B":
            continue
        approver = emp.supervisor or rh
        ot = wf.request_overtime(session, employee=emp, requested_by=approver, day=d, minutes=minutes,
                                 reason="Cierre de mes / entrega", employee_accepted=True)
        try:
            wf.decide_overtime(session, ot=ot, approver=approver, approve=True, tz=tz)
        except wf.WorkflowError:
            wf.decide_overtime(session, ot=ot, approver=approver, approve=False, tz=tz)
    for code, d in pending_ot:                                   # solicitudes sin resolver
        emp = people[code]
        wf.request_overtime(session, employee=emp, requested_by=emp, day=d, minutes=90,
                            reason="Pendiente de cierre semanal", employee_accepted=True)

    # ------------------------------------------------------------ checadas olvidadas (enmiendas)
    pending_codes = {c for c, _ in must_forget}
    for code, d, kind, ts in forgotten:
        emp = people[code]
        am = wf.request_amendment(session, employee=emp, requested_by=emp, kind=kind, ts=ts,
                                  reason="Olvidé checar mi salida")
        last_week = d >= vacation_start
        if last_week and code in pending_codes:
            continue                                             # queda pendiente
        approver = emp.supervisor if emp.supervisor else rh
        wf.decide_amendment(session, amendment=am, approver=approver, approve=True,
                            note="Confirmado con la persona")
    session.flush()

    # ------------------------------------------------------------ resúmenes y firmas
    weeks = [start + timedelta(days=7 * i) for i in range(9)]
    fortnights = []
    ref = start
    while ref <= end:
        a, b = fortnight_bounds(ref)
        if b <= end and (a, b) not in fortnights:
            fortnights.append((a, b))
        ref = b + timedelta(days=1)
    all_st: list[Statement] = []
    for emp in people.values():
        for w in weeks:
            all_st.append(statements.generate(session, emp, PeriodType.WEEK, w, tz, actor=actor))
        for a, _b in fortnights:
            all_st.append(statements.generate(session, emp, PeriodType.FORTNIGHT, a, tz, actor=actor))
    s.statements = len(all_st)
    last_week_start = weeks[-1]
    dispute = ("E107", weeks[-2])
    for st in all_st:
        emp = session.get(Employee, st.employee_id)
        recent = st.period_end >= last_week_start
        if recent and emp.code == "E102" and st.period_type == PeriodType.WEEK:
            continue                                             # no ha firmado su semana
        if (emp.code, st.period_start) == dispute and st.period_type == PeriodType.WEEK:
            statements.sign(session, statement=st, signer=emp, accepted=False,
                            comment="El miércoles salí a las 19:30 por indicación de mi jefe y no "
                                    "aparece como tiempo extra.")
            continue
        statements.sign(session, statement=st, signer=emp, accepted=True, ip="10.0.0.10",
                        user_agent="datos-prueba")
        employer = emp.supervisor or rh
        team_b = team_of.get(emp.code) == "B" and emp.role == Role.EMPLOYEE
        fortnight_recent = (st.period_type == PeriodType.FORTNIGHT
                            and st.period_end >= vacation_start - timedelta(days=1))
        if recent or (team_b and fortnight_recent):
            continue                                             # queda pendiente del patrón
        statements.sign(session, statement=st, signer=employer, accepted=True, ip="10.0.0.20",
                        user_agent="datos-prueba")
        s.signed += 1

    # ------------------------------------------------------------ vacaciones del supervisor B
    sup_b = sups["B"]
    sup_b.away_until = today + timedelta(days=11)
    session.flush()

    # ------------------------------------------------------------ resumen de pendientes
    for emp in people.values():
        items = []
        for st in session.scalars(select(Statement).where(
                Statement.employee_id == emp.id, Statement.status.in_(
                    [StatementStatus.PENDING_EMPLOYEE, StatementStatus.PENDING_EMPLOYER,
                     StatementStatus.DISPUTED]))):
            kind = "Semana" if st.period_type == PeriodType.WEEK else "Quincena"
            label = {StatementStatus.DISPUTED: "inconformidad",
                     StatementStatus.PENDING_EMPLOYEE: "falta la firma de la persona"}.get(
                         st.status, "firma del patrón")
            items.append(f"{kind} {st.period_start:%d/%m}–{st.period_end:%d/%m}: {label}")
        for am in session.scalars(select(Amendment).where(Amendment.employee_id == emp.id,
                                                          Amendment.status == Status.PENDING)):
            items.append(f"Enmienda {am.requested_ts.astimezone(tz):%d/%m %H:%M}")
        for ot in session.scalars(select(OvertimeAuthorization).where(
                OvertimeAuthorization.employee_id == emp.id,
                OvertimeAuthorization.status == Status.PENDING)):
            items.append(f"Tiempo extra {ot.work_date:%d/%m} ({ot.minutes} min)")
        if not items:
            continue
        hr_handles = emp.supervisor is None or emp.supervisor.away_until is not None
        (s.pending_hr if hr_handles else s.pending_sup)[f"{emp.code} {emp.full_name}"] = items
    s.accounts = [(e.code, e.full_name, e.email,
                   "Supervisor" if e.role == Role.SUPERVISOR else "Empleado") for e in people.values()]
    return s
