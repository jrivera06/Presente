"""Resúmenes semanales y quincenales con firma electrónica de ambas partes.

Firma electrónica simple: la persona autenticada acepta (o manifiesta inconformidad) sobre
una "foto" del resumen; se guarda el SHA-256 de esa foto, fecha, IP y navegador. Si después
se aprueba una enmienda o tiempo extra del periodo, se genera una versión nueva y la anterior
queda como SUPERSEDED (nunca se borra). Orden: primero firma la persona trabajadora, luego
el patrón.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from presente import audit
from presente.audit import canonical_json, sha256_text
from presente.models import (
    Employee,
    PeriodType,
    Signature,
    SignerRole,
    Statement,
    StatementStatus,
)
from presente.services.authority import AuthorityError, check_can_approve
from presente.services.timesheet import compute, fortnight_bounds, week_bounds
from presente.services.workflow import WorkflowError


def _snapshot(emp: Employee, ptype: PeriodType, start: date, end: date, summary) -> dict:
    return {
        "employee": {"code": emp.code, "name": emp.full_name},
        "period": {"type": ptype, "start": start.isoformat(), "end": end.isoformat()},
        **summary.as_dict(),
    }


def generate(session: Session, emp: Employee, ptype: PeriodType, ref: date, tz,
             actor: str = "sistema") -> Statement:
    """Crea el resumen del periodo o una versión nueva si cambiaron los datos."""
    start, end = week_bounds(ref) if ptype == PeriodType.WEEK else fortnight_bounds(ref)
    data = _snapshot(emp, ptype, start, end, compute(session, emp, start, end, tz))
    digest = sha256_text(canonical_json(data))
    current = session.scalars(select(Statement).where(
        Statement.employee_id == emp.id, Statement.period_type == ptype,
        Statement.period_start == start).order_by(Statement.version.desc())).first()
    if current and current.sha256 == digest:
        return current
    st = Statement(employee_id=emp.id, period_type=ptype, period_start=start, period_end=end,
                   version=(current.version + 1) if current else 1, data=data, sha256=digest)
    session.add(st)
    session.flush()
    if current:
        current.status = StatementStatus.SUPERSEDED
        current.superseded_by = st.id
    audit.record(session, actor=actor, action="statement.generate", entity="statement",
                 entity_id=st.id, payload={"employee": emp.code, "type": ptype,
                                           "start": start, "version": st.version,
                                           "sha256": digest})
    return st


def sign(session: Session, *, statement: Statement, signer: Employee, accepted: bool,
         comment: str | None = None, ip: str | None = None,
         user_agent: str | None = None) -> Signature:
    if statement.status in (StatementStatus.SUPERSEDED, StatementStatus.SIGNED):
        raise WorkflowError("Este resumen ya no admite firmas")
    if not accepted and not (comment and comment.strip()):
        raise WorkflowError("Para manifestar inconformidad escribe el motivo")
    owner = session.get(Employee, statement.employee_id)
    assert owner is not None
    if signer.id == owner.id:
        role = SignerRole.EMPLOYEE
        if statement.status != StatementStatus.PENDING_EMPLOYEE:
            raise WorkflowError("Ya firmaste este resumen")
    else:
        try:
            check_can_approve(signer, owner, date.today())
        except AuthorityError as exc:
            raise WorkflowError(str(exc)) from None
        if statement.status != StatementStatus.PENDING_EMPLOYER:
            raise WorkflowError("Primero debe firmar la persona trabajadora")
        role = SignerRole.EMPLOYER
    # Verifica que la foto no haya sido alterada desde su generación
    if sha256_text(canonical_json(statement.data)) != statement.sha256:
        raise WorkflowError("Integridad comprometida: el resumen no coincide con su hash")
    sig = Signature(statement_id=statement.id, signer_id=signer.id, role=role,
                    accepted=accepted, comment=comment, statement_sha256=statement.sha256,
                    ip=ip, user_agent=(user_agent or "")[:300])
    session.add(sig)
    if not accepted:
        statement.status = StatementStatus.DISPUTED
    elif role == SignerRole.EMPLOYEE:
        statement.status = StatementStatus.PENDING_EMPLOYER
    else:
        statement.status = StatementStatus.SIGNED
    audit.record(session, actor=signer.email, action="statement.sign", entity="statement",
                 entity_id=statement.id,
                 payload={"role": role, "accepted": accepted, "sha256": statement.sha256,
                          "comment": comment, "ip": ip})
    session.flush()
    return sig
