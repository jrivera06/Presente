"""Tareas de mantenimiento compartidas por la CLI, el portal de Sistemas y la restauración."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

from presente.config import Settings

ROOT = Path(__file__).resolve().parents[2]


def _config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def schema_status(url: str) -> tuple[str | None, str, bool]:
    """(versión actual, versión más reciente, ¿la base ya tiene tablas de Presente?)."""
    head = ScriptDirectory.from_config(_config(url)).get_current_head()
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            current = MigrationContext.configure(conn).get_current_revision()
            has_tables = inspect(conn).has_table("employees")
    finally:
        engine.dispose()
    return current, head, has_tables


def upgrade_head(url: str) -> None:
    command.upgrade(_config(url), "head")


def ensure_system_accounts(settings: Settings) -> list[tuple[str, str, bool, bool]]:
    """Garantiza las cuentas RH y SIS. Devuelve (código, correo, creada, tiene_contraseña)."""
    from presente.db import session_scope
    from presente.services.authority import ensure_hr_account, ensure_systems_account

    out = []
    with session_scope() as s:
        for fn, email in ((ensure_hr_account, settings.rh_email),
                          (ensure_systems_account, settings.sis_email)):
            acc, created = fn(s, email)
            out.append((acc.code, acc.email, created, bool(acc.password_hash)))
    return out
