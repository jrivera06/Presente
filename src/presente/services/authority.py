"""Quién aprueba a quién (fuente única de esta regla).

Reglas:
1. Nadie aprueba ni firma como patrón lo suyo.
2. Cada persona la aprueba su **supervisor asignado** mientras esté activo y no esté ausente.
3. **Recursos Humanos** (rol admin, cuenta de sistema "RH") aprueba solo **en ausencia del
   jefe**: la persona no tiene supervisor, su supervisor está inactivo o marcado como ausente
   (`ausente_hasta`). Los administradores no requieren jornada ni checan.
4. Las cadenas de supervisión no pueden ser circulares.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from presente import audit
from presente.models import SYSTEM_ROLES, Employee, Role

HR_CODE = "RH"
HR_NAME = "Recursos Humanos"
SIS_CODE = "SIS"
SIS_NAME = "Sistemas"
SYSTEM_CODES = (HR_CODE, SIS_CODE)


class AuthorityError(ValueError):
    pass


def supervisor_available(emp: Employee, today: date) -> Employee | None:
    """Supervisor asignado si está activo y no ausente; si no, None."""
    sup = emp.supervisor
    if sup is None or not sup.active:
        return None
    if sup.away_until is not None and sup.away_until >= today:
        return None
    return sup


def admins(session: Session, exclude_id: int | None = None) -> list[Employee]:
    q = select(Employee).where(Employee.role == Role.ADMIN, Employee.active.is_(True))
    return [a for a in session.scalars(q) if a.id != exclude_id]


def approvers_for(session: Session, emp: Employee, today: date) -> list[Employee]:
    """A quién avisar para aprobar algo de `emp`: su supervisor o, en su ausencia, RH/admins."""
    sup = supervisor_available(emp, today)
    return [sup] if sup else admins(session, exclude_id=emp.id)


def check_can_approve(approver: Employee, emp: Employee, today: date) -> None:
    if approver.id == emp.id:
        raise AuthorityError("Nadie puede aprobar ni firmar como patrón lo suyo")
    if not approver.active:
        raise AuthorityError("La cuenta que aprueba está inactiva")
    sup = supervisor_available(emp, today)
    if sup is not None:
        if approver.id == sup.id:
            return
        raise AuthorityError(f"Esto lo aprueba su supervisor ({sup.full_name}). Recursos Humanos "
                             "solo aprueba cuando el jefe no está o no hay jefe asignado.")
    if approver.role == Role.ADMIN:
        return
    raise AuthorityError("La persona no tiene supervisor disponible: lo aprueba Recursos Humanos")


def can_approve(approver: Employee, emp: Employee, today: date) -> bool:
    try:
        check_can_approve(approver, emp, today)
        return True
    except AuthorityError:
        return False


def would_create_cycle(emp: Employee, new_sup: Employee) -> bool:
    """True si asignar `new_sup` como jefe de `emp` crea un ciclo (A→B→...→A)."""
    node: Employee | None = new_sup
    seen: set[int] = set()
    while node is not None and node.id not in seen:
        if node.id == emp.id:
            return True
        seen.add(node.id)
        node = node.supervisor
    return False


def ensure_hr_account(session: Session, email: str) -> tuple[Employee, bool]:
    """Garantiza que exista la cuenta de sistema de Recursos Humanos (admin, sin jornada)."""
    hr = session.scalar(select(Employee).where(Employee.code == HR_CODE))
    if hr is not None:
        changed = False
        if hr.role != Role.ADMIN or not hr.active:
            hr.role, hr.active, changed = Role.ADMIN, True, True
            audit.record(session, actor="sistema", action="employee.hr_restore",
                         entity="employee", entity_id=hr.id, payload={})
        return hr, changed
    hr = Employee(code=HR_CODE, full_name=HR_NAME, email=email.strip().lower(), role=Role.ADMIN)
    session.add(hr)
    session.flush()
    audit.record(session, actor="sistema", action="employee.hr_create", entity="employee",
                 entity_id=hr.id, payload={"email": hr.email})
    return hr, True


def orphans(session: Session, today: date) -> list[Employee]:
    """Personas activas (no admins) sin supervisor disponible: las atiende RH."""
    q = select(Employee).where(Employee.active.is_(True), Employee.role.not_in(SYSTEM_ROLES))
    return [e for e in session.scalars(q) if supervisor_available(e, today) is None]


def ensure_systems_account(session: Session, email: str) -> tuple[Employee, bool]:
    """Garantiza la cuenta de sistema de Sistemas/TI (sin jornada; respaldos y contraseñas)."""
    sis = session.scalar(select(Employee).where(Employee.code == SIS_CODE))
    if sis is not None:
        changed = False
        if sis.role != Role.SYSTEMS or not sis.active:
            sis.role, sis.active, changed = Role.SYSTEMS, True, True
            audit.record(session, actor="sistema", action="employee.sis_restore",
                         entity="employee", entity_id=sis.id, payload={})
        return sis, changed
    sis = Employee(code=SIS_CODE, full_name=SIS_NAME, email=email.strip().lower(), role=Role.SYSTEMS)
    session.add(sis)
    session.flush()
    audit.record(session, actor="sistema", action="employee.sis_create", entity="employee",
                 entity_id=sis.id, payload={"email": sis.email})
    return sis, True
