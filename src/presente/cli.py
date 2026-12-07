"""Línea de comandos: `presente --help`."""

from __future__ import annotations

import json
import logging
import socket
import sys
from datetime import date, time
from pathlib import Path

import typer
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError, OperationalError

from presente import __version__
from presente.config import get_settings
from presente.db import session_scope
from presente.models import Employee, PeriodType, Role, WorkSchedule

app = typer.Typer(help="Presente: registro electrónico de jornada", no_args_is_help=True,
                  pretty_exceptions_show_locals=False)

MIN_PASSWORD = 12
PASTE_TIP = ("Tip: en PowerShell, para pegar dentro de un campo oculto usa clic derecho; "
             "Ctrl+V a veces no funciona. También puedes usar --mostrar.")


def _setup_logging() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("apscheduler").setLevel(logging.WARNING)


def _fail(msg: str, code: int = 1) -> None:
    typer.secho(msg, fg=typer.colors.RED, err=True)
    raise typer.Exit(code)


def _db_error(exc: Exception) -> None:
    detail = str(getattr(exc, "orig", exc)).splitlines()[0]
    _fail("No se pudo conectar a la base de datos.\n"
          f"  Detalle: {detail}\n"
          "  Revisa PRESENTE_DATABASE_URL en el archivo .env (usuario, contraseña, puerto)\n"
          "  y ejecuta 'presente diagnostico' para ver qué está leyendo Presente.")


def _ask_password(show: bool = False) -> str:
    """Pide una contraseña con reintentos; nunca termina con un error técnico."""
    for _ in range(3):
        pw = typer.prompt(f"Contraseña (mínimo {MIN_PASSWORD} caracteres)",
                          hide_input=not show).strip()
        if len(pw) < MIN_PASSWORD:
            typer.secho(f"Tiene {len(pw)} caracteres; se requieren {MIN_PASSWORD} o más.",
                        fg=typer.colors.YELLOW)
            if not show:
                typer.echo(PASTE_TIP)
            continue
        if not show and typer.prompt("Confirma la contraseña", hide_input=True).strip() != pw:
            typer.secho("Las contraseñas no coinciden; intenta de nuevo.", fg=typer.colors.YELLOW)
            continue
        return pw
    _fail("No se asignó contraseña después de 3 intentos.")
    return ""  # inalcanzable


def _employee(s, code: str) -> Employee:
    emp = s.scalar(select(Employee).where(Employee.code == code))
    if emp is None:
        _fail(f"No existe un empleado con código '{code}'. Usa 'presente listar-empleados'.")
    return emp


@app.command("version")
def version() -> None:
    """Muestra la versión instalada."""
    typer.echo(f"Presente {__version__}")


@app.command("migrar")
def migrate(sin_respaldo: bool = typer.Option(False, help="No sacar respaldo antes de actualizar")) -> None:
    """Crea o actualiza las tablas y las cuentas de sistema (RH y SIS).

    Si la base ya tiene datos y hay cambios pendientes, antes saca un respaldo automático.
    """
    from presente.maintenance import schema_status, upgrade_head
    from presente.services import backup

    settings = get_settings()
    try:
        current, head, has_tables = schema_status(settings.database_url)
        if has_tables and current != head and not sin_respaldo:
            if backup.is_supported(settings):
                try:
                    b = backup.create_backup(settings, "antes_de_migrar", "cli")
                    typer.echo(f"Respaldo previo: {b.path}")
                except backup.BackupError as exc:
                    _fail(f"No se pudo sacar el respaldo previo: {exc}\n"
                          "  Corrige el problema o, si ya tienes un respaldo, usa --sin-respaldo.")
            else:
                typer.secho("Aviso: esta base no es PostgreSQL; respáldala con las herramientas de "
                            "su motor antes de continuar.", fg=typer.colors.YELLOW)
        upgrade_head(settings.database_url)
        _ensure_hr()
    except OperationalError as exc:
        _db_error(exc)
    typer.echo("Base de datos al día.")


