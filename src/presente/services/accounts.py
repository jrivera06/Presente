"""Cuentas y contraseñas del portal.

Reglas:
- Mínimo 12 caracteres. Nunca se guarda ni se registra la contraseña en claro.
- Cuando otra persona asigna la contraseña (Sistemas o RH), se obliga a cambiarla al entrar.
- Sistemas puede asignar contraseñas a cualquier cuenta (RH, jefes, empleados).
  RH puede asignarlas a personas y jefes, pero no a la cuenta de Sistemas.
- Nadie cambia su propia contraseña por la vía administrativa: usa "Cambiar mi contraseña",
  que pide la contraseña actual.
"""

from __future__ import annotations

import re
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from presente import audit
from presente.models import SYSTEM_ROLES, Employee, Role
from presente.security import hash_password, verify_password

MIN_PASSWORD = 12
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"


class AccountError(ValueError):
    pass


def validate_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"La contraseña debe tener al menos {MIN_PASSWORD} caracteres.")
    if password.strip() != password:
        raise AccountError("La contraseña no puede empezar ni terminar con espacios.")


def can_manage_password(actor: Employee, target: Employee) -> bool:
    if actor.id == target.id:
        return False
    if actor.role == Role.SYSTEMS:
        return True
    if actor.role == Role.ADMIN:
        return target.role != Role.SYSTEMS
    return False


def set_password_by_admin(session: Session, target: Employee, password: str, actor: str,
                          force_change: bool = True) -> None:
    validate_password(password)
    target.password_hash = hash_password(password)
    target.must_change_password = force_change
    audit.record(session, actor=actor, action="account.password_set", entity="employee",
                 entity_id=target.id, payload={"force_change": force_change})


def temporary_password(length: int = 14) -> str:
    while True:
        pw = "".join(secrets.choice(_ALPHABET) for _ in range(length))
        if any(c.isdigit() for c in pw) and any(c.isupper() for c in pw) \
                and any(c.islower() for c in pw):
            return pw


def reset_with_temporary(session: Session, actor: Employee, target: Employee) -> str:
    """Genera una contraseña temporal (se muestra una sola vez) y obliga a cambiarla."""
    if not can_manage_password(actor, target):
        raise AccountError("No tienes permiso para cambiar la contraseña de esta cuenta.")
    pw = temporary_password()
    set_password_by_admin(session, target, pw, actor.email, force_change=True)
    return pw


def admin_set_password(session: Session, actor: Employee, target: Employee, password: str,
                       force_change: bool = True) -> None:
    if not can_manage_password(actor, target):
        raise AccountError("No tienes permiso para cambiar la contraseña de esta cuenta.")
    set_password_by_admin(session, target, password, actor.email, force_change=force_change)


def change_own_password(session: Session, user: Employee, current: str, new: str,
                        confirm: str) -> None:
    if user.password_hash and not verify_password(current, user.password_hash):
        raise AccountError("La contraseña actual no es correcta.")
    if new != confirm:
        raise AccountError("La nueva contraseña y su confirmación no coinciden.")
    if current and new == current:
        raise AccountError("La nueva contraseña debe ser distinta de la actual.")
    validate_password(new)
    user.password_hash = hash_password(new)
    user.must_change_password = False
    audit.record(session, actor=user.email, action="account.password_change", entity="employee",
                 entity_id=user.id, payload={})


def change_system_email(session: Session, actor: Employee, target: Employee, email: str) -> None:
    """Sistemas cambia el correo de una cuenta de sistema (RH o SIS); usa un buzón exclusivo."""
    email = email.strip().lower()
    if actor.role != Role.SYSTEMS:
        raise AccountError("Solo Sistemas puede cambiar el correo de las cuentas de sistema.")
    if target.role not in SYSTEM_ROLES:
        raise AccountError("El correo de las personas lo cambia Recursos Humanos.")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise AccountError("Correo no válido.")
    other = session.scalar(select(Employee).where(Employee.email == email, Employee.id != target.id))
    if other is not None:
        raise AccountError(f"Ese correo ya lo usa {other.full_name}. Usa un buzón exclusivo.")
    before = target.email
    target.email = email
    audit.record(session, actor=actor.email, action="account.email_change", entity="employee",
                 entity_id=target.id, payload={"before": before, "after": email})
