"""Línea de comandos: `presente --help`."""

from __future__ import annotations

import getpass
import json
import logging
from datetime import date, time
from pathlib import Path

import typer
from sqlalchemy import select

from presente.config import get_settings
from presente.db import session_scope
from presente.models import Employee, PeriodType, Role, WorkSchedule

app = typer.Typer(help="Presente: registro electrónico de jornada", no_args_is_help=True)


def _setup_logging() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@app.command("migrar")
def migrate() -> None:
    """Crea o actualiza las tablas (alembic upgrade head)."""
    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parents[2]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    cfg.set_main_option("sqlalchemy.url", get_settings().database_url)
    command.upgrade(cfg, "head")
    typer.echo("Base de datos al día.")


@app.command("crear-jornada")
def create_schedule(nombre: str, inicio: str = "09:00", fin: str = "18:00",
                    comida: str = "14:00", minutos_comida: int = 60,
                    dias: str = "0,1,2,3,4") -> None:
    """Crea una jornada (días: 0=lunes ... 6=domingo)."""
    with session_scope() as s:
        s.add(WorkSchedule(name=nombre, weekdays=dias, start_time=time.fromisoformat(inicio),
                           end_time=time.fromisoformat(fin),
                           meal_start=time.fromisoformat(comida) if comida else None,
                           meal_minutes=minutos_comida))
    typer.echo(f"Jornada '{nombre}' creada.")


@app.command("crear-empleado")
def create_employee(codigo: str, nombre: str, correo: str, jornada: str = "",
                    supervisor: str = "", rol: Role = Role.EMPLOYEE, entra_id: str = "",
                    con_contrasena: bool = False) -> None:
    """Da de alta a una persona. --supervisor recibe el correo del supervisor."""
    from presente import audit
    from presente.security import hash_password

    with session_scope() as s:
        sch = s.scalar(select(WorkSchedule).where(WorkSchedule.name == jornada)) if jornada else None
        sup = s.scalar(select(Employee).where(Employee.email == supervisor.lower())) \
            if supervisor else None
        emp = Employee(code=codigo, full_name=nombre, email=correo.lower(), role=rol,
                       schedule_id=sch.id if sch else None, supervisor_id=sup.id if sup else None,
                       entra_object_id=entra_id or None)
        if con_contrasena:
            emp.password_hash = hash_password(getpass.getpass("Contraseña (mín. 12): "))
        s.add(emp)
        s.flush()
        audit.record(s, actor="cli", action="employee.create", entity="employee",
                     entity_id=emp.id, payload={"code": codigo, "role": rol})
    typer.echo(f"Empleado {codigo} creado.")


@app.command("importar")
def import_file(archivo: Path, formato: str = typer.Option("csv", help="csv | zkteco")) -> None:
    """Importa un archivo batch de reloj checador."""
    from presente.ingest.csv_batch import CsvSource, ZktecoAttlogSource
    from presente.ingest.service import import_from_source

    settings = get_settings()
    content = archivo.read_bytes()
    src = ZktecoAttlogSource(content, settings.tz) if formato == "zkteco" \
        else CsvSource(content, settings.tz)
    with session_scope() as s:
        r = import_from_source(s, src, tz=settings.tz, actor="cli", raw=content,
                               file_name=archivo.name)
    if r.already_imported:
        typer.echo("Este archivo ya se había importado; no se hizo nada.")
        return
    typer.echo(f"Importadas: {r.imported}  Duplicadas: {r.duplicates}  Rechazadas: {len(r.rejected)}")
    for line in r.rejected[:50]:
        typer.echo(f"  - {line}")


@app.command("sincronizar-turnos")
def sync_shifts() -> None:
    """Descarga las tarjetas de tiempo de Teams Turnos (Shifts)."""
    _setup_logging()
    from presente.scheduler import job_sync_shifts

    job_sync_shifts(get_settings())


@app.command("generar-resumenes")
def gen_statements(periodo: PeriodType = PeriodType.WEEK,
                   fecha: str = typer.Option("", help="Fecha dentro del periodo (AAAA-MM-DD)")) -> None:
    from presente.services import statements

    settings = get_settings()
    ref = date.fromisoformat(fecha) if fecha else date.today()
    with session_scope() as s:
        n = 0
        for emp in s.scalars(select(Employee).where(Employee.active.is_(True))):
            statements.generate(s, emp, periodo, ref, settings.tz, actor="cli")
            n += 1
    typer.echo(f"Resúmenes generados/verificados: {n}")


@app.command("calcular")
def calculate(codigo: str, desde: str, hasta: str) -> None:
    """Muestra el cálculo de jornada de una persona (JSON)."""
    from presente.services.timesheet import compute

    settings = get_settings()
    with session_scope() as s:
        emp = s.scalar(select(Employee).where(Employee.code == codigo))
        if emp is None:
            raise typer.BadParameter("Empleado no encontrado")
        res = compute(s, emp, date.fromisoformat(desde), date.fromisoformat(hasta), settings.tz)
    typer.echo(json.dumps(res.as_dict(), ensure_ascii=False, indent=2))


@app.command("verificar-bitacora")
def verify_audit() -> None:
    """Comprueba que la bitácora de auditoría no haya sido alterada."""
    from presente.audit import verify_chain

    with session_scope() as s:
        ok, bad = verify_chain(s)
    if ok:
        typer.echo("Bitácora íntegra.")
    else:
        typer.echo(f"ALERTA: la cadena se rompe en el registro {bad}.")
        raise typer.Exit(code=2)


@app.command("servir")
def serve() -> None:
    """Inicia el portal web y las tareas programadas."""
    import uvicorn

    from presente import scheduler
    from presente.web import create_app

    _setup_logging()
    settings = get_settings()
    if settings.scheduler_enabled:
        scheduler.start(settings)
    uvicorn.run(create_app(), host=settings.host, port=settings.port)


if __name__ == "__main__":
    app()