def _ensure_hr() -> None:
    """Garantiza las cuentas de sistema RH (Recursos Humanos) y SIS (Sistemas)."""
    from presente.maintenance import ensure_system_accounts

    settings = get_settings()
    try:
        accounts = ensure_system_accounts(settings)
    except IntegrityError:
        _fail("El correo de una cuenta de sistema ya lo usa otra persona. Define PRESENTE_RH_EMAIL "
              "y PRESENTE_SIS_EMAIL en .env con correos exclusivos y vuelve a ejecutar "
              "'presente migrar'.")
    names = {"RH": "Recursos Humanos", "SIS": "Sistemas"}
    for code, email, created, has_pw in accounts:
        if created:
            typer.secho(f"Cuenta de {names[code]} lista: código {code}, correo {email}.",
                        fg=typer.colors.GREEN)
        if not has_pw:
            typer.secho(f"  Asígnale contraseña para entrar al portal: presente cambiar-contrasena {code}",
                        fg=typer.colors.YELLOW)


@app.command("crear-jornada")
def create_schedule(nombre: str, inicio: str = "09:00", fin: str = "18:00",
                    comida: str = typer.Option("14:00", help="Hora de comida; vacío = sin comida"),
                    minutos_comida: int = 60,
                    dias: str = typer.Option("0,1,2,3,4", help="0=lunes ... 6=domingo"),
                    comida_pagada: bool = typer.Option(False, help="No puede salir a comer (art. 64)"),
                    ) -> None:
    """Crea una jornada."""
    from presente.services import hr

    try:
        start, end = time.fromisoformat(inicio), time.fromisoformat(fin)
        meal = time.fromisoformat(comida) if comida else None
        weekdays = {int(d) for d in dias.split(",") if d.strip()}
    except ValueError:
        _fail("Usa horas HH:MM (por ejemplo 09:00) y días como 0,1,2,3,4.")
    try:
        with session_scope() as s:
            sch = hr.create_schedule(s, name=nombre, weekdays=weekdays, start=start, end=end,
                                     meal_start=meal, meal_minutes=minutos_comida,
                                     meal_counts_as_work=comida_pagada, actor="cli")
            warnings = hr.schedule_warnings(sch)
    except hr.HRError as exc:
        _fail(str(exc))
    except OperationalError as exc:
        _db_error(exc)
    typer.echo(f"Jornada '{nombre}' creada.")
    for w in warnings:
        typer.secho(f"  Aviso: {w}", fg=typer.colors.YELLOW)


@app.command("crear-empleado")
def create_employee(
    codigo: str, nombre: str, correo: str,
    jornada: str = typer.Option("", help="Nombre de la jornada"),
    desde: str = typer.Option("", help="Fecha desde la que rige la jornada (AAAA-MM-DD); hoy si se omite"),
    supervisor: str = typer.Option("", help="Correo del supervisor (debe existir)"),
    rol: Role = typer.Option(Role.EMPLOYEE, help="employee | supervisor | admin"),
    entra_id: str = typer.Option("", help="ID de objeto de Entra (para Teams Turnos)"),
    con_contrasena: bool = typer.Option(False, help="Pedir contraseña para el portal"),
    mostrar: bool = typer.Option(False, help="Mostrar la contraseña al escribirla"),
) -> None:
    """Da de alta a una persona."""
    from presente.services import hr

    try:
        valid_from = date.fromisoformat(desde) if desde else None
    except ValueError:
        _fail("Fecha inválida en --desde; usa AAAA-MM-DD.")
    try:
        with session_scope() as s:
            sch_id = sup_id = None
            if jornada:
                sch = s.scalar(select(WorkSchedule).where(WorkSchedule.name == jornada))
                if sch is None:
                    _fail(f"No existe la jornada '{jornada}'. Créala con 'presente crear-jornada'.")
                sch_id = sch.id
            if supervisor:
                sup = s.scalar(select(Employee).where(Employee.email == supervisor.lower()))
                if sup is None:
                    _fail(f"No existe el supervisor '{supervisor}'. Créalo primero.")
                sup_id = sup.id
            dup = s.scalar(select(Employee).where(
                (Employee.code == codigo) | (Employee.email == correo.strip().lower())))
            if dup:
                _fail(f"Ya existe un empleado con ese código o correo ({dup.code}, {dup.email}).")
            password = _ask_password(mostrar) if con_contrasena else None
            hr.create_employee(s, code=codigo, name=nombre, email=correo, role=rol,
                               supervisor_id=sup_id, schedule_id=sch_id, valid_from=valid_from,
                               entra_id=entra_id or None, password=password, actor="cli")
    except hr.HRError as exc:
        _fail(str(exc))
    except OperationalError as exc:
        _db_error(exc)
    except IntegrityError:
        _fail("El código, correo o ID de Entra ya está registrado.")
    typer.echo(f"Empleado {codigo} creado.")


