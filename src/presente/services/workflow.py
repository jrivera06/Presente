"""Flujos con aprobación electrónica: enmiendas y autorizaciones de tiempo extra.

Reglas:
- Solo el supervisor asignado (representante del patrón) o un admin puede aprobar.
- Nadie aprueba su propia solicitud.
- Las horas extra se autorizan solo dentro de los topes legales del año; por defecto solo
  hasta el tope de horas dobles (allow_triple=False) para evitar pagos excesivos.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from presente import audit
from presente.models import (
    Amendment,
    Employee,
    OvertimeAuthorization,
    Punch,
    PunchKind,
    Role,
    Status,
)
from presente.rules.engine import max_authorizable_minutes
from presente.rules.policy import policy_for_year
from presente.services.timesheet import load_days, week_bounds


class WorkflowError(ValueError):
    pass


def _check_approver(approver: Employee, employee: Employee) -> None:
    if approver.id == employee.id:
        raise WorkflowError("Nadie puede aprobar sus propias solicitudes")
    if approver.role == Role.ADMIN:
        return
    if approver.role == Role.SUPERVISOR and employee.supervisor_id == approver.id:
        return
    raise WorkflowError("Solo el supervisor asignado o un administrador puede aprobar")


# ---------- Enmiendas (checadas extemporáneas) ----------

def request_amendment(session: Session, *, employee: Employee, requested_by: Employee,
                      kind: PunchKind, ts: datetime, reason: str) -> Amendment:
    if not reason or len(reason.strip()) < 5:
        raise WorkflowError("Indica el motivo de la enmienda")
    if ts > datetime.now(UTC):
        raise WorkflowError("No se pueden registrar checadas en el futuro")
    am = Amendment(employee_id=employee.id, requested_by=requested_by.id, punch_kind=kind,
                   requested_ts=ts, reason=reason.strip())
    session.add(am)
    session.flush()
    audit.record(session, actor=requested_by.email, action="amendment.request",
                 entity="amendment", entity_id=am.id,
                 payload={"employee": employee.code, "kind": kind, "ts": ts, "reason": reason})
    return am


def decide_amendment(session: Session, *, amendment: Amendment, approver: Employee,
                     approve: bool, note: str = "") -> Amendment:
    if amendment.status != Status.PENDING:
        raise WorkflowError("La enmienda ya fue resuelta")
    employee = session.get(Employee, amendment.employee_id)
    assert employee is not None
    _check_approver(approver, employee)
    amendment.status = Status.APPROVED if approve else Status.REJECTED
    amendment.decided_by, amendment.decided_at = approver.id, datetime.now(UTC)
    amendment.decision_note = note
    if approve:
        session.add(Punch(employee_id=employee.id, ts=amendment.requested_ts,
                          kind=amendment.punch_kind, source="amendment",
                          amendment_id=amendment.id))
    audit.record(session, actor=approver.email,
                 action="amendment.approve" if approve else "amendment.reject",
                 entity="amendment", entity_id=amendment.id, payload={"note": note})
    session.flush()
    return amendment


# ---------- Tiempo extra ----------

def _authorized_in_week(session: Session, emp_id: int, day: date) -> dict[date, int]:
    a, b = week_bounds(day)
    rows = session.scalars(select(OvertimeAuthorization).where(
        OvertimeAuthorization.employee_id == emp_id,
        OvertimeAuthorization.status == Status.APPROVED,
        OvertimeAuthorization.work_date >= a, OvertimeAuthorization.work_date <= b)).all()
    out: dict[date, int] = {}
    for r in rows:
        out[r.work_date] = out.get(r.work_date, 0) + r.minutes
    return out


def overtime_capacity(session: Session, employee: Employee, day: date, tz,
                      allow_triple: bool = False) -> int:
    days = load_days(session, employee, day, day, tz)
    ordinary = days[day].scheduled_min if day in days else 0
    return max_authorizable_minutes(
        policy_for_year(day.year), day=day, ordinary_min_today=ordinary,
        already_authorized=_authorized_in_week(session, employee.id, day),
        allow_triple=allow_triple)


def request_overtime(session: Session, *, employee: Employee, requested_by: Employee,
                     day: date, minutes: int, reason: str,
                     employee_accepted: bool) -> OvertimeAuthorization:
    if minutes <= 0:
        raise WorkflowError("Los minutos deben ser mayores a cero")
    ot = OvertimeAuthorization(employee_id=employee.id, work_date=day, minutes=minutes,
                               reason=reason, requested_by=requested_by.id,
                               employee_accepted=employee_accepted)
    session.add(ot)
    session.flush()
    audit.record(session, actor=requested_by.email, action="overtime.request",
                 entity="overtime", entity_id=ot.id,
                 payload={"employee": employee.code, "date": day, "minutes": minutes,
                          "reason": reason, "employee_accepted": employee_accepted})
    return ot


def decide_overtime(session: Session, *, ot: OvertimeAuthorization, approver: Employee,
                    approve: bool, tz, allow_triple: bool = False) -> OvertimeAuthorization:
    if ot.status != Status.PENDING:
        raise WorkflowError("La solicitud ya fue resuelta")
    employee = session.get(Employee, ot.employee_id)
    assert employee is not None
    _check_approver(approver, employee)
    if approve:
        if not ot.employee_accepted:
            raise WorkflowError("El tiempo extra es voluntario: falta la aceptación de la persona")
        cap = overtime_capacity(session, employee, ot.work_date, tz, allow_triple)
        if ot.minutes > cap:
            raise WorkflowError(
                f"Rebasa el tope legal/política: se pueden autorizar máximo {cap} min ese día")
    ot.status = Status.APPROVED if approve else Status.REJECTED
    ot.decided_by, ot.decided_at = approver.id, datetime.now(UTC)
    audit.record(session, actor=approver.email,
                 action="overtime.approve" if approve else "overtime.reject",
                 entity="overtime", entity_id=ot.id, payload={"minutes": ot.minutes})
    session.flush()
    return ot
