"""Módulo de Sistemas: cuentas, contraseñas, respaldos y modo mantenimiento."""

import os
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from presente.config import Settings, get_settings
from presente.models import Employee, Punch, PunchKind, Role
from presente.security import hash_password, verify_password
from presente.services import accounts, backup, hr
from presente.services.authority import (
    AuthorityError,
    check_can_approve,
    ensure_hr_account,
    ensure_systems_account,
    orphans,
)
from tests.conftest import TZ


@pytest.fixture
def sys_accounts(session, people):
    rh, _ = ensure_hr_account(session, "rh@ejemplo.test")
    sis, _ = ensure_systems_account(session, "sis@ejemplo.test")
    session.commit()
    return rh, sis


def test_cuenta_sistemas_fuera_de_asistencia_y_aprobaciones(session, people, sys_accounts):
    rh, sis = sys_accounts
    assert sis.role == Role.SYSTEMS and sis.schedule_id is None
    assert sis.code not in {e.code for e in orphans(session, date(2027, 1, 4))}
    assert "SIS" not in {r.employee.code for r in hr.overtime_report(session, date(2027, 1, 4),
                                                                     date(2027, 1, 10), TZ)}
    with pytest.raises(AuthorityError):
        check_can_approve(sis, people["other"], date(2027, 1, 4))  # Sistemas no aprueba
    with pytest.raises(hr.HRError, match="módulo de Sistemas"):
        hr.set_password(session, sis, "otraClave-123456", "rh")
    with pytest.raises(hr.HRError):
        hr.set_active(session, sis, False, "rh")


def test_permisos_para_cambiar_contrasenas(people, sys_accounts):
    rh, sis = sys_accounts
    w = people["worker"]
    assert accounts.can_manage_password(sis, rh) and accounts.can_manage_password(sis, w)
    assert accounts.can_manage_password(rh, w) and not accounts.can_manage_password(rh, sis)
    assert not accounts.can_manage_password(sis, sis)  # la propia: "Mi contraseña"
    assert not accounts.can_manage_password(people["boss"], w)


def test_temporal_obliga_a_cambiar(session, people, sys_accounts):
    _, sis = sys_accounts
    w = people["worker"]
    pw = accounts.reset_with_temporary(session, sis, w)
    assert len(pw) == 14 and verify_password(pw, w.password_hash) and w.must_change_password
    with pytest.raises(accounts.AccountError, match="actual"):
        accounts.change_own_password(session, w, "mala", "nuevaClave-1234", "nuevaClave-1234")
    with pytest.raises(accounts.AccountError, match="coinciden"):
        accounts.change_own_password(session, w, pw, "nuevaClave-1234", "otra")
    accounts.change_own_password(session, w, pw, "nuevaClave-1234", "nuevaClave-1234")
    assert not w.must_change_password


def test_rh_asigna_contrasena_y_obliga_cambio(session, people, sys_accounts):
    w = people["worker"]
    hr.set_password(session, w, "inicialRH-12345", "rh")
    assert w.must_change_password


def test_nombres_de_respaldo_seguros(tmp_path):
    s = Settings(_env_file=None, database_url="sqlite://", backup_dir=str(tmp_path))
    assert not backup.is_supported(s)
    with pytest.raises(backup.BackupError, match="PostgreSQL"):
        backup.create_backup(s, "x", "t")
    for bad in ["../.env", "presente_x.dump", "presente_20270101_000000_a/../../x.dump", ""]:
        with pytest.raises(backup.BackupError):
            backup.resolve(s, bad)
    assert backup._slug("Antes de Restaurar!!") == "antes_de_restaurar"


def _login(c, email, pw):
    tok = c.get("/login").text.split('name="token" value="')[1].split('"')[0]
    return c.post("/login", data={"email": email, "password": pw, "token": tok})


def _token(html):
    return html.split('name="token" value="')[1].split('"')[0]