@app.command("asignar-supervisor")
def assign_supervisor(codigo: str, correo_supervisor: str) -> None:
    """Asigna (o cambia) el supervisor de una persona."""
    from presente import audit

    with session_scope() as s:
        emp = _employee(s, codigo)
        sup = s.scalar(select(Employee).where(Employee.email == correo_supervisor.lower()))
        if sup is None:
            _fail(f"No existe el supervisor '{correo_supervisor}'.")
        if sup.id == emp.id:
            _fail("Una persona no puede ser su propio supervisor.")
        if sup.role != Role.SUPERVISOR:
            _fail(f"{sup.email} no tiene rol de supervisor. Recursos Humanos no se asigna como "
                  "jefe: aprueba automáticamente a quien no tenga jefe disponible.")
        from presente.services.authority import would_create_cycle
        if would_create_cycle(emp, sup):
            _fail(f"No se puede: {sup.email} ya depende (directa o indirectamente) de {codigo}. "
                  "Se formaría una cadena circular en la que se aprobarían entre ellos.")
        before = emp.supervisor_id
        emp.supervisor_id = sup.id
        audit.record(s, actor="cli", action="employee.supervisor", entity="employee",
                     entity_id=emp.id, payload={"before": before, "after": sup.id})
    typer.echo(f"{codigo} ahora reporta a {correo_supervisor}.")


@app.command("asignar-jornada")
def assign_schedule(codigo: str, jornada: str,
                    desde: str = typer.Option("", help="Rige desde (AAAA-MM-DD); hoy si se omite"),
                    ) -> None:
    """Asigna (o cambia) la jornada de una persona a partir de una fecha."""
    from presente.services import hr

    try:
        valid_from = date.fromisoformat(desde) if desde else date.today()
    except ValueError:
        _fail("Fecha inválida en --desde; usa AAAA-MM-DD.")
    try:
        with session_scope() as s:
            emp = _employee(s, codigo)
            sch = s.scalar(select(WorkSchedule).where(WorkSchedule.name == jornada))
            if sch is None:
                _fail(f"No existe la jornada '{jornada}'.")
            hr.assign_schedule(s, emp, sch, valid_from, actor="cli")
    except hr.HRError as exc:
        _fail(str(exc))
    typer.echo(f"{codigo} tiene la jornada '{jornada}' a partir del {valid_from:%d/%m/%Y}.")


@app.command("ausencia")
def absence(codigo: str,
            hasta: str = typer.Option("", help="Último día de ausencia (AAAA-MM-DD)"),
            quitar: bool = typer.Option(False, help="Termina la ausencia")) -> None:
    """Marca a un supervisor como ausente: mientras tanto, Recursos Humanos aprueba por él."""
    from presente import audit

    if not quitar and not hasta:
        _fail("Indica --hasta AAAA-MM-DD o --quitar.")
    try:
        until = None if quitar else date.fromisoformat(hasta)
    except ValueError:
        _fail("Fecha inválida; usa AAAA-MM-DD.")
    with session_scope() as s:
        emp = _employee(s, codigo)
        before = emp.away_until
        emp.away_until = until
        audit.record(s, actor="cli", action="employee.away", entity="employee",
                     entity_id=emp.id, payload={"before": before, "after": until})
        n = s.scalar(select(func.count(Employee.id)).where(Employee.supervisor_id == emp.id))
    if until:
        typer.echo(f"{codigo} ausente hasta {until}. Recursos Humanos aprobará a sus {n} persona(s).")
    else:
        typer.echo(f"{codigo} vuelve a aprobar a su equipo.")


@app.command("cambiar-contrasena")
def change_password(codigo: str,
                    mostrar: bool = typer.Option(False, help="Mostrar la contraseña al escribirla"),
                    forzar_cambio: bool = typer.Option(False, help="Obligar a cambiarla al entrar"),
                    ) -> None:
    """Asigna o cambia la contraseña del portal de cualquier cuenta (acceso de emergencia)."""
    from presente.services.accounts import AccountError, set_password_by_admin

    with session_scope() as s:
        emp = _employee(s, codigo)
        try:
            set_password_by_admin(s, emp, _ask_password(mostrar), "cli", force_change=forzar_cambio)
        except AccountError as exc:
            _fail(str(exc))
        email = emp.email
    typer.echo(f"Contraseña actualizada para {email}.")


