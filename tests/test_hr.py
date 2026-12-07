"""Módulo de Recursos Humanos: historial de jornadas, altas, reportes, kardex y firmas."""

from datetime import date, datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient

from presente.models import (
    Employee,
    OvertimeAuthorization,
    PeriodType,
    Punch,
    PunchKind,
    Role,
    StatementStatus,
    Status,
    WorkSchedule,
)
from presente.services import hr, statements
from presente.services.authority import ensure_hr_account
from presente.services.timesheet import compute
from tests.conftest import TZ

MON = date(2027, 1, 4)


def day(session, emp, d, out=time(18)):
    for t, k in [(time(9), PunchKind.IN), (time(14), PunchKind.BREAK_START),
                 (time(15), PunchKind.BREAK_END), (out, PunchKind.OUT)]:
        session.add(Punch(employee_id=emp.id, ts=datetime.combine(d, t, tzinfo=TZ), kind=k,
                          source="test"))
    session.flush()


def test_cambio_de_jornada_no_altera_el_pasado(session, people):
    w = people["worker"]
    for i in range(5):
        day(session, w, MON + timedelta(days=i))
    corta = hr.create_schedule(session, name="Corta", weekdays={0, 1, 2, 3, 4}, start=time(9),
                               end=time(15), meal_start=None, actor="t")
    hr.assign_schedule(session, w, corta, MON + timedelta(days=2), "t", today=MON)
    s = compute(session, w, MON, MON + timedelta(days=4), TZ)
    sched = [d.scheduled_min for d in s.days]
    assert sched == [480, 480, 360, 360, 360]  # lunes y martes conservan la jornada anterior
    assert [d.ot_unauthorized_min for d in s.days][2:] == [120, 120, 120]
    assert hr.schedule_on(session, w, MON).name == "Oficina"
    assert hr.schedule_on(session, w, MON + timedelta(days=3)).name == "Corta"


def test_no_se_cambia_jornada_en_periodo_firmado(session, people):
    w, boss = people["worker"], people["boss"]
    day(session, w, date(2026, 11, 30))
    st = statements.generate(session, w, PeriodType.WEEK, date(2026, 11, 30), TZ)
    statements.sign(session, statement=st, signer=w, accepted=True)
    statements.sign(session, statement=st, signer=boss, accepted=True)
    corta = hr.create_schedule(session, name="Corta", weekdays={0}, start=time(9), end=time(15),
                               meal_start=None, actor="t")
    with pytest.raises(hr.HRError, match="ya está firmado"):
        hr.assign_schedule(session, w, corta, date(2026, 12, 2), "t")
    hr.assign_schedule(session, w, corta, date(2026, 12, 7), "t")


def test_jornada_en_uso_no_se_edita_pero_se_duplica(session, people):
    s = people["schedule"]
    with pytest.raises(hr.HRError, match="Duplícala"):
        hr.update_schedule(session, s, name="X", weekdays={0}, start=time(8), end=time(16),
                           meal_start=None, meal_minutes=60, meal_counts_as_work=False, actor="t")
    copy = hr.duplicate_schedule(session, s, "Oficina 2027", "t")
    hr.update_schedule(session, copy, name="Oficina 2027", weekdays={0, 1, 2, 3, 4},
                       start=time(8), end=time(17), meal_start=time(13), meal_minutes=60,
                       meal_counts_as_work=False, actor="t")
    assert copy.start_time == time(8)


def test_aviso_jornada_excede_tope_legal(session, people):
    larga = hr.create_schedule(session, name="Larga", weekdays={0, 1, 2, 3, 4, 5}, start=time(8),
                               end=time(17), meal_start=None, actor="t")
    assert "46 h" in hr.schedule_warnings(larga, 2027)[0]


