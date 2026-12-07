"""Portal de Recursos Humanos (/rh). Solo cuentas con rol admin.

- /rh                      tablero: pendientes de firma, solicitudes, personas sin jefe
- /rh/empleados            alta, edición, baja, contraseña, ausencia y jornada con vigencia
- /rh/empleados/importar   carga masiva desde Excel o CSV (revisar y confirmar)
- /rh/jornadas             alta, edición (si no está en uso) y duplicado de jornadas
- /rh/reportes/extra       horas extra por persona y periodo (pantalla o CSV)
- /rh/kardex               kardex de asistencia por persona (pantalla imprimible o CSV)
- /rh/firmas               firmas pendientes de personas y jefes; generar resúmenes
"""

from __future__ import annotations

import secrets
import tempfile
import time as _time
from datetime import date, datetime, time, timedelta
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from presente.models import SYSTEM_ROLES, Employee, PeriodType, Role, WorkSchedule
from presente.services import hr, hr_import
from presente.services.authority import SYSTEM_CODES, orphans
from presente.services.timesheet import fortnight_bounds


def _parse_date(value: str | None, default: date) -> date:
    try:
        return date.fromisoformat(value) if value else default
    except ValueError:
        return default


def _parse_time(value: str) -> time | None:
    value = (value or "").strip()
    return time.fromisoformat(value) if value else None


IMPORT_DIR = Path(tempfile.gettempdir()) / "presente_importaciones"
IMPORT_TTL_S = 6 * 3600


def _import_store(content: bytes, filename: str) -> str:
    """Guarda el archivo subido mientras se revisa; se borra al confirmar o a las 6 h."""
    IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    now = _time.time()
    for old in IMPORT_DIR.glob("*"):
        if now - old.stat().st_mtime > IMPORT_TTL_S:
            old.unlink(missing_ok=True)
    ext = ".xlsx" if filename.lower().endswith(".xlsx") else ".csv"
    token = secrets.token_urlsafe(16)
    (IMPORT_DIR / f"{token}{ext}").write_bytes(content)
    return token + ext


def _import_load(stored: str) -> bytes | None:
    p = IMPORT_DIR / stored
    if "/" in stored or "\\" in stored or not p.is_file():
        return None
    return p.read_bytes()