@app.command("listar-empleados")
def list_employees() -> None:
    """Lista personas con su rol, jornada, supervisor y si tienen contraseña."""
    from presente.services.authority import supervisor_available

    today = date.today()

    def boss(e: Employee) -> str:
        if e.role == Role.SYSTEMS:
            return "(sistemas)"
        if e.role == Role.ADMIN:
            return "(admin)"
        if e.supervisor is None:
            return "SIN JEFE -> RH"
        if supervisor_available(e, today) is None:
            return f"{e.supervisor.email} (ausente -> RH)"
        return e.supervisor.email

    try:
        with session_scope() as s:
            emps = s.scalars(select(Employee).order_by(Employee.code)).all()
            from presente.services.hr import next_schedule

            def jornada(e: Employee) -> str:
                nxt = next_schedule(s, e, today)
                cur = e.schedule.name if e.schedule else "-"
                return f"{cur} ({nxt[0].name} desde {nxt[1]:%d/%m/%Y})" if nxt else cur

            rows = [(e.code, e.full_name, e.email, e.role.value, jornada(e), boss(e),
                     "sí" if e.password_hash else "no",
                     ("sí" if e.active else "no")
                     + (f" (ausente hasta {e.away_until})" if e.away_until and e.away_until >= today
                        else ""))
                    for e in emps]
    except OperationalError as exc:
        _db_error(exc)
    if not rows:
        typer.echo("No hay empleados registrados.")
        return
    head = ("Código", "Nombre", "Correo", "Rol", "Jornada", "Supervisor", "Contraseña", "Activo")
    widths = [max(len(str(x)) for x in col) for col in zip(head, *rows, strict=False)]
    for r in (head, *rows):
        typer.echo("  ".join(str(v).ljust(w) for v, w in zip(r, widths, strict=False)))


@app.command("importar")
def import_file(archivo: Path, formato: str = typer.Option("csv", help="csv | zkteco")) -> None:
    """Importa un archivo batch de reloj checador."""
    from presente.ingest.base import IngestError
    from presente.ingest.csv_batch import CsvSource, ZktecoAttlogSource
    from presente.ingest.service import import_from_source

    if not archivo.is_file():
        _fail(f"No se encontró el archivo {archivo}.")
    settings = get_settings()
    content = archivo.read_bytes()
    src = ZktecoAttlogSource(content, settings.tz) if formato == "zkteco" \
        else CsvSource(content, settings.tz)
    try:
        with session_scope() as s:
            r = import_from_source(s, src, tz=settings.tz, actor="cli", raw=content,
                                   file_name=archivo.name)
    except IngestError as exc:
        _fail(f"Archivo no válido: {exc}")
    except OperationalError as exc:
        _db_error(exc)
    if r.already_imported:
        typer.echo("Este archivo ya se había importado; no se hizo nada.")
        return
    typer.echo(f"Importadas: {r.imported}  Duplicadas: {r.duplicates}  Rechazadas: {len(r.rejected)}")
    for line in r.rejected[:50]:
        typer.echo(f"  - {line}")


@app.command("importar-empleados")
def import_employees(archivo: Path,
                     aplicar: bool = typer.Option(False, help="Guardar (sin esto solo revisa)")) -> None:
    """Carga masiva de personas desde Excel (.xlsx) o CSV. Primero revisa; con --aplicar guarda."""
    from presente.services import hr, hr_import

    if not archivo.is_file():
        _fail(f"No se encontró el archivo {archivo}.")
    with session_scope() as s:
        a = hr_import.analyze(s, archivo.name, archivo.read_bytes())
        for e in a.file_errors:
            typer.secho(e, fg=typer.colors.RED)
        for r in a.rows:
            if r.errors:
                typer.secho(f"  Fila {r.line} ({r.code}): {' '.join(r.errors)}", fg=typer.colors.RED)
        typer.echo(f"Altas: {a.count('nuevo')}  Actualizaciones: {a.count('actualizar')}  "
                   f"Sin cambios: {a.count('sin_cambios')}  Con errores: {a.count('error')}")
        if not a.ok:
            _fail("No se guardó nada. Corrige el archivo y vuelve a intentar.")
        if not aplicar:
            typer.echo("Revisión correcta. Para guardar, repite el comando con --aplicar.")
            return
        try:
            r = hr_import.apply(s, a, "cli")
        except hr.HRError as exc:
            _fail(f"No se importó nada: {exc}")
    typer.secho(f"Importado: {r['nuevos']} altas, {r['actualizados']} actualizaciones.",
                fg=typer.colors.GREEN)