def test_alta_y_edicion_de_empleado(session, people):
    boss = people["boss"]
    e = hr.create_employee(session, code="E100", name="Nueva Persona", email="NUEVA@ejemplo.test",
                           role=Role.EMPLOYEE, supervisor_id=boss.id,
                           schedule_id=people["schedule"].id, valid_from=MON,
                           password="claveSegura-12", actor="rh")
    assert e.email == "nueva@ejemplo.test" and e.schedule_id is None  # rige a futuro (2027)
    assert hr.schedule_on(session, e, MON).name == "Oficina"
    with pytest.raises(hr.HRError, match="Ya existe"):
        hr.create_employee(session, code="E100", name="X", email="x@ejemplo.test",
                           role=Role.EMPLOYEE, actor="rh")
    with pytest.raises(hr.HRError, match="rol de supervisor"):
        hr.update_employee(session, e, name="N", email=e.email, role=Role.EMPLOYEE,
                           supervisor_id=people["other"].id, entra_id=None, actor="rh")
    with pytest.raises(hr.HRError, match="equipo a cargo"):
        hr.update_employee(session, boss, name=boss.full_name, email=boss.email,
                           role=Role.EMPLOYEE, supervisor_id=None, entra_id=None, actor="rh")
    with pytest.raises(hr.HRError, match="equipo a cargo"):
        hr.set_active(session, boss, False, "rh")
    hr.set_active(session, e, False, "rh")
    assert not e.active


def test_cuenta_rh_protegida(session, people):
    rh, _ = ensure_hr_account(session, "rh@ejemplo.test")
    with pytest.raises(hr.HRError):
        hr.set_active(session, rh, False, "rh")
    with pytest.raises(hr.HRError):
        hr.update_employee(session, rh, name="RH", email=rh.email, role=Role.EMPLOYEE,
                           supervisor_id=None, entra_id=None, actor="rh")
    with pytest.raises(hr.HRError, match="no llevan jornada"):
        hr.assign_schedule(session, rh, people["schedule"], MON, "rh")


def test_reporte_de_horas_extra_y_csv(session, people):
    w = people["worker"]
    for i in range(3):
        day(session, w, MON + timedelta(days=i), out=time(20))
    session.add(OvertimeAuthorization(employee_id=w.id, work_date=MON, minutes=120,
                                      status=Status.APPROVED, employee_accepted=True))
    session.flush()
    rows = hr.overtime_report(session, MON, MON + timedelta(days=6), TZ)
    r = next(x for x in rows if x.employee.code == "E001")
    assert (r.ot_double_min, r.ot_unauthorized_min, r.days_with_ot) == (120, 240, 1)
    data = hr.overtime_csv(rows, MON, MON + timedelta(days=6)).decode("utf-8-sig")
    assert "Extra dobles (h)" in data and "E001" in data and ",2.00," in data
    sup_rows = hr.overtime_report(session, MON, MON, TZ, supervisor_id=people["boss"].id)
    assert [x.employee.code for x in sup_rows] == ["E001"]


def test_kardex(session, people):
    w = people["worker"]
    past_monday = date(2026, 11, 30)
    day(session, w, past_monday)
    k = hr.kardex(session, w, past_monday, past_monday + timedelta(days=6), TZ)
    assert len(k.days) == 7 and k.days[0].weekday == "Lunes"
    assert k.days[0].punches[0] == ("Entrada", "09:00", False)
    assert k.days[5].schedule == "Descanso"
    assert "Sin registros" in " ".join(k.days[1].anomalies)
    assert k.total("worked_min") == 480
    assert "Checadas" in hr.kardex_csv(k).decode("utf-8-sig")


def test_firmas_pendientes(session, people):
    w = people["worker"]
    ensure_hr_account(session, "rh@ejemplo.test")
    n = hr.generate_statements(session, PeriodType.WEEK, MON, TZ, actor="rh")
    assert n == 3  # S001, E001, E002 (RH no tiene jornada)
    st_w = statements.generate(session, w, PeriodType.WEEK, MON, TZ)  # ya existe: misma versión
    statements.sign(session, statement=st_w, signer=w, accepted=True)
    items = {p.employee.code: p for p in hr.pending_signatures(session, MON)}
    assert items["E001"].waiting_for == "employer" and items["E001"].who == "Supervisora Demo"
    assert items["E002"].waiting_for == "employee"
    assert st_w.status == StatementStatus.PENDING_EMPLOYER
    assert "Falta firma de" in hr.pending_csv(list(items.values())).decode("utf-8-sig")


