"""Pruebas de la línea de comandos (datos ficticios, SQLite en memoria)."""

from typer.testing import CliRunner

from presente.cli import app
from presente.models import Employee
from presente.security import verify_password

runner = CliRunner()


def test_version():
    r = runner.invoke(app, ["version"])
    assert r.exit_code == 0 and "Presente" in r.output


def test_crear_empleado_reintenta_contrasena_corta(engine, session, people):
    r = runner.invoke(app, ["crear-empleado", "S002", "Sup Dos", "sup2@ejemplo.test",
                            "--jornada", "Oficina", "--rol", "supervisor", "--con-contrasena"],
                      input="corta\nunaClaveLarga123\nunaClaveLarga123\n")
    assert r.exit_code == 0, r.output
    assert "Tiene 5 caracteres" in r.output and "clic derecho" in r.output
    session.expire_all()
    emp = session.query(Employee).filter_by(code="S002").one()
    assert verify_password("unaClaveLarga123", emp.password_hash)


def test_crear_empleado_confirmacion_distinta_y_tres_intentos(engine, people):
    r = runner.invoke(app, ["crear-empleado", "E010", "X", "x@ejemplo.test", "--con-contrasena"],
                      input="a\nb\nc\n")
    assert r.exit_code == 1
    assert "3 intentos" in r.output


def test_crear_empleado_validaciones(engine, people):
    r = runner.invoke(app, ["crear-empleado", "E011", "X", "x@ejemplo.test", "--jornada", "NoExiste"])
    assert r.exit_code == 1 and "No existe la jornada" in r.output
    r = runner.invoke(app, ["crear-empleado", "E012", "X", "x@ejemplo.test",
                            "--supervisor", "nadie@ejemplo.test"])
    assert r.exit_code == 1 and "No existe el supervisor" in r.output
    r = runner.invoke(app, ["crear-empleado", "E001", "Repetido", "otro@ejemplo.test"])
    assert r.exit_code == 1 and "Ya existe" in r.output


def test_asignar_supervisor_y_jornada(engine, session, people):
    r = runner.invoke(app, ["asignar-supervisor", "E002", "sup@ejemplo.test"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(app, ["asignar-supervisor", "E002", "e001@ejemplo.test"])
    assert r.exit_code == 1 and "no tiene rol" in r.output
    r = runner.invoke(app, ["asignar-supervisor", "S001", "sup@ejemplo.test"])
    assert r.exit_code == 1 and "propio supervisor" in r.output
    r = runner.invoke(app, ["asignar-jornada", "E002", "Oficina"])
    assert r.exit_code == 0
    session.expire_all()
    e2 = session.query(Employee).filter_by(code="E002").one()
    assert e2.supervisor_id == people["boss"].id


def test_cambiar_contrasena_visible(engine, session, people):
    r = runner.invoke(app, ["cambiar-contrasena", "E001", "--mostrar"], input="otraClaveLarga99\n")
    assert r.exit_code == 0, r.output
    session.expire_all()
    assert verify_password("otraClaveLarga99", session.get(Employee, people["worker"].id).password_hash)


def test_listar_empleados(engine, people):
    r = runner.invoke(app, ["listar-empleados"])
    assert r.exit_code == 0
    assert "E001" in r.output and "sup@ejemplo.test" in r.output and "Contraseña" in r.output


def test_empleado_inexistente(engine, people):
    r = runner.invoke(app, ["cambiar-contrasena", "NOPE"])
    assert r.exit_code == 1 and "listar-empleados" in r.output