@app.command("sincronizar-turnos")
def sync_shifts() -> None:
    """Descarga las tarjetas de tiempo de Teams Turnos (Shifts)."""
    _setup_logging()
    from presente.scheduler import job_sync_shifts

    job_sync_shifts(get_settings())


@app.command("generar-resumenes")
def gen_statements(periodo: PeriodType = PeriodType.WEEK,
                   fecha: str = typer.Option("", help="Fecha dentro del periodo (AAAA-MM-DD)")) -> None:
    """Genera (o actualiza) los resúmenes del periodo para todas las personas activas."""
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
        emp = _employee(s, codigo)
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
        _fail(f"ALERTA: la cadena se rompe en el registro {bad}.", code=2)


@app.command("respaldar")
def make_backup(motivo: str = typer.Option("manual", help="Motivo corto (va en el nombre)")) -> None:
    """Saca un respaldo de la base de datos (PostgreSQL) a la carpeta de respaldos."""
    from presente.services import backup

    try:
        b = backup.create_backup(get_settings(), motivo, "cli")
    except backup.BackupError as exc:
        _fail(str(exc))
    except OperationalError as exc:
        _db_error(exc)
    typer.echo(f"Respaldo creado: {b.path} ({b.size / 1_048_576:.1f} MB)")


@app.command("respaldos")
def list_backups_cmd() -> None:
    """Lista los respaldos disponibles."""
    from presente.services import backup

    settings = get_settings()
    items = backup.list_backups(settings)
    typer.echo(f"Carpeta: {backup.backup_dir(settings)}")
    if not items:
        typer.echo("No hay respaldos.")
        return
    for b in items:
        huella = "con huella" if b.has_hash else "SIN huella"
        typer.echo(f"  {b.name}  {b.size / 1_048_576:8.1f} MB  {huella}")


@app.command("verificar-respaldo")
def verify_backup_cmd(archivo: str) -> None:
    """Comprueba la huella SHA-256 y que el respaldo se pueda leer."""
    from presente.services import backup

    try:
        ok, detail = backup.verify_backup(get_settings(), archivo)
    except backup.BackupError as exc:
        _fail(str(exc))
    typer.secho(("Correcto: " if ok else "Atención: ") + detail,
                fg=typer.colors.GREEN if ok else typer.colors.YELLOW)
    if not ok:
        raise typer.Exit(1)


@app.command("restaurar")
def restore_cmd(archivo: str,
                motivo: str = typer.Option(..., help="Por qué se restaura (queda en la bitácora)"),
                si: bool = typer.Option(False, "--si", help="No pedir confirmación")) -> None:
    """Restaura un respaldo. Antes saca un respaldo de seguridad del estado actual."""
    from presente.services import backup

    typer.secho("ATENCIÓN: la base de datos volverá al estado de ese respaldo. Lo registrado "
                "después se perderá (queda en el respaldo de seguridad que se saca antes).",
                fg=typer.colors.YELLOW)
    if not si and typer.prompt("Escribe RESTAURAR para continuar") != "RESTAURAR":
        _fail("Cancelado.")
    try:
        r = backup.restore_backup(get_settings(), archivo, "cli", motivo)
    except backup.BackupError as exc:
        _fail(str(exc))
    typer.secho(f"Restaurado {r['restored']}. Respaldo de seguridad previo: {r['safety_backup']}",
                fg=typer.colors.GREEN)
    typer.echo("Si Presente estaba corriendo en otra ventana, reinícialo (Ctrl+C y presente servir).")


def _port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


