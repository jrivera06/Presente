"""Quién aprueba a quién: supervisor, Recursos Humanos en ausencia del jefe, ciclos."""

from datetime import date, datetime, time, timedelta

import pytest
from typer.testing import CliRunner

from presente.cli import app
from presente.config import Settings
from presente.models import Employee, PeriodType, PunchKind, Role
from presente.notify import ConsoleNotifier
from presente.services import statements
from presente.services import workflow as wf
from presente.services.authority import (
    AuthorityError,
    approvers_for,
    check_can_approve,
    ensure_hr_account,
    orphans,
)
from presente.services.reminders import run_reminders
from tests.conftest import TZ

runner = CliRunner()
TODAY = date(2026, 11, 30)


@pytest.fixture
def hr(session, people):
    acc, _ = ensure_hr_account(session, "rh@ejemplo.test")
    session.commit()
    return acc


def test_cuenta_rh_es_admin_sin_jornada_e_idempotente(session, hr):
    assert hr.code == "RH" and hr.role == Role.ADMIN and hr.schedule_id is None
    again, created = ensure_hr_account(session, "otro@ejemplo.test")
    assert again.id == hr.id and not created


def test_rh_no_aprueba_si_el_jefe_esta_disponible(people, hr):
    w, boss = people["worker"], people["boss"]
    check_can_approve(boss, w, TODAY)
    with pytest.raises(AuthorityError, match="Recursos Humanos solo aprueba"):
        check_can_approve(hr, w, TODAY)


def test_rh_aprueba_sin_jefe_o_con_jefe_ausente_o_inactivo(session, people, hr):
    w, boss, other = people["worker"], people["boss"], people["other"]
    check_can_approve(hr, other, TODAY)  # E002 no tiene jefe
    boss.away_until = TODAY + timedelta(days=3)
    check_can_approve(hr, w, TODAY)
    with pytest.raises(AuthorityError):
        check_can_approve(boss, w, TODAY)  # el jefe ausente no aprueba
    boss.away_until = TODAY - timedelta(days=1)  # ya regresó
    check_can_approve(boss, w, TODAY)
    boss.active = False
    check_can_approve(hr, w, TODAY)


def test_nadie_aprueba_lo_suyo_ni_rh(people, hr):
    with pytest.raises(AuthorityError, match="lo suyo"):
        check_can_approve(hr, hr, TODAY)


def test_quien_recibe_avisos(session, people, hr):
    assert [a.code for a in approvers_for(session, people["worker"], TODAY)] == ["S001"]
    assert [a.code for a in approvers_for(session, people["other"], TODAY)] == ["RH"]
    assert {e.code for e in orphans(session, TODAY)} == {"S001", "E002"}


def test_aviso_de_salida_llega_a_rh_si_no_hay_jefe(session, people, hr):
    other = people["other"]
    from presente.models import Punch
    session.add(Punch(employee_id=other.id, ts=datetime(2027, 1, 4, 9, tzinfo=TZ),
                      kind=PunchKind.IN, source="test"))
    session.commit()
    n = ConsoleNotifier()
    run_reminders(session, n, Settings(_env_file=None), now=datetime(2027, 1, 4, 18, 20, tzinfo=TZ))
    to = {(m.recipient_email, m.kind) for m in n.sent}
    assert ("rh@ejemplo.test", "ot_decision") in to
    assert ("e002@ejemplo.test", "ot_decision") in to


def test_rh_firma_como_patron_en_ausencia_del_jefe(session, people, hr):
    w, boss = people["worker"], people["boss"]
    st = statements.generate(session, w, PeriodType.WEEK, date(2027, 1, 4), TZ)
    statements.sign(session, statement=st, signer=w, accepted=True)
    with pytest.raises(wf.WorkflowError, match="supervisor"):
        statements.sign(session, statement=st, signer=hr, accepted=True)
    boss.away_until = date.today() + timedelta(days=1)
    statements.sign(session, statement=st, signer=hr, accepted=True)


def test_rh_aprueba_enmienda_de_quien_no_tiene_jefe(session, people, hr):
    other = people["other"]
    am = wf.request_amendment(session, employee=other, requested_by=other, kind=PunchKind.OUT,
                              ts=datetime.combine(TODAY, time(18), tzinfo=TZ),
                              reason="Olvidé checar salida")
    wf.decide_amendment(session, amendment=am, approver=hr, approve=True)


def test_cli_evita_cadenas_circulares(engine, session, people):
    r = runner.invoke(app, ["crear-empleado", "S002", "Jefa Dos", "s2@ejemplo.test",
                            "--rol", "supervisor", "--supervisor", "sup@ejemplo.test"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(app, ["asignar-supervisor", "S001", "s2@ejemplo.test"])
    assert r.exit_code == 1 and "circular" in r.output


def test_cli_no_asigna_rh_como_jefe(engine, session, people, hr):
    r = runner.invoke(app, ["asignar-supervisor", "E002", "rh@ejemplo.test"])
    assert r.exit_code == 1 and "Recursos Humanos no se asigna" in r.output


def test_cli_ausencia_y_listado(engine, session, people, hr):
    r = runner.invoke(app, ["ausencia", "S001", "--hasta", "2099-01-31"])
    assert r.exit_code == 0 and "Recursos Humanos aprobará a sus 1" in r.output
    r = runner.invoke(app, ["listar-empleados"])
    assert "ausente -> RH" in r.output and "SIN JEFE -> RH" in r.output and "(admin)" in r.output
    r = runner.invoke(app, ["ausencia", "S001", "--quitar"])
    assert r.exit_code == 0
    session.expire_all()
    assert session.query(Employee).filter_by(code="S001").one().away_until is None


def test_portal_rh_ve_solo_lo_que_le_toca(engine, session, people, hr, monkeypatch):
    from fastapi.testclient import TestClient

    from presente.config import get_settings
    from presente.security import hash_password

    monkeypatch.setenv("PRESENTE_SECRET_KEY", "x" * 40)
    get_settings.cache_clear()
    hr.password_hash = hash_password("claveDeRH-123456")
    session.commit()
    from presente.web import create_app

    c = TestClient(create_app())
    tok = c.get("/login").text.split('name="token" value="')[1].split('"')[0]
    r = c.post("/login", data={"email": "rh@ejemplo.test", "password": "claveDeRH-123456",
                               "token": tok})
    assert r.status_code == 200 and str(r.url).endswith("/rh")
    r = c.get("/portal/equipo")
    assert "Otra Persona" in r.text          # E002 sin jefe: la ve RH
    assert "Persona Demo" not in r.text      # E001 tiene jefe disponible: no la ve RH
    get_settings.cache_clear()


def test_migrar_avisa_si_el_correo_de_rh_ya_existe(engine, people, monkeypatch):
    import typer

    from presente import cli
    from presente.config import get_settings

    monkeypatch.setenv("PRESENTE_RH_EMAIL", "e001@ejemplo.test")
    get_settings.cache_clear()
    with pytest.raises(typer.Exit):
        cli._ensure_hr()
    get_settings.cache_clear()
