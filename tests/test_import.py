"""Carga masiva de personas (Excel/CSV) y correo de cuentas de sistema."""

import io
from datetime import date, datetime, time

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from typer.testing import CliRunner

from presente.cli import app
from presente.config import get_settings
from presente.models import AuditLog, Employee, PeriodType, Punch, PunchKind, Role
from presente.security import hash_password
from presente.services import accounts, hr, hr_import, statements
from presente.services.authority import ensure_hr_account, ensure_systems_account
from tests.conftest import TZ

HEAD = ["numero_empleado", "nombre", "correo", "rol", "correo_jefe", "jornada", "vigente_desde",
        "id_entra"]
TODAY = date(2026, 12, 7)


def xlsx(rows, head=HEAD) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Empleados"
    ws.append(head)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def analyze(session, rows, name="personas.xlsx"):
    return hr_import.analyze(session, name, xlsx(rows), TODAY)


def test_plantilla_es_valida_y_trae_jornadas(session, people):
    content = hr_import.template_xlsx(session)
    wb = load_workbook(io.BytesIO(content))
    assert wb.sheetnames == ["Instrucciones", "Empleados", "Jornadas"]
    assert [c.value for c in wb["Empleados"][1]] == HEAD
    assert wb["Jornadas"]["A2"].value == "Oficina"
    a = hr_import.analyze(session, "plantilla.xlsx", content, TODAY)
    assert a.ok and a.count("nuevo") == 2  # filas de ejemplo: jefa + persona a su cargo


def test_alta_actualizacion_y_sin_cambios(session, people):
    rows = [
        ["S200", "Nueva Jefa", "jefa@ejemplo.test", "supervisor", "", "Oficina", "2027-01-04", ""],
        ["E200", "Nuevo Empleado", "e200@ejemplo.test", "empleado", "jefa@ejemplo.test", "Oficina",
         "04/01/2027", "11111111-2222-3333-4444-555555555555"],
        ["E001", "Persona Demo Renombrada", "e001@ejemplo.test", "empleado", "sup@ejemplo.test", "", "", ""],
        ["E002", "Otra Persona", "e002@ejemplo.test", "", "", "", "", ""],
    ]
    a = analyze(session, rows)
    assert a.ok, [r.errors for r in a.rows]
    assert [r.action for r in a.rows] == ["nuevo", "nuevo", "actualizar", "sin_cambios"]
    assert "nombre" in a.rows[2].changes[0]
    summary = hr_import.apply(session, a, "rh@ejemplo.test", TODAY)
    assert summary == {"nuevos": 2, "actualizados": 1, "sin_cambios": 1}
    e200 = session.query(Employee).filter_by(code="E200").one()
    assert e200.supervisor.code == "S200" and e200.entra_object_id.startswith("1111")
    assert hr.schedule_on(session, e200, date(2027, 1, 4)).name == "Oficina"
    assert hr.schedule_on(session, e200, date(2027, 1, 3)) is None
    assert session.query(Employee).filter_by(code="E001").one().full_name == "Persona Demo Renombrada"
    assert session.query(AuditLog).filter_by(action="employee.bulk_import").count() == 1


@pytest.mark.parametrize("row,expected", [
    (["E300", "X", "correo-malo", "", "", "", "", ""], "Correo no válido"),
    (["E300", "X", "e001@ejemplo.test", "", "", "", "", ""], "ya lo usa Persona Demo"),
    (["E300", "X", "x@ejemplo.test", "gerente", "", "", "", ""], "Rol no válido"),
    (["E300", "X", "x@ejemplo.test", "", "nadie@ejemplo.test", "", "", ""], "no existe ni viene"),
    (["E300", "X", "x@ejemplo.test", "", "e002@ejemplo.test", "", "", ""], "no es un supervisor"),
    (["E300", "X", "x@ejemplo.test", "", "", "Inexistente", "", ""], "No existe la jornada"),
    (["E300", "X", "x@ejemplo.test", "", "", "", "31/31/2027", ""], "Fecha no válida"),
    (["E300", "X", "x@ejemplo.test", "", "", "", "", "no-es-uuid"], "ID de Entra no válido"),
    (["RH", "X", "x@ejemplo.test", "", "", "", "", ""], "cuenta de sistema"),
    (["", "X", "x@ejemplo.test", "", "", "", "", ""], "Falta el número"),
    (["E300", "X", "x@ejemplo.test", "", "x@ejemplo.test", "", "", ""], "propio jefe"),
])
def test_errores_por_fila(session, people, row, expected):
    a = analyze(session, [row])
    assert not a.ok
    assert expected in " ".join(a.rows[0].errors)
    with pytest.raises(hr.HRError):
        hr_import.apply(session, a, "rh")