def test_portal_rh_paginas(engine, session, people, monkeypatch):
    from presente.config import get_settings
    from presente.security import hash_password

    monkeypatch.setenv("PRESENTE_SECRET_KEY", "x" * 40)
    get_settings.cache_clear()
    rh, _ = ensure_hr_account(session, "rh@ejemplo.test")
    rh.password_hash = hash_password("claveDeRH-123456")
    session.commit()
    from presente.web import create_app

    c = TestClient(create_app())
    tk = lambda html: html.split('name="token" value="')[1].split('"')[0]  # noqa: E731
    r = c.post("/login", data={"email": "rh@ejemplo.test", "password": "claveDeRH-123456",
                               "token": tk(c.get("/login").text)})
    assert str(r.url).endswith("/rh") and "Recursos Humanos" in r.text
    tok = tk(r.text)
    # alta de jornada y empleado por el portal
    r = c.post("/rh/jornadas", data={"token": tok, "name": "Matutina", "dias": ["0", "1", "2", "3", "4"],
                                     "start": "07:00", "end": "15:00", "meal_start": "",
                                     "meal_minutes": "60", "meal_paid": "0"})
    assert "creada" in r.text
    sid = session.query(WorkSchedule).filter_by(name="Matutina").one().id
    r = c.post("/rh/empleados", data={"token": tok, "code": "E200", "name": "Alta Portal",
                                      "email": "e200@ejemplo.test", "role": "employee",
                                      "supervisor_id": str(people["boss"].id),
                                      "schedule_id": str(sid), "valid_from": "2027-01-04",
                                      "entra_id": "", "password": ""})
    assert "Alta registrada" in r.text
    e200 = session.query(Employee).filter_by(code="E200").one()
    r = c.post(f"/rh/empleados/{e200.id}/jornada",
               data={"token": tok, "schedule_id": str(people["schedule"].id), "valid_from": "2027-02-01"})
    assert "Jornada asignada" in r.text and "Matutina" in r.text
    for url in ["/rh/empleados", "/rh/jornadas", f"/rh/jornadas/{sid}",
                "/rh/reportes/extra?desde=2027-01-04&hasta=2027-01-10",
                f"/rh/kardex?empleado={e200.id}&desde=2027-01-04&hasta=2027-01-10", "/rh/firmas"]:
        resp = c.get(url)
        assert resp.status_code == 200, url
    csv = c.get("/rh/reportes/extra?desde=2027-01-04&hasta=2027-01-10&formato=csv")
    assert csv.headers["content-type"].startswith("text/csv") and "E200" in csv.content.decode("utf-8-sig")
    assert c.get(f"/rh/kardex?empleado={e200.id}&formato=csv").status_code == 200
    r = c.post("/rh/firmas/generar", data={"token": tok, "periodo": "week", "fecha": "2027-01-04"})
    assert "Resúmenes generados" in r.text
    get_settings.cache_clear()


def test_portal_rh_solo_admin(engine, session, people, monkeypatch):
    from presente.config import get_settings
    from presente.security import hash_password

    monkeypatch.setenv("PRESENTE_SECRET_KEY", "x" * 40)
    get_settings.cache_clear()
    people["boss"].password_hash = hash_password("claveDeJefe-12345")
    session.commit()
    from presente.web import create_app

    c = TestClient(create_app())
    tok = c.get("/login").text.split('name="token" value="')[1].split('"')[0]
    c.post("/login", data={"email": "sup@ejemplo.test", "password": "claveDeJefe-12345", "token": tok})
    assert c.get("/rh").status_code == 403
    assert c.get("/rh/reportes/extra").status_code == 403
    get_settings.cache_clear()