@app.command("diagnostico")
def diagnose() -> None:
    """Revisa configuración, base de datos y puerto, sin mostrar secretos."""
    from sqlalchemy.engine import make_url

    from presente.db import get_engine

    ok = True

    def line(good: bool, msg: str) -> None:
        nonlocal ok
        ok = ok and good
        typer.secho(("  [OK]    " if good else "  [FALLA] ") + msg,
                    fg=typer.colors.GREEN if good else typer.colors.RED)

    typer.echo(f"Presente {__version__} · Python {sys.version.split()[0]}")
    env = Path.cwd() / ".env"
    line(env.is_file(), f"Archivo .env en {Path.cwd()}" if env.is_file()
         else f"No hay .env en {Path.cwd()} (ejecuta los comandos desde la carpeta del proyecto)")
    try:
        settings = get_settings()
    except Exception as exc:  # noqa: BLE001
        line(False, f"Configuración inválida: {exc}")
        raise typer.Exit(1) from None

    url = make_url(settings.database_url)
    pw = url.password or ""
    line(pw not in ("", "CAMBIAR"),
         f"Base de datos: {url.render_as_string(hide_password=True)} "
         f"(contraseña de {len(pw)} caracteres)")
    try:
        with get_engine().connect() as conn:
            conn.execute(text("select 1"))
            try:
                rev = conn.execute(text("select version_num from alembic_version")).scalar()
            except Exception:  # noqa: BLE001
                rev = None
        line(True, "Conexión a la base de datos")
        line(rev is not None, f"Esquema en versión {rev}" if rev
             else "Tablas sin crear: ejecuta 'presente migrar'")
        if rev:
            from presente.services.authority import HR_CODE, SIS_CODE, admins, orphans

            with session_scope() as s:
                n_emp = s.scalar(select(func.count(Employee.id)))
                n_sch = s.scalar(select(func.count(WorkSchedule.id)))
                hr = s.scalar(select(Employee).where(Employee.code == HR_CODE))
                sis = s.scalar(select(Employee).where(Employee.code == SIS_CODE))
                sis_pw = bool(sis and sis.password_hash)
                n_admin = len(admins(s))
                sin_jefe = [e.code for e in orphans(s, date.today())]
            typer.echo(f"          {n_emp} personas, {n_sch} jornadas registradas")
            line(hr is not None and hr.role == Role.ADMIN and hr.active,
                 "Cuenta de Recursos Humanos (RH)" if hr else
                 "Falta la cuenta de Recursos Humanos: ejecuta 'presente migrar'")
            if hr is not None:
                line(bool(hr.password_hash), "RH tiene contraseña" if hr.password_hash else
                     f"RH sin contraseña: presente cambiar-contrasena {HR_CODE}")
            line(n_admin >= 1, f"{n_admin} cuenta(s) de administrador activa(s)")
            line(sis is not None and sis_pw, "Cuenta de Sistemas (SIS) con contraseña" if sis_pw else
                 "Cuenta de Sistemas sin contraseña o inexistente: 'presente migrar' y "
                 f"'presente cambiar-contrasena {SIS_CODE}'")
            if sin_jefe:
                typer.secho(f"  [AVISO] Sin jefe disponible (las aprueba RH): {', '.join(sin_jefe)}",
                            fg=typer.colors.YELLOW)
    except OperationalError as exc:
        line(False, "Conexión a la base de datos: "
             + str(getattr(exc, "orig", exc)).splitlines()[0])

    line(len(settings.secret_key) >= 32 and "CAMBIAR" not in settings.secret_key,
         "PRESENTE_SECRET_KEY configurada")
    free = _port_free(settings.host, settings.port)
    line(free, f"Puerto {settings.port} libre en {settings.host}" if free
         else f"Puerto {settings.port} ocupado por otro programa: cambia PRESENTE_PORT y "
              "PRESENTE_BASE_URL en .env")
    line(settings.base_url.rstrip("/").endswith(f":{settings.port}")
         or settings.base_url.startswith("https://"),
         f"PRESENTE_BASE_URL = {settings.base_url}")
    typer.echo(f"  [INFO]  Avisos por: {settings.notifier}"
               + ("" if settings.notifier == "console" else
                  " (URL configurada)" if settings.teams_workflow_url else " (FALTA la URL)"))
    typer.echo(f"  [INFO]  Teams Turnos: {len(settings.team_ids)} equipo(s) configurado(s)")
    typer.echo("Todo en orden." if ok else "Corrige lo marcado como FALLA.")
    if not ok:
        raise typer.Exit(1)


@app.command("servir")
def serve() -> None:
    """Inicia el portal web y las tareas programadas."""
    import uvicorn

    from presente import scheduler
    from presente.web import create_app

    _setup_logging()
    settings = get_settings()
    if not _port_free(settings.host, settings.port):
        _fail(f"El puerto {settings.port} ya está en uso por otro programa.\n"
              f"  Cambia PRESENTE_PORT y PRESENTE_BASE_URL en .env (por ejemplo 8091).")
    try:
        app_ = create_app()
    except RuntimeError as exc:
        _fail(str(exc))
    if settings.scheduler_enabled:
        scheduler.start(settings)
    typer.secho(f"Presente disponible en {settings.base_url}  (Ctrl+C para detener)",
                fg=typer.colors.GREEN)
    uvicorn.run(app_, host=settings.host, port=settings.port, log_level="warning")


if __name__ == "__main__":
    app()