def test_repetidos_dentro_del_archivo(session, people):
    a = analyze(session, [["E300", "A", "a@ejemplo.test", "", "", "", "", ""],
                          ["E300", "B", "a@ejemplo.test", "", "", "", "", ""]])
    errs = " ".join(a.rows[1].errors)
    assert "número de empleado se repite en la fila 2" in errs and "correo se repite" in errs


def test_detecta_cadena_circular(session, people):
    # S001 (supervisor existente) pasaría a reportar a S300, y S300 a S001.
    a = analyze(session, [
        ["S300", "Jefe Nuevo", "s300@ejemplo.test", "supervisor", "sup@ejemplo.test", "", "", ""],
        ["S001", "Supervisora Demo", "sup@ejemplo.test", "supervisor", "s300@ejemplo.test", "", "", ""],
    ])
    assert not a.ok and any("círculo" in " ".join(r.errors) for r in a.rows)


def test_no_quita_rol_a_jefe_con_equipo(session, people):
    a = analyze(session, [["S001", "Supervisora Demo", "sup@ejemplo.test", "empleado", "", "", "", ""]])
    assert "a cargo" in " ".join(a.rows[0].errors)
    # Si en el mismo archivo su equipo pasa a otro jefe, sí se permite.
    a = analyze(session, [
        ["S400", "Otra Jefa", "s400@ejemplo.test", "supervisor", "", "", "", ""],
        ["E001", "Persona Demo", "e001@ejemplo.test", "empleado", "s400@ejemplo.test", "", "", ""],
        ["S001", "Supervisora Demo", "sup@ejemplo.test", "empleado", "", "", "", ""],
    ])
    assert a.ok, [r.errors for r in a.rows]


def test_no_cambia_jornada_en_periodo_firmado(session, people):
    w, boss = people["worker"], people["boss"]
    for t, k in [(time(9), PunchKind.IN), (time(18), PunchKind.OUT)]:
        session.add(Punch(employee_id=w.id, ts=datetime.combine(date(2026, 11, 30), t, tzinfo=TZ),
                          kind=k, source="t"))
    hr.create_schedule(session, name="Corta", weekdays={0}, start=time(9), end=time(15),
                       meal_start=None, actor="t")
    st = statements.generate(session, w, PeriodType.WEEK, date(2026, 11, 30), TZ)
    statements.sign(session, statement=st, signer=w, accepted=True)
    statements.sign(session, statement=st, signer=boss, accepted=True)
    a = analyze(session, [["E001", "Persona Demo", "e001@ejemplo.test", "", "sup@ejemplo.test",
                           "Corta", "2026-12-01", ""]])
    assert "ya está firmado" in " ".join(a.rows[0].errors)


def test_csv_con_punto_y_coma_y_encabezados_con_acentos(session, people):
    content = ("Número de empleado;Nombre completo;Correo electrónico;Rol;Jefe directo\n"
               "E500;Ana Pérez;ana.perez@ejemplo.test;empleado;sup@ejemplo.test\n").encode("cp1252")
    a = hr_import.analyze(session, "personas.csv", content, TODAY)
    assert a.ok and a.rows[0].name == "Ana Pérez"


def test_archivo_sin_columnas_obligatorias(session, people):
    a = hr_import.analyze(session, "x.xlsx", xlsx([["a"]], head=["nombre"]), TODAY)
    assert not a.ok and "Faltan columnas" in a.file_errors[0]
    a = hr_import.analyze(session, "x.pdf", b"%PDF", TODAY)
    assert ".xlsx" in a.file_errors[0]


