"""Portal de Sistemas (/sistemas). Solo la cuenta con rol "systems".

- /sistemas            estado: versión, esquema, conexión, bitácora, respaldos, espacio en disco
- /sistemas/respaldos  generar, verificar, descargar y restaurar respaldos; bitácora de respaldos
- /sistemas/cuentas    contraseñas de RH, jefes y empleados (asignar o generar temporal)

Sistemas no aprueba horas ni ve reportes de asistencia (segregación de funciones, ADR 0009).
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from sqlalchemy import func, or_, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from presente import __version__
from presente.config import get_settings
from presente.models import Employee, Role
from presente.services import accounts, backup


def register_sis_routes(app: FastAPI, *, get_db, current_user, render, check_csrf, tz) -> None:

    def systems(user: Employee = Depends(current_user)) -> Employee:
        if user.role != Role.SYSTEMS:
            raise HTTPException(status_code=403, detail="Solo Sistemas")
        return user

    def back(url: str, msg: str) -> RedirectResponse:
        sep = "&" if "?" in url else "?"
        return RedirectResponse(f"{url}{sep}msg={quote(msg)}", status_code=303)

    # ------------------------------------------------------------------ estado
    @app.get("/sistemas", response_class=HTMLResponse)
    def sis_home(request: Request, user: Employee = Depends(systems), db: Session = Depends(get_db)):
        from presente.audit import verify_chain
        from presente.maintenance import schema_status

        settings = get_settings()
        url = make_url(settings.database_url)
        checks: list[tuple[bool | None, str, str]] = []
        try:
            current, head, _ = schema_status(settings.database_url)
            checks.append((current == head, "Esquema de base de datos",
                           f"versión {current}" + ("" if current == head else f" (pendiente {head}: "
                                                  "ejecuta 'presente migrar')")))
        except Exception as exc:  # noqa: BLE001
            checks.append((False, "Esquema de base de datos", str(exc)[:200]))
        ok, bad = verify_chain(db)
        checks.append((ok, "Bitácora de auditoría", "íntegra" if ok else f"alterada en el registro {bad}"))
        items = backup.list_backups(settings) if backup.is_supported(settings) else []
        if backup.is_supported(settings):
            try:
                major = backup.server_major(settings)
                tool = backup.find_tool(settings, "pg_dump", major)
                checks.append((True, "Herramientas de respaldo", f"PostgreSQL {major}: {tool}"))
            except Exception as exc:  # noqa: BLE001 (se muestra para revisión)
                checks.append((False, "Herramientas de respaldo", str(exc)[:200]))
            last = items[0] if items else None
            checks.append((bool(last), "Último respaldo",
                           f"{last.name} ({last.size / 1_048_576:.1f} MB)" if last else "ninguno"))
        else:
            checks.append((None, "Respaldos", "La base no es PostgreSQL: respalda con las "
                           "herramientas de tu motor."))
        no_pw = db.scalar(select(func.count(Employee.id)).where(
            Employee.active.is_(True), Employee.password_hash.is_(None))) or 0
        return render(request, "sis_inicio.html", user=user, checks=checks, version=__version__,
                      db_label=url.render_as_string(hide_password=True),
                      backup_dir=backup.backup_dir(settings),
                      free_gb=backup.disk_free(settings) / 1_073_741_824,
                      auto=settings.backup_auto and backup.is_supported(settings),
                      hour=settings.backup_hour, n_backups=len(items), no_pw=no_pw,
                      msg=request.query_params.get("msg"))

    # ------------------------------------------------------------------ respaldos
    @app.get("/sistemas/respaldos", response_class=HTMLResponse)
    def sis_backups(request: Request, user: Employee = Depends(systems)):
        settings = get_settings()
        supported = backup.is_supported(settings)
        return render(request, "sis_respaldos.html", user=user, supported=supported,
                      items=backup.list_backups(settings) if supported else [],
                      log=backup.read_log(settings, 30), backup_dir=backup.backup_dir(settings),
                      msg=request.query_params.get("msg"))

    @app.post("/sistemas/respaldos")
    def sis_backup_create(request: Request, token: str = Form(...), motivo: str = Form("manual"),
                          user: Employee = Depends(systems)):
        check_csrf(request, token)
        try:
            b = backup.create_backup(get_settings(), motivo, user.email)
        except backup.BackupError as exc:
            return back("/sistemas/respaldos", str(exc))
        return back("/sistemas/respaldos", f"Respaldo creado: {b.name}")

    @app.post("/sistemas/respaldos/{name}/verificar")
    def sis_backup_verify(request: Request, name: str, token: str = Form(...),
                          user: Employee = Depends(systems)):
        check_csrf(request, token)
        try:
            ok, detail = backup.verify_backup(get_settings(), name)
        except backup.BackupError as exc:
            return back("/sistemas/respaldos", str(exc))
        return back("/sistemas/respaldos", f"{name}: {'Correcto' if ok else 'Atención'} — {detail}")

    @app.get("/sistemas/respaldos/{name}/descargar")
    def sis_backup_download(name: str, user: Employee = Depends(systems)):
        settings = get_settings()
        try:
            path = backup.resolve(settings, name)
        except backup.BackupError as exc:
            raise HTTPException(404, str(exc)) from None
        backup.log_event(settings, {"event": "download", "actor": user.email, "file": name})
        return FileResponse(path, media_type="application/octet-stream", filename=name)

    @app.post("/sistemas/respaldos/{name}/restaurar")
    def sis_backup_restore(request: Request, name: str, token: str = Form(...),
                           confirmacion: str = Form(""), motivo: str = Form(""),
                           user: Employee = Depends(systems), db: Session = Depends(get_db)):
        check_csrf(request, token)
        if confirmacion.strip() != "RESTAURAR":
            return back("/sistemas/respaldos", "Para restaurar escribe RESTAURAR en la confirmación.")
        actor = user.email
        db.commit()
        db.close()  # libera los bloqueos de esta misma petición antes de restaurar
        try:
            r = backup.restore_backup(get_settings(), name, actor, motivo)
        except backup.BackupError as exc:
            return back("/sistemas/respaldos", str(exc))
        request.session.clear()  # los datos de sesión pueden no existir en la base restaurada
        return RedirectResponse(
            "/login?msg=" + quote(f"Se restauró {r['restored']}. Respaldo de seguridad previo: "
                                  f"{r['safety_backup']}. Vuelve a iniciar sesión."), status_code=303)

    # ------------------------------------------------------------------ cuentas
    @app.get("/sistemas/cuentas", response_class=HTMLResponse)
    def sis_accounts(request: Request, q: str = "", rol: str = "", user: Employee = Depends(systems),
                     db: Session = Depends(get_db)):
        stmt = select(Employee).order_by(Employee.role, Employee.full_name)
        if q.strip():
            like = f"%{q.strip()}%"
            stmt = stmt.where(or_(Employee.full_name.ilike(like), Employee.code.ilike(like),
                                  Employee.email.ilike(like)))
        if rol in {r.value for r in Role}:
            stmt = stmt.where(Employee.role == Role(rol))
        return render(request, "sis_cuentas.html", user=user, rows=list(db.scalars(stmt)), q=q,
                      rol=rol, msg=request.query_params.get("msg"))

    def _target(db: Session, user: Employee, eid: int) -> Employee:
        target = db.get(Employee, eid)
        if target is None:
            raise HTTPException(404)
        if not accounts.can_manage_password(user, target):
            raise HTTPException(403, "Tu propia contraseña se cambia en 'Mi contraseña'.")
        return target

    @app.post("/sistemas/cuentas/{eid}/correo")
    def sis_change_email(request: Request, eid: int, token: str = Form(...), email: str = Form(...),
                         user: Employee = Depends(systems), db: Session = Depends(get_db)):
        check_csrf(request, token)
        target = db.get(Employee, eid)
        if target is None:
            raise HTTPException(404)
        try:
            accounts.change_system_email(db, user, target, email)
        except accounts.AccountError as exc:
            return back("/sistemas/cuentas", str(exc))
        return back("/sistemas/cuentas", f"Correo de {target.full_name} actualizado: {target.email}")

    @app.post("/sistemas/cuentas/{eid}/temporal", response_class=HTMLResponse)
    def sis_temporary(request: Request, eid: int, token: str = Form(...),
                      user: Employee = Depends(systems), db: Session = Depends(get_db)):
        check_csrf(request, token)
        target = _target(db, user, eid)
        pw = accounts.reset_with_temporary(db, user, target)
        return render(request, "sis_temporal.html", user=user, target=target, password=pw)

    @app.post("/sistemas/cuentas/{eid}/contrasena")
    def sis_set_password(request: Request, eid: int, token: str = Form(...),
                         password: str = Form(...), forzar: str = Form("0"),
                         user: Employee = Depends(systems), db: Session = Depends(get_db)):
        check_csrf(request, token)
        target = _target(db, user, eid)
        try:
            accounts.admin_set_password(db, user, target, password, force_change=forzar == "1")
        except accounts.AccountError as exc:
            return back("/sistemas/cuentas", str(exc))
        return back("/sistemas/cuentas", f"Contraseña actualizada para {target.full_name}")
