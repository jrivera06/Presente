"""Recordatorios de checada y control de tiempo extra no autorizado.

Con una jornada 09:00-18:00 y comida a las 14:00 (gracia de 15 min):
- 09:15  si no hay entrada            -> recuerda checar entrada
- 14:00  si no hay salida a comida    -> recuerda checar comida
- 18:00  si no hay salida             -> recuerda checar salida
- 18:15  si sigue sin salida y no hay tiempo extra aprobado o pendiente
         -> avisa al supervisor (o a Recursos Humanos si el jefe no está) y a la persona

Cada aviso se envía una sola vez por día (tabla notifications).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from presente.config import Settings
from presente.models import (
    Employee,
    NotificationLog,
    OvertimeAuthorization,
    Punch,
    PunchKind,
    Status,
)
from presente.notify import Message, Notifier
from presente.services.authority import approvers_for
from presente.services.hr import schedule_on


@dataclass(frozen=True)
class DueReminder:
    kind: str  # entry | meal | exit | ot_decision
    to_supervisor: bool = False


def due_reminders(*, now: datetime, start: time, end: time, meal_start: time | None,
                  kinds_today: set[PunchKind], last_is_out: bool, has_ot_request: bool,
                  entry_grace: int, exit_grace: int) -> list[DueReminder]:
    """Lógica pura: qué avisos tocan ahora (now en hora local)."""
    d = now.date()
    at = lambda t, plus=0: datetime.combine(d, t, tzinfo=now.tzinfo) + timedelta(minutes=plus)  # noqa: E731
    out: list[DueReminder] = []
    has_in = PunchKind.IN in kinds_today
    if not has_in and at(start, entry_grace) <= now < at(end):
        out.append(DueReminder("entry"))
    if (meal_start and has_in and PunchKind.BREAK_START not in kinds_today
            and not last_is_out and at(meal_start) <= now < at(end)):
        out.append(DueReminder("meal"))
    if has_in and not last_is_out and now >= at(end):
        out.append(DueReminder("exit"))
        if now >= at(end, exit_grace) and not has_ot_request:
            out.append(DueReminder("ot_decision", to_supervisor=True))
    return out


TEXTS = {
    "entry": ("¡Buen día!", "Aún no registras tu entrada de hoy. Si ya estás laborando, "
              "checa tu entrada en Turnos; si tuviste un imprevisto, puedes registrar una "
              "enmienda."),
    "meal": ("Hora de tu comida", "Recuerda checar tu salida a comida en Turnos y "
             "tomarte tu tiempo completo."),
    "exit": ("Tu jornada terminó", "Registra tu salida en Turnos y disfruta tu tiempo "
             "personal: también es parte de trabajar bien."),
    "ot_decision_employee": ("Sin autorización de tiempo extra", "Tu jornada ya terminó y "
                             "no hay tiempo extra autorizado para hoy. Si necesitas "
                             "continuar, pide la autorización a tu supervisor; si ya "
                             "saliste, registra tu salida."),
}


def _already_sent(session: Session, emp_id: int, kind: str, day: date) -> bool:
    return session.scalar(select(NotificationLog.id).where(
        NotificationLog.employee_id == emp_id, NotificationLog.kind == kind,
        NotificationLog.ref_date == day)) is not None


def run_reminders(session: Session, notifier: Notifier, settings: Settings,
                  now: datetime | None = None) -> int:
    """Evalúa a todas las personas activas con jornada; devuelve cuántos avisos se enviaron."""
    tz = settings.tz
    now = (now or datetime.now(tz)).astimezone(tz)
    today = now.date()
    day_start = datetime.combine(today, time(0), tzinfo=tz)
    sent = 0
    employees = session.scalars(select(Employee).where(Employee.active.is_(True))).all()
    for emp in employees:
        s = schedule_on(session, emp, today)
        if s is None or today.weekday() not in s.weekday_set:
            continue
        punches = session.scalars(select(Punch).where(
            Punch.employee_id == emp.id, Punch.ts >= day_start,
            Punch.ts < day_start + timedelta(days=1)).order_by(Punch.ts)).all()
        kinds = {p.kind for p in punches}
        last_is_out = bool(punches) and punches[-1].kind == PunchKind.OUT
        has_ot = session.scalar(select(OvertimeAuthorization.id).where(
            OvertimeAuthorization.employee_id == emp.id,
            OvertimeAuthorization.work_date == today,
            OvertimeAuthorization.status.in_([Status.PENDING, Status.APPROVED]))) is not None
        for r in due_reminders(now=now, start=s.start_time, end=s.end_time,
                               meal_start=s.meal_start, kinds_today=kinds,
                               last_is_out=last_is_out, has_ot_request=has_ot,
                               entry_grace=settings.reminder_entry_grace_minutes,
                               exit_grace=settings.reminder_exit_grace_minutes):
            if _already_sent(session, emp.id, r.kind, today):
                continue
            link = f"{settings.base_url}/portal"
            if r.to_supervisor:
                msgs = [Message(emp.email, *TEXTS["ot_decision_employee"], kind=r.kind,
                                link=link)]
                for approver in approvers_for(session, emp, today):
                    msgs.append(Message(
                        approver.email, "Decisión de tiempo extra pendiente",
                        f"{emp.full_name} no ha registrado su salida y no tiene tiempo extra "
                        "autorizado hoy. Autoriza el tiempo extra (si la persona acepta) o "
                        "pídele que registre su salida.", kind=r.kind,
                        link=f"{settings.base_url}/portal/equipo"))
            else:
                msgs = [Message(emp.email, *TEXTS[r.kind], kind=r.kind, link=link)]
            ok = all(notifier.send(m) for m in msgs)
            try:
                with session.begin_nested():
                    session.add(NotificationLog(employee_id=emp.id, kind=r.kind,
                                                ref_date=today, channel=notifier.channel,
                                                ok=ok))
            except IntegrityError:
                continue
            sent += len(msgs)
    return sent