def test_cli_importar_empleados(engine, session, people, tmp_path):
    f = tmp_path / "personas.xlsx"
    f.write_bytes(xlsx([["E600", "Por Consola", "e600@ejemplo.test", "", "sup@ejemplo.test", "", "", ""]]))
    runner = CliRunner()
    r = runner.invoke(app, ["importar-empleados", str(f)])
    assert r.exit_code == 0 and "--aplicar" in r.output
    assert session.query(Employee).filter_by(code="E600").count() == 0
    r = runner.invoke(app, ["importar-empleados", str(f), "--aplicar"])
    assert r.exit_code == 0 and "1 altas" in r.output
    session.expire_all()
    assert session.query(Employee).filter_by(code="E600").one().supervisor.code == "S001"


def _login(c, email, pw):
    tok = c.get("/login").text.split('name="token" value="')[1].split('"')[0]
    return c.post("/login", data={"email": email, "password": pw, "token": tok})


def _tok(html):
    return html.split('name="token" value="')[1].split('"')[0]


def test_portal_carga_masiva(engine, session, people, monkeypatch):
    monkeypatch.setenv("PRESENTE_SECRET_KEY", "x" * 40)
    monkeypatch.setenv("PRESENTE_DATABASE_URL", "sqlite://")
    get_settings.cache_clear()
    rh, _ = ensure_hr_account(session, "rh@ejemplo.test")
    rh.password_hash = hash_password("claveDeRH-123456")
    session.commit()
    from presente.web import create_app

    c = TestClient(create_app())
    _login(c, "rh@ejemplo.test", "claveDeRH-123456")
    r = c.get("/rh/empleados/importar")
    assert "Descarga la plantilla" in r.text
    tok = _tok(r.text)
    tpl = c.get("/rh/empleados/plantilla.xlsx")
    assert tpl.status_code == 200 and tpl.content[:2] == b"PK"
    bad = xlsx([["E700", "Mal", "malo", "", "", "", "", ""]])
    r = c.post("/rh/empleados/importar", data={"token": tok},
               files={"archivo": ("p.xlsx", bad, "application/octet-stream")})
    assert "Correo no válido" in r.text and "Confirmar e importar" not in r.text
    good = xlsx([["E700", "Bien Cargada", "e700@ejemplo.test", "", "sup@ejemplo.test", "Oficina",
                  "2027-01-04", ""]])
    r = c.post("/rh/empleados/importar", data={"token": tok},
               files={"archivo": ("p.xlsx", good, "application/octet-stream")})
    assert "Confirmar e importar" in r.text
    stored = r.text.split('name="archivo" value="')[1].split('"')[0]
    r = c.post("/rh/empleados/importar/confirmar", data={"token": tok, "archivo": "otro.xlsx"})
    assert "expiró" in r.text
    r = c.post("/rh/empleados/importar/confirmar", data={"token": tok, "archivo": stored})
    assert "1 altas" in r.text
    session.expire_all()
    assert session.query(Employee).filter_by(code="E700").one().full_name == "Bien Cargada"
    get_settings.cache_clear()


def test_sistemas_cambia_correo_de_cuentas_de_sistema(session, people):
    rh, _ = ensure_hr_account(session, "rh@ejemplo.test")
    sis, _ = ensure_systems_account(session, "sis@ejemplo.test")
    accounts.change_system_email(session, sis, sis, "Sistemas.Presente@Ejemplo.test")
    assert sis.email == "sistemas.presente@ejemplo.test"
    accounts.change_system_email(session, sis, rh, "rh.presente@ejemplo.test")
    with pytest.raises(accounts.AccountError, match="Recursos Humanos"):
        accounts.change_system_email(session, sis, people["worker"], "x@ejemplo.test")
    with pytest.raises(accounts.AccountError, match="ya lo usa"):
        accounts.change_system_email(session, sis, rh, "e001@ejemplo.test")
    with pytest.raises(accounts.AccountError, match="Solo Sistemas"):
        accounts.change_system_email(session, rh, rh, "otro@ejemplo.test")
    assert rh.role == Role.ADMIN