def test_portal_sistemas_y_cambio_obligatorio(engine, session, people, sys_accounts, monkeypatch,
                                              tmp_path):
    rh, sis = sys_accounts
    monkeypatch.setenv("PRESENTE_SECRET_KEY", "x" * 40)
    monkeypatch.setenv("PRESENTE_BACKUP_DIR", str(tmp_path))
    monkeypatch.setenv("PRESENTE_DATABASE_URL", "sqlite://")
    get_settings.cache_clear()
    sis.password_hash = hash_password("claveDeSIS-123456")
    rh.password_hash = hash_password("claveDeRH-123456")
    session.commit()
    from presente.web import create_app

    c = TestClient(create_app())
    r = _login(c, "sis@ejemplo.test", "claveDeSIS-123456")
    assert str(r.url).endswith("/sistemas") and "Estado del sistema" in r.text
    assert c.get("/rh").status_code == 403  # Sistemas no entra a RH
    assert c.get("/sistemas/respaldos").status_code == 200
    r = c.get("/sistemas/cuentas")
    assert "Generar temporal" in r.text
    tok = _token(r.text)
    w = people["worker"]
    r = c.post(f"/sistemas/cuentas/{w.id}/temporal", data={"token": tok})
    temp = r.text.split('letter-spacing:2px')[1].split(">")[1].split("<")[0]
    assert len(temp) == 14 and "solo esta vez" in r.text
    assert c.post(f"/sistemas/cuentas/{sis.id}/temporal", data={"token": tok}).status_code == 403

    # La persona entra con la temporal y debe cambiarla antes de usar el portal
    c2 = TestClient(create_app())
    r = _login(c2, w.email, temp)
    assert str(r.url).endswith("/cuenta/contrasena")
    assert str(c2.get("/portal").url).endswith("/cuenta/contrasena")
    r = c2.post("/cuenta/contrasena", data={"token": _token(r.text), "current": temp,
                                            "new": "miClaveNueva-2027", "confirm": "miClaveNueva-2027"})
    assert "Hola, Persona Demo" in r.text

    # RH no entra a Sistemas
    c3 = TestClient(create_app())
    _login(c3, "rh@ejemplo.test", "claveDeRH-123456")
    assert c3.get("/sistemas").status_code == 403
    get_settings.cache_clear()


def test_modo_mantenimiento(engine, people, monkeypatch):
    monkeypatch.setenv("PRESENTE_SECRET_KEY", "x" * 40)
    get_settings.cache_clear()
    from presente.web import create_app

    c = TestClient(create_app())
    backup.MAINTENANCE.set()
    try:
        assert c.get("/login").status_code == 503
        assert c.get("/api/health").status_code == 200
    finally:
        backup.MAINTENANCE.clear()
    assert c.get("/login").status_code == 200
    get_settings.cache_clear()


PG_URL = os.environ.get("PRESENTE_TEST_PG_URL")


@pytest.mark.skipif(not PG_URL, reason="Define PRESENTE_TEST_PG_URL para probar con PostgreSQL real")
def test_respaldo_y_restauracion_postgresql(tmp_path, monkeypatch):
    """Prueba de integración: respaldo, verificación, alteración detectada y restauración."""
    from sqlalchemy import select

    from presente import db as dbmod
    from presente.db import Base, init_engine, session_scope
    from presente.maintenance import ensure_system_accounts, upgrade_head
    from presente.models import AuditLog

    monkeypatch.setenv("PRESENTE_DATABASE_URL", PG_URL)
    monkeypatch.setenv("PRESENTE_BACKUP_DIR", str(tmp_path))
    get_settings.cache_clear()
    settings = get_settings()
    eng = init_engine(PG_URL)
    Base.metadata.drop_all(eng)
    with eng.begin() as conn:
        conn.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    upgrade_head(PG_URL)
    ensure_system_accounts(settings)
    with session_scope() as s:
        e = Employee(code="E1", full_name="Uno", email="e1@ejemplo.test", role=Role.EMPLOYEE)
        s.add(e)
        s.flush()
        s.add(Punch(employee_id=e.id, ts=datetime(2026, 11, 30, 9, tzinfo=TZ), kind=PunchKind.IN,
                    source="test"))
    b = backup.create_backup(settings, "prueba", "pytest")
    assert backup.verify_backup(settings, b.name)[0]
    with session_scope() as s:  # cambio posterior al respaldo
        e = s.scalar(select(Employee).where(Employee.code == "E1"))
        s.add(Punch(employee_id=e.id, ts=datetime(2026, 11, 30, 18, tzinfo=TZ), kind=PunchKind.OUT,
                    source="test"))
    r = backup.restore_backup(settings, b.name, "pytest", "prueba de restauración")
    with session_scope() as s:
        assert s.query(Punch).count() == 1  # volvió al estado del respaldo
        last = s.scalars(select(AuditLog).order_by(AuditLog.id.desc())).first()
        assert last.action == "system.restore"
    assert backup.resolve(settings, r["safety_backup"]).is_file()
    # alterar el archivo se detecta
    p = backup.resolve(settings, b.name)
    p.write_bytes(p.read_bytes() + b"x")
    ok, detail = backup.verify_backup(settings, b.name)
    assert not ok and "huella" in detail.lower()
    with pytest.raises(backup.BackupError, match="verificación"):
        backup.restore_backup(settings, b.name, "pytest", "no debe restaurar")
    assert {e["event"] for e in backup.read_log(settings)} >= {"backup", "restore"}
    eng.dispose()
    dbmod._engine = None
    dbmod._SessionLocal = None
    get_settings.cache_clear()