def _csv(content: bytes, filename: str) -> Response:
    return Response(content, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def register_rh_routes(app: FastAPI, *, get_db, current_user, render, check_csrf, tz) -> None:

    def admin(user: Employee = Depends(current_user)) -> Employee:
        if user.role != Role.ADMIN:
            raise HTTPException(status_code=403, detail="Solo Recursos Humanos")
        return user

    def back(url: str, msg: str) -> RedirectResponse:
        sep = "&" if "?" in url else "?"
        return RedirectResponse(f"{url}{sep}msg={quote(msg)}", status_code=303)

    def today() -> date:
        return datetime.now(tz).date()

    def supervisors(db: Session) -> list[Employee]:
        return list(db.scalars(select(Employee).where(
            Employee.role == Role.SUPERVISOR, Employee.active.is_(True)).order_by(Employee.full_name)))

    def schedules(db: Session) -> list[WorkSchedule]:
        return list(db.scalars(select(WorkSchedule).order_by(WorkSchedule.name)))

    # ------------------------------------------------------------------ tablero
    @app.get("/rh", response_class=HTMLResponse)
    def rh_home(request: Request, user: Employee = Depends(admin), db: Session = Depends(get_db)):
        pend = hr.pending_signatures(db, today())
        return render(request, "rh_inicio.html", user=user,
                      active=db.query(Employee).filter(Employee.active.is_(True),
                                                       Employee.role.not_in(SYSTEM_ROLES)).count(),
                      sin_jefe=[e for e in orphans(db, today()) if e.code not in SYSTEM_CODES],
                      pend_emp=sum(1 for p in pend if p.waiting_for == "employee"),
                      pend_jefe=sum(1 for p in pend if p.waiting_for == "employer"),
                      disputas=sum(1 for p in pend if p.waiting_for == "disputed"),
                      solicitudes=hr.pending_requests(db), msg=request.query_params.get("msg"))

    # ------------------------------------------------------------------ empleados
    @app.get("/rh/empleados", response_class=HTMLResponse)
    def rh_employees(request: Request, q: str = "", bajas: int = 0,
                     user: Employee = Depends(admin), db: Session = Depends(get_db)):
        stmt = select(Employee).order_by(Employee.full_name)
        if not bajas:
            stmt = stmt.where(Employee.active.is_(True))
        if q.strip():
            like = f"%{q.strip()}%"
            stmt = stmt.where(or_(Employee.full_name.ilike(like), Employee.code.ilike(like),
                                  Employee.email.ilike(like)))
        emps = list(db.scalars(stmt))
        d = today()
        rows = [(e, hr.schedule_on(db, e, d), hr.next_schedule(db, e, d)) for e in emps]
        return render(request, "rh_empleados.html", user=user, rows=rows, q=q, bajas=bajas,
                      today_=d, msg=request.query_params.get("msg"))

    @app.get("/rh/empleados/importar", response_class=HTMLResponse)
    def rh_import_form(request: Request, user: Employee = Depends(admin)):
        return render(request, "rh_importar.html", user=user, analysis=None,
                      msg=request.query_params.get("msg"))

    @app.get("/rh/empleados/plantilla.xlsx")
    def rh_import_template(user: Employee = Depends(admin), db: Session = Depends(get_db)):
        return Response(hr_import.template_xlsx(db),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="plantilla_empleados.xlsx"'})

    @app.post("/rh/empleados/importar", response_class=HTMLResponse)
    async def rh_import_preview(request: Request, token: str = Form(...),
                                archivo: UploadFile = File(...), user: Employee = Depends(admin),
                                db: Session = Depends(get_db)):
        check_csrf(request, token)
        content = await archivo.read(hr_import.MAX_BYTES + 1)
        analysis = hr_import.analyze(db, archivo.filename or "", content, today())
        stored = None
        if analysis.ok:
            stored = _import_store(content, archivo.filename or "")
            request.session["import_file"] = stored
            request.session["import_name"] = archivo.filename or ""
        return render(request, "rh_importar.html", user=user, analysis=analysis,
                      filename=archivo.filename, stored=stored, msg=None)

    @app.post("/rh/empleados/importar/confirmar")
    def rh_import_apply(request: Request, token: str = Form(...), archivo: str = Form(...),
                        user: Employee = Depends(admin), db: Session = Depends(get_db)):
        check_csrf(request, token)
        if archivo != request.session.get("import_file"):
            return back("/rh/empleados/importar", "La revisión expiró; sube el archivo de nuevo.")
        content = _import_load(archivo)
        if content is None:
            return back("/rh/empleados/importar", "La revisión expiró; sube el archivo de nuevo.")
        name = request.session.get("import_name", archivo)
        analysis = hr_import.analyze(db, name, content, today())  # por si algo cambió
        if not analysis.ok:
            return back("/rh/empleados/importar", "Los datos cambiaron desde la revisión: sube el "
                        "archivo de nuevo para revisarlo.")
        try:
            r = hr_import.apply(db, analysis, user.email, today())
        except hr.HRError as exc:
            db.rollback()
            return back("/rh/empleados/importar", f"No se importó nada: {exc}")
        (IMPORT_DIR / archivo).unlink(missing_ok=True)
        request.session.pop("import_file", None)
        return back("/rh/empleados", f"Carga masiva: {r['nuevos']} altas, {r['actualizados']} "
                    f"actualizaciones, {r['sin_cambios']} sin cambios.")

    @app.get("/rh/empleados/nuevo", response_class=HTMLResponse)
    def rh_employee_new(request: Request, user: Employee = Depends(admin),
                        db: Session = Depends(get_db)):
        return render(request, "rh_empleado.html", user=user, emp=None, roles=list(Role),
                      supervisors=supervisors(db), schedules=schedules(db), history=[],
                      today=today(), msg=request.query_params.get("msg"))

    @app.post("/rh/empleados")
    def rh_employee_create(request: Request, token: str = Form(...), code: str = Form(...),
                           name: str = Form(...), email: str = Form(...), role: str = Form(...),
                           supervisor_id: str = Form(""), schedule_id: str = Form(""),
                           valid_from: str = Form(""), entra_id: str = Form(""),
                           password: str = Form(""), user: Employee = Depends(admin),
                           db: Session = Depends(get_db)):
        check_csrf(request, token)
        try:
            emp = hr.create_employee(
                db, code=code, name=name, email=email, role=Role(role),
                supervisor_id=int(supervisor_id) if supervisor_id else None,
                schedule_id=int(schedule_id) if schedule_id else None,
                valid_from=_parse_date(valid_from, today()), entra_id=entra_id,
                password=password or None, actor=user.email)
        except (hr.HRError, ValueError) as exc:
            db.rollback()
            return back("/rh/empleados/nuevo", str(exc))
        return back(f"/rh/empleados/{emp.id}", f"Alta registrada: {emp.full_name}")

    @app.get("/rh/empleados/{eid}", response_class=HTMLResponse)
    def rh_employee(request: Request, eid: int, user: Employee = Depends(admin),
                    db: Session = Depends(get_db)):
        emp = db.get(Employee, eid)
        if emp is None:
            raise HTTPException(404)
        return render(request, "rh_empleado.html", user=user, emp=emp, roles=list(Role),
                      supervisors=[s for s in supervisors(db) if s.id != emp.id],
                      schedules=schedules(db), history=hr.schedule_history(db, emp.id),
                      current=hr.schedule_on(db, emp, today()), team=hr.team_size(db, emp.id),
                      signed_until=hr.last_signed_day(db, emp.id), today=today(),
                      is_hr=emp.code in SYSTEM_CODES, is_sis=emp.role == Role.SYSTEMS,
                      msg=request.query_params.get("msg"))

    @app.post("/rh/empleados/{eid}")
    def rh_employee_update(request: Request, eid: int, token: str = Form(...),
                           name: str = Form(...), email: str = Form(...), role: str = Form(...),
                           supervisor_id: str = Form(""), entra_id: str = Form(""),
                           user: Employee = Depends(admin), db: Session = Depends(get_db)):
        check_csrf(request, token)
        emp = db.get(Employee, eid)
        if emp is None:
            raise HTTPException(404)
        try:
            hr.update_employee(db, emp, name=name, email=email, role=Role(role),
                               supervisor_id=int(supervisor_id) if supervisor_id else None,
                               entra_id=entra_id, actor=user.email)
        except (hr.HRError, ValueError) as exc:
            db.rollback()
            return back(f"/rh/empleados/{eid}", str(exc))
        return back(f"/rh/empleados/{eid}", "Datos actualizados")

    @app.post("/rh/empleados/{eid}/jornada")
    def rh_employee_schedule(request: Request, eid: int, token: str = Form(...),
                             schedule_id: str = Form(""), valid_from: str = Form(...),
                             user: Employee = Depends(admin), db: Session = Depends(get_db)):
        check_csrf(request, token)
        emp = db.get(Employee, eid)
        if emp is None:
            raise HTTPException(404)
        sch = db.get(WorkSchedule, int(schedule_id)) if schedule_id else None
        try:
            hr.assign_schedule(db, emp, sch, _parse_date(valid_from, today()), user.email,
                               today=today())
        except hr.HRError as exc:
            db.rollback()
            return back(f"/rh/empleados/{eid}", str(exc))
        return back(f"/rh/empleados/{eid}", "Jornada asignada")

    @app.post("/rh/empleados/{eid}/contrasena")
    def rh_employee_password(request: Request, eid: int, token: str = Form(...),
                             password: str = Form(...), user: Employee = Depends(admin),
                             db: Session = Depends(get_db)):
        check_csrf(request, token)
        emp = db.get(Employee, eid)
        if emp is None:
            raise HTTPException(404)
        try:
            hr.set_password(db, emp, password, user.email)
        except hr.HRError as exc:
            return back(f"/rh/empleados/{eid}", str(exc))
        return back(f"/rh/empleados/{eid}", "Contraseña actualizada")

    @app.post("/rh/empleados/{eid}/estado")
    def rh_employee_active(request: Request, eid: int, token: str = Form(...),
                           active: str = Form(...), user: Employee = Depends(admin),
                           db: Session = Depends(get_db)):
        check_csrf(request, token)
        emp = db.get(Employee, eid)
        if emp is None:
            raise HTTPException(404)
        if emp.id == user.id:
            return back(f"/rh/empleados/{eid}", "No puedes darte de baja a ti mismo")
        try:
            hr.set_active(db, emp, active == "1", user.email)
        except hr.HRError as exc:
            return back(f"/rh/empleados/{eid}", str(exc))
        return back(f"/rh/empleados/{eid}", "Alta reactivada" if active == "1" else "Baja registrada")

    @app.post("/rh/empleados/{eid}/ausencia")
    def rh_employee_away(request: Request, eid: int, token: str = Form(...),
                         until: str = Form(""), user: Employee = Depends(admin),
                         db: Session = Depends(get_db)):
        check_csrf(request, token)
        emp = db.get(Employee, eid)
        if emp is None:
            raise HTTPException(404)
        value = _parse_date(until, today()) if until else None
        hr.set_away(db, emp, value, user.email)
        return back(f"/rh/empleados/{eid}",
                    f"Ausente hasta {value:%d/%m/%Y}: RH aprueba por esta persona" if value
                    else "Ausencia terminada")

    # ------------------------------------------------------------------ jornadas
    @app.get("/rh/jornadas", response_class=HTMLResponse)
    def rh_schedules(request: Request, user: Employee = Depends(admin),
                     db: Session = Depends(get_db)):
        rows = [(s, hr.schedule_in_use(db, s.id), hr.weekly_minutes(s), hr.schedule_warnings(s))
                for s in schedules(db)]
        return render(request, "rh_jornadas.html", user=user, rows=rows, edit=None,
                      dias=hr.DIAS, msg=request.query_params.get("msg"))

    @app.get("/rh/jornadas/{sid}", response_class=HTMLResponse)
    def rh_schedule(request: Request, sid: int, user: Employee = Depends(admin),
                    db: Session = Depends(get_db)):
        s = db.get(WorkSchedule, sid)
        if s is None:
            raise HTTPException(404)
        rows = [(x, hr.schedule_in_use(db, x.id), hr.weekly_minutes(x), hr.schedule_warnings(x))
                for x in schedules(db)]
        return render(request, "rh_jornadas.html", user=user, rows=rows, edit=s,
                      in_use=hr.schedule_in_use(db, s.id), dias=hr.DIAS,
                      msg=request.query_params.get("msg"))

    def _schedule_form(dias: list[int], start: str, end: str, meal_start: str, meal_minutes: int,
                       meal_paid: str) -> dict:
        try:
            return {"weekdays": set(dias), "start": time.fromisoformat(start),
                    "end": time.fromisoformat(end), "meal_start": _parse_time(meal_start),
                    "meal_minutes": meal_minutes, "meal_counts_as_work": meal_paid == "1"}
        except ValueError as exc:
            raise hr.HRError("Revisa las horas (formato HH:MM).") from exc

    @app.post("/rh/jornadas")
    def rh_schedule_create(request: Request, token: str = Form(...), name: str = Form(...),
                           dias: list[int] = Form([]), start: str = Form(...), end: str = Form(...),
                           meal_start: str = Form(""), meal_minutes: int = Form(60),
                           meal_paid: str = Form("0"), user: Employee = Depends(admin),
                           db: Session = Depends(get_db)):
        check_csrf(request, token)
        try:
            s = hr.create_schedule(db, name=name, actor=user.email,
                                   **_schedule_form(dias, start, end, meal_start, meal_minutes,
                                                    meal_paid))
            warn = " ".join(hr.schedule_warnings(s))
        except hr.HRError as exc:
            db.rollback()
            return back("/rh/jornadas", str(exc))
        return back("/rh/jornadas", f"Jornada '{s.name}' creada. {warn}".strip())

    @app.post("/rh/jornadas/{sid}")
    def rh_schedule_update(request: Request, sid: int, token: str = Form(...),
                           name: str = Form(...), dias: list[int] = Form([]),
                           start: str = Form(...), end: str = Form(...),
                           meal_start: str = Form(""), meal_minutes: int = Form(60),
                           meal_paid: str = Form("0"), user: Employee = Depends(admin),
                           db: Session = Depends(get_db)):
        check_csrf(request, token)
        s = db.get(WorkSchedule, sid)
        if s is None:
            raise HTTPException(404)
        try:
            hr.update_schedule(db, s, name=name, actor=user.email,
                               **_schedule_form(dias, start, end, meal_start, meal_minutes,
                                                meal_paid))
        except hr.HRError as exc:
            db.rollback()
            return back(f"/rh/jornadas/{sid}", str(exc))
        return back("/rh/jornadas", f"Jornada '{s.name}' actualizada")

    @app.post("/rh/jornadas/{sid}/duplicar")
    def rh_schedule_duplicate(request: Request, sid: int, token: str = Form(...),
                              name: str = Form(...), user: Employee = Depends(admin),
                              db: Session = Depends(get_db)):
        check_csrf(request, token)
        s = db.get(WorkSchedule, sid)
        if s is None:
            raise HTTPException(404)
        try:
            new = hr.duplicate_schedule(db, s, name, user.email)
        except hr.HRError as exc:
            db.rollback()
            return back(f"/rh/jornadas/{sid}", str(exc))
        return back(f"/rh/jornadas/{new.id}", "Copia creada: ajústala y asígnala con fecha de vigencia")

    # ------------------------------------------------------------------ reportes
    @app.get("/rh/reportes/extra")
    def rh_overtime(request: Request, desde: str = "", hasta: str = "", supervisor: str = "",
                    formato: str = "", user: Employee = Depends(admin),
                    db: Session = Depends(get_db)):
        a0, b0 = fortnight_bounds(today())
        a, b = _parse_date(desde, a0), _parse_date(hasta, b0)
        error, rows = None, []
        try:
            rows = hr.overtime_report(db, a, b, tz, int(supervisor) if supervisor else None)
        except hr.HRError as exc:
            error = str(exc)
        if formato == "csv" and not error:
            return _csv(hr.overtime_csv(rows, a, b), f"horas_extra_{a}_{b}.csv")
        totals = {k: sum(getattr(r, k) for r in rows) for k in (
            "worked_min", "ordinary_min", "ot_double_min", "ot_triple_min",
            "ot_over_limit_min", "ot_unauthorized_min")}
        return render(request, "rh_extra.html", user=user, rows=rows, totals=totals, desde=a,
                      hasta=b, supervisor=supervisor, supervisors=supervisors(db),
                      msg=error or request.query_params.get("msg"))

    @app.get("/rh/kardex")
    def rh_kardex(request: Request, empleado: str = "", desde: str = "", hasta: str = "",
                  formato: str = "", user: Employee = Depends(admin),
                  db: Session = Depends(get_db)):
        t = today()
        a = _parse_date(desde, t.replace(day=1))
        b = _parse_date(hasta, t)
        emps = list(db.scalars(select(Employee).where(Employee.role.not_in(SYSTEM_ROLES)).order_by(
            Employee.full_name)))
        k, error = None, None
        if empleado:
            emp = db.get(Employee, int(empleado))
            if emp is None:
                raise HTTPException(404)
            try:
                k = hr.kardex(db, emp, a, b, tz)
            except hr.HRError as exc:
                error = str(exc)
            if k and formato == "csv":
                return _csv(hr.kardex_csv(k), f"kardex_{emp.code}_{a}_{b}.csv")
        return render(request, "rh_kardex.html", user=user, k=k, emps=emps, empleado=empleado,
                      desde=a, hasta=b, generated=datetime.now(tz),
                      msg=error or request.query_params.get("msg"))

    # ------------------------------------------------------------------ firmas
    @app.get("/rh/firmas")
    def rh_signatures(request: Request, filtro: str = "", formato: str = "",
                      user: Employee = Depends(admin), db: Session = Depends(get_db)):
        items = hr.pending_signatures(db, today())
        if filtro in ("employee", "employer", "disputed"):
            items = [p for p in items if p.waiting_for == filtro]
        if formato == "csv":
            return _csv(hr.pending_csv(items), f"firmas_pendientes_{today()}.csv")
        return render(request, "rh_firmas.html", user=user, items=items, filtro=filtro,
                      ref_week=today() - timedelta(days=7), msg=request.query_params.get("msg"))

    @app.post("/rh/firmas/generar")
    def rh_generate(request: Request, token: str = Form(...), periodo: str = Form(...),
                    fecha: str = Form(...), user: Employee = Depends(admin),
                    db: Session = Depends(get_db)):
        check_csrf(request, token)
        ptype = PeriodType(periodo)
        n = hr.generate_statements(db, ptype, _parse_date(fecha, today()), tz, actor=user.email)
        return back("/rh/firmas", f"Resúmenes generados o verificados: {n}")
