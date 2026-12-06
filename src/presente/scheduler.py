"""Tareas programadas dentro del mismo proceso (APScheduler).

- Cada minuto: recordatorios.
- Cada 10 minutos: sincronización con Teams Turnos (si está configurado).
- Lunes 06:00: resúmenes semanales de la semana anterior.
- Días 1 y 16 a las 06:30: resúmenes quincenales del periodo anterior.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select

from presente.config import Settings
from presente.db import session_scope
from presente.ingest.base import IngestError
from presente.ingest.service import import_from_source
from presente.ingest.teams_shifts import TeamsShiftsSource
from presente.models import Employee, PeriodType
from presente.notify import build_notifier
from presente.services import statements
from presente.services.reminders import run_reminders

log = logging.getLogger("presente.scheduler")


def job_reminders(settings: Settings) -> None:
    notifier = build_notifier(settings)
    with session_scope() as s:
        n = run_reminders(s, notifier, settings)
        if n:
            log.info("Recordatorios enviados: %d", n)


def job_sync_shifts(settings: Settings) -> None:
    try:
        source = TeamsShiftsSource(settings)
        with session_scope() as s:
            r = import_from_source(s, source, tz=settings.tz, actor="sync:teams_shifts")
            log.info("Turnos: %d nuevas, %d duplicadas, %d rechazadas",
                     r.imported, r.duplicates, len(r.rejected))
    except IngestError as exc:
        log.warning("Sincronización con Turnos omitida: %s", exc)


def job_statements(settings: Settings, ptype: PeriodType) -> None:
    ref = datetime.now(settings.tz).date() - timedelta(days=1)  # periodo que acaba de cerrar
    with session_scope() as s:
        for emp in s.scalars(select(Employee).where(Employee.active.is_(True),
                                                    Employee.schedule_id.is_not(None))):
            statements.generate(s, emp, ptype, ref, settings.tz)


def start(settings: Settings) -> BackgroundScheduler:
    sch = BackgroundScheduler(timezone=settings.tz)
    sch.add_job(job_reminders, "cron", minute="*", args=[settings], id="reminders",
                max_instances=1, coalesce=True)
    if settings.team_ids:
        sch.add_job(job_sync_shifts, "interval", minutes=10, args=[settings], id="shifts",
                    max_instances=1, coalesce=True, next_run_time=datetime.now(settings.tz))
    sch.add_job(job_statements, "cron", day_of_week="mon", hour=6,
                args=[settings, PeriodType.WEEK], id="weekly")
    sch.add_job(job_statements, "cron", day="1,16", hour=6, minute=30,
                args=[settings, PeriodType.FORTNIGHT], id="fortnight")
    sch.start()
    return sch
