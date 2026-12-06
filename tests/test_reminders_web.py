from datetime import datetime, time

import pytest
from fastapi.testclient import TestClient

from presente.config import Settings, get_settings
from presente.models import NotificationLog, PunchKind
from presente.notify import ConsoleNotifier
from presente.security import hash_password
from presente.services.reminders import due_reminders, run_reminders
from tests.conftest import TZ


def kinds_at(hh, mm, kinds=frozenset(), last_out=False, ot=False):
    now = datetime(2027, 1, 4, hh, mm, tzinfo=TZ)
    return [r.kind for r in due_reminders(
        now=now, start=time(9), end=time(18), meal_start=time(14), kinds_today=set(kinds),
        last_is_out=last_out, has_ot_request=ot, entry_grace=15, exit_grace=15)]


def test_horarios_de_recordatorio():
    assert kinds_at(9, 10) == []
    assert kinds_at(9, 15) == ["entry"]
    assert kinds_at(13, 59, {PunchKind.IN}) == []
    assert kinds_at(14, 0, {PunchKind.IN}) == ["meal"]
    assert kinds_at(18, 0, {PunchKind.IN, PunchKind.BREAK_START}) == ["exit"]
    assert kinds_at(18, 15, {PunchKind.IN, PunchKind.BREAK_START}) == ["exit", "ot_decision"]
    assert kinds_at(18, 15, {PunchKind.IN}, ot=True) == ["exit"]
    assert kinds_at(18, 15, {PunchKind.IN, PunchKind.OUT}, last_out=True) == []


def test_recordatorio_se_envia_una_vez(session, people):
    settings = Settings(_env_file=None, database_url="sqlite://")
    n = ConsoleNotifier()
    now = datetime(2027, 1, 4, 9, 20, tzinfo=TZ)
    assert run_reminders(session, n, settings, now=now) == 3  # tres personas sin entrada
    assert run_reminders(session, n, settings, now=now) == 0
    assert session.query(NotificationLog).count() == 3


def test_retencion_minima():
    with pytest.raises(ValueError):
        Settings(_env_file=None, retention_years=4)


def test_portal_login(engine, session, people, monkeypatch):
    monkeypatch.setenv("PRESENTE_SECRET_KEY", "x" * 40)
    monkeypatch.setenv("PRESENTE_DATABASE_URL", "sqlite://")
    get_settings.cache_clear()
    w = people["worker"]
    w.password_hash = hash_password("contraseña-de-prueba-123")
    session.commit()
    from presente.web import create_app

    client = TestClient(create_app())
    assert client.get("/api/health").json()["status"] == "ok"
    page = client.get("/login")
    token = page.text.split('name="token" value="')[1].split('"')[0]
    r = client.post("/login", data={"email": w.email, "password": "mala", "token": token})
    assert "incorrectos" in r.text
    r = client.post("/login", data={"email": w.email, "password": "contraseña-de-prueba-123",
                                    "token": token})
    assert r.status_code == 200 and "Hola, Persona Demo" in r.text
    get_settings.cache_clear()
