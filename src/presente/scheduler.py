"""Tareas programadas dentro del mismo proceso (APScheduler).

- Cada minuto: recordatorios.
- Cada 10 minutos: sincronización con Teams Turnos (si está configurado).
- Lunes 06:00: resúmenes semanales de la semana anterior.
- Días 1 y 16 a las 06:30: resúmenes quincenales del periodo anterior.
- Diario a la hora PRESENTE_BACKUP_HOUR: respaldo automático (si PRESENTE_BACKUP_AUTO y PostgreSQL).

Ninguna tarea corre mientras el sistema está en mantenimiento (restauración en curso).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

from presente.config import Settings
from presente.db import session_scope
from presente.ingest.base import IngestError
from presente.ingest.service import import_from_source
from presente.ingest.teams_shifts import TeamsShiftsSource
from presente.models import PeriodType
from presente.notify import build_notifier
from presente.services import backup, hr
from presente.services.reminders import run_reminders

log = logging.getLogger("presente.scheduler")


def job_reminders(settings: Settings) -> None:
    if backup.MAINTENANCE.is_set():
        return
    notifier = build_notifier(settings)
    with session_scope() as s:
        n = run_reminders(s, notifier, settings)
        if n:
            log.info("Recordatorios enviados: %d", n)


def job_sync_shifts(settings: Settings) -> None:
    if backup.MAINTENANCE.is_set():
        return
    try:
        source = TeamsShiftsSource(settings)
        with session_scope() as s:
            r = import_from_source(s, source, tz=settings.tz, actor="sync:teams_shifts")
            log.info("Turnos: %d nuevas, %d duplicadas, %d rechazadas",
                     r.imported, r.duplicates, len(r.rejected))
    except IngestError as exc:
        log.warning("Sincronización con Turnos omitida: %s", exc)


def job_backup(settings: Settings) -> None:
    if backup.MAINTENANCE.is_set():
        return
    try:
        b = backup.create_backup(settings, "automatico", "sistema")
        log.info("Respaldo automático: %s", b.name)
    except backup.BackupError as exc:
        log.error("Falló el respaldo automático: %s", exc)


def job_statements(settings: Settings, ptype: PeriodType) -> None:
    if backup.MAINTENANCE.is_set():
        return
    ref = datetime.now(settings.tz).date() - timedelta(days=1)  # periodo que acaba de cerrar
    with session_scope() as s:
        n = hr.generate_statements(s, ptype, ref, settings.tz, actor="sistema")
        log.info("Resúmenes %s generados/verificados: %d", ptype, n)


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
    if settings.backup_auto and backup.is_supported(settings):
        hh, mm = (int(x) for x in settings.backup_hour.split(":"))
        sch.add_job(job_backup, "cron", hour=hh, minute=mm, args=[settings], id="backup",
                    max_instances=1, coalesce=True)
    sch.start()
    return sch
