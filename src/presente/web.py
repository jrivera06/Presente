"""Portal web (persona trabajadora y supervisor) y API mínima.

- /portal                 resúmenes por firmar, solicitar enmienda
- /portal/equipo          (supervisor) enmiendas y tiempo extra por aprobar, firmar resúmenes
- /api/health             estado
- /api/import             (admin) carga batch de archivo de reloj checador
"""

from __future__ import annotations

import secrets
from datetime import date, datetime

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from presente import __version__
from presente.config import get_settings
from presente.db import session_scope
from presente.ingest.csv_batch import CsvSource, ZktecoAttlogSource
from presente.ingest.service import import_from_source
from presente.models import (
    Amendment,
    Employee,
    OvertimeAuthorization,
    PunchKind,
    Role,
    Statement,
    StatementStatus,
    Status,
)
from presente.security import verify_password
from presente.services import statements as st_svc
from presente.services import workflow as wf
from presente.services.authority import can_approve
from presente.services.timesheet import compute, week_bounds

MAX_UPLOAD = 20 * 1024 * 1024


def get_db():
    with session_scope() as s:
        yield s


def create_app() -> FastAPI:
    settings = get_settings()
    if len(settings.secret_key) < 32:
        raise RuntimeError("Define PRESENTE_SECRET_KEY (mínimo 32 caracteres) en .env")
    app = FastAPI(title="Presente", version=__version__)
    from presente.services.backup import MAINTENANCE

    @app.middleware("http")
    async def maintenance_mode(request: Request, call_next):
        if MAINTENANCE.is_set() and request.url.path != "/api/health":
            return HTMLResponse("<h2 style='font-family:sans-serif'>Presente está en mantenimiento "
                                "(restauración de respaldo). Intenta de nuevo en unos minutos.</h2>",
                                status_code=503)
        return await call_next(request)

    app.add_middleware(SessionMiddleware, secret_key=settings.secret_key,
                       same_site="strict", https_only=settings.base_url.startswith("https"),
                       max_age=8 * 3600)
    from importlib import resources

    from fastapi.staticfiles import StaticFiles

    app.mount("/static", StaticFiles(directory=str(resources.files("presente") / "static")), name="static")
    templates = Jinja2Templates(directory=str(resources.files("presente") / "templates"))
    from presente.services.hr import hm

    templates.env.filters["hm"] = hm
    tz = settings.tz

    def current_user(request: Request, db: Session = Depends(get_db)) -> Employee:
        uid = request.session.get("uid")
        user = db.get(Employee, uid) if uid else None
        if user is None or not user.active:
            raise HTTPException(status_code=303, headers={"Location": "/login"})
        if user.must_change_password and not request.url.path.startswith("/cuenta"):
            raise HTTPException(status_code=303, headers={"Location": "/cuenta/contrasena"})
        return user

    def csrf(request: Request) -> str:
        if "csrf" not in request.session:
            request.session["csrf"] = secrets.token_urlsafe(32)
        return request.session["csrf"]

    def check_csrf(request: Request, token: str) -> None:
        if not secrets.compare_digest(token, request.session.get("csrf", "")):
            raise HTTPException(status_code=400, detail="Token CSRF inválido")

    def render(request: Request, name: str, **ctx):
        return templates.TemplateResponse(request, name, {"csrf": csrf(request), **ctx})

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": __version__}

    @app.get("/login", response_class=HTMLResponse)
    def login_form(request: Request):
        return render(request, "login.html", error=None)

    @app.post("/login")
    def login(request: Request, email: str = Form(...), password: str = Form(...),
              token: str = Form(...), db: Session = Depends(get_db)):
        check_csrf(request, token)
        user = db.scalar(select(Employee).where(Employee.email == email.strip().lower()))
        if not user or not user.active or not verify_password(password, user.password_hash):
            return render(request, "login.html", error="Correo o contraseña incorrectos")
        request.session.clear()
        request.session["uid"] = user.id
        if user.must_change_password:
            return RedirectResponse("/cuenta/contrasena", status_code=303)
        return RedirectResponse("/portal", status_code=303)

    @app.post("/logout")
    def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/portal", status_code=303)

    @app.get("/portal", response_class=HTMLResponse)
    def portal(request: Request, user: Employee = Depends(current_user),
               db: Session = Depends(get_db)):
        if user.role == Role.ADMIN and user.schedule_id is None:  # RH: no checa, solo administra
            return RedirectResponse("/rh", status_code=303)
        if user.role == Role.SYSTEMS:
            return RedirectResponse("/sistemas", status_code=303)
        a, b = week_bounds(datetime.now(tz).date())
        week = compute(db, user, a, b, tz).as_dict()
        mine = db.scalars(select(Statement).where(
            Statement.employee_id == user.id,
            Statement.status != StatementStatus.SUPERSEDED).order_by(
                Statement.period_start.desc()).limit(20)).all()
        ams = db.scalars(select(Amendment).where(Amendment.employee_id == user.id).order_by(
            Amendment.created_at.desc()).limit(10)).all()
        return render(request, "portal.html", user=user, week=week, statements=mine,
                      amendments=ams, kinds=list(PunchKind), msg=request.query_params.get("msg"))

    @app.post("/portal/firmar/{sid}")
    def sign_statement(request: Request, sid: int, token: str = Form(...),
                       accepted: str = Form(...), comment: str = Form(""),
                       user: Employee = Depends(current_user), db: Session = Depends(get_db)):
        check_csrf(request, token)
        stm = db.get(Statement, sid)
        if stm is None:
            raise HTTPException(404)
        try:
            st_svc.sign(db, statement=stm, signer=user, accepted=accepted == "si",
                        comment=comment or None,
                        ip=request.client.host if request.client else None,
                        user_agent=request.headers.get("user-agent"))
        except wf.WorkflowError as exc:
            return RedirectResponse(f"/portal?msg={exc}", status_code=303)
        back = "/portal" if stm.employee_id == user.id else "/portal/equipo"
        return RedirectResponse(f"{back}?msg=Firma registrada", status_code=303)

    @app.post("/portal/enmienda")
    def amendment(request: Request, token: str = Form(...), kind: str = Form(...),
                  when: str = Form(...), reason: str = Form(...),
                  user: Employee = Depends(current_user), db: Session = Depends(get_db)):
        check_csrf(request, token)
        try:
            ts = datetime.fromisoformat(when).replace(tzinfo=tz)
            wf.request_amendment(db, employee=user, requested_by=user, kind=PunchKind(kind),
                                 ts=ts, reason=reason)
        except (ValueError, wf.WorkflowError) as exc:
            return RedirectResponse(f"/portal?msg={exc}", status_code=303)
        return RedirectResponse("/portal?msg=Enmienda enviada a tu supervisor", status_code=303)

    @app.get("/portal/equipo", response_class=HTMLResponse)
    def team(request: Request, user: Employee = Depends(current_user),
             db: Session = Depends(get_db)):
        if user.role not in (Role.SUPERVISOR, Role.ADMIN):
            raise HTTPException(403)
        today = datetime.now(tz).date()
        # Supervisor: su equipo. RH/admin: quienes no tienen jefe disponible (sin jefe, jefe
        # inactivo o ausente). Nadie se ve a sí mismo.
        team = [e for e in db.scalars(select(Employee).where(Employee.active.is_(True)))
                if can_approve(user, e, today)]
        team_ids = [e.id for e in team]
        names = {e.id: e.full_name for e in team}
        ams = db.scalars(select(Amendment).where(Amendment.employee_id.in_(team_ids),
                                                 Amendment.status == Status.PENDING)).all()
        ots = db.scalars(select(OvertimeAuthorization).where(
            OvertimeAuthorization.employee_id.in_(team_ids),
            OvertimeAuthorization.status == Status.PENDING)).all()
        sts = db.scalars(select(Statement).where(
            Statement.employee_id.in_(team_ids),
            Statement.status == StatementStatus.PENDING_EMPLOYER)).all()
        return render(request, "equipo.html", user=user, names=names, amendments=ams,
                      overtime=ots, statements=sts, team=names,
                      msg=request.query_params.get("msg"))

    @app.post("/portal/equipo/enmienda/{aid}")
    def decide_amendment(request: Request, aid: int, token: str = Form(...),
                         approve: str = Form(...), note: str = Form(""),
                         user: Employee = Depends(current_user), db: Session = Depends(get_db)):
        check_csrf(request, token)
        am = db.get(Amendment, aid)
        if am is None:
            raise HTTPException(404)
        try:
            wf.decide_amendment(db, amendment=am, approver=user, approve=approve == "si",
                                note=note)
            emp = db.get(Employee, am.employee_id)
            if approve == "si" and emp:  # regenera el resumen de esa semana
                st_svc.generate(db, emp, st_svc.PeriodType.WEEK,
                                am.requested_ts.astimezone(tz).date(), tz, actor=user.email)
        except wf.WorkflowError as exc:
            return RedirectResponse(f"/portal/equipo?msg={exc}", status_code=303)
        return RedirectResponse("/portal/equipo?msg=Enmienda resuelta", status_code=303)

    @app.post("/portal/equipo/extra")
    def new_overtime(request: Request, token: str = Form(...), employee_id: int = Form(...),
                     day: date = Form(...), minutes: int = Form(...), reason: str = Form(""),
                     employee_accepted: str = Form("no"),
                     user: Employee = Depends(current_user), db: Session = Depends(get_db)):
        check_csrf(request, token)
        emp = db.get(Employee, employee_id)
        if emp is None:
            raise HTTPException(404)
        try:
            ot = wf.request_overtime(db, employee=emp, requested_by=user, day=day,
                                     minutes=minutes, reason=reason,
                                     employee_accepted=employee_accepted == "si")
            wf.decide_overtime(db, ot=ot, approver=user, approve=True, tz=tz)
        except wf.WorkflowError as exc:
            return RedirectResponse(f"/portal/equipo?msg={exc}", status_code=303)
        return RedirectResponse("/portal/equipo?msg=Tiempo extra autorizado", status_code=303)

    @app.post("/portal/equipo/extra/{oid}")
    def decide_overtime(request: Request, oid: int, token: str = Form(...),
                        approve: str = Form(...), user: Employee = Depends(current_user),
                        db: Session = Depends(get_db)):
        check_csrf(request, token)
        ot = db.get(OvertimeAuthorization, oid)
        if ot is None:
            raise HTTPException(404)
        try:
            wf.decide_overtime(db, ot=ot, approver=user, approve=approve == "si", tz=tz)
        except wf.WorkflowError as exc:
            return RedirectResponse(f"/portal/equipo?msg={exc}", status_code=303)
        return RedirectResponse("/portal/equipo?msg=Solicitud resuelta", status_code=303)

    @app.get("/cuenta/contrasena", response_class=HTMLResponse)
    def my_password_form(request: Request, user: Employee = Depends(current_user)):
        return render(request, "cuenta.html", user=user, msg=request.query_params.get("msg"))

    @app.post("/cuenta/contrasena")
    def my_password(request: Request, token: str = Form(...), current: str = Form(""),
                    new: str = Form(...), confirm: str = Form(...),
                    user: Employee = Depends(current_user), db: Session = Depends(get_db)):
        from presente.services.accounts import AccountError, change_own_password

        check_csrf(request, token)
        try:
            change_own_password(db, user, current, new, confirm)
        except AccountError as exc:
            return render(request, "cuenta.html", user=user, msg=str(exc))
        return RedirectResponse("/portal?msg=Contraseña actualizada", status_code=303)

    from presente.web_rh import register_rh_routes
    from presente.web_sis import register_sis_routes

    register_rh_routes(app, get_db=get_db, current_user=current_user, render=render,
                       check_csrf=check_csrf, tz=tz)
    register_sis_routes(app, get_db=get_db, current_user=current_user, render=render,
                        check_csrf=check_csrf, tz=tz)

    @app.post("/api/import")
    async def api_import(request: Request, fmt: str = Form("csv"),
                         file: UploadFile = File(...), user: Employee = Depends(current_user),
                         db: Session = Depends(get_db)):
        if user.role != Role.ADMIN:
            raise HTTPException(403)
        content = await file.read(MAX_UPLOAD + 1)
        if len(content) > MAX_UPLOAD:
            raise HTTPException(413, "Archivo demasiado grande")
        source = ZktecoAttlogSource(content, tz) if fmt == "zkteco" else CsvSource(content, tz)
        res = import_from_source(db, source, tz=tz, actor=user.email, raw=content,
                                 file_name=file.filename)
        return {"batch_id": res.batch_id, "imported": res.imported,
                "duplicates": res.duplicates, "rejected": res.rejected[:100],
                "already_imported": res.already_imported}

    return app
