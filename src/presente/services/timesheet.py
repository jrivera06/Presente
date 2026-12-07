"""Une base de datos y motor de reglas: calcula la jornada de una persona en un periodo."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from presente.models import Employee, OvertimeAuthorization, Punch, Status, WorkSchedule
from presente.rules.engine import (
    DayResult,
    PeriodSummary,
    PunchData,
    ScheduleSpec,
    build_days,
    summarize_period,
)
from presente.rules.policy import policy_for_year


def schedule_spec(s: WorkSchedule | None) -> ScheduleSpec:
    if s is None:  # sin jornada asignada: todo lo trabajado se considera excedente
        return ScheduleSpec(weekdays=frozenset(), start=time(0), end=time(0))
    return ScheduleSpec(weekdays=frozenset(s.weekday_set), start=s.start_time, end=s.end_time,
                        meal_start=s.meal_start, meal_minutes=s.meal_minutes,
                        meal_counts_as_work=s.meal_counts_as_work)


def _utc_bounds(start: date, end: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    a = datetime.combine(start, time(0), tzinfo=tz)
    # +1 día de margen para turnos que cruzan medianoche
    b = datetime.combine(end + timedelta(days=2), time(0), tzinfo=tz)
    return a, b


def load_days(session: Session, emp: Employee, start: date, end: date,
              tz: ZoneInfo) -> dict[date, DayResult]:
    a, b = _utc_bounds(start, end, tz)
    rows = session.scalars(select(Punch).where(
        Punch.employee_id == emp.id, Punch.ts >= a, Punch.ts < b)).all()
    punches = [PunchData(ts=p.ts, kind=p.kind) for p in rows]
    from presente.services.hr import schedule_resolver

    resolve = schedule_resolver(session, emp)
    cache: dict[int | None, ScheduleSpec] = {}

    def spec_for(d: date) -> ScheduleSpec:
        s = resolve(d)
        key = s.id if s else None
        if key not in cache:
            cache[key] = schedule_spec(s)
        return cache[key]

    return build_days(punches, spec_for, tz, start, end)


def approved_overtime(session: Session, emp_id: int, start: date, end: date) -> dict[date, int]:
    rows = session.scalars(select(OvertimeAuthorization).where(
        OvertimeAuthorization.employee_id == emp_id,
        OvertimeAuthorization.status == Status.APPROVED,
        OvertimeAuthorization.work_date >= start, OvertimeAuthorization.work_date <= end)).all()
    out: dict[date, int] = {}
    for r in rows:
        out[r.work_date] = out.get(r.work_date, 0) + r.minutes
    return out


def compute(session: Session, emp: Employee, start: date, end: date,
            tz: ZoneInfo) -> PeriodSummary:
    days = load_days(session, emp, start, end, tz)
    return summarize_period(days, approved_overtime(session, emp.id, start, end),
                            policy_for_year(start.year))


def week_bounds(d: date) -> tuple[date, date]:
    monday = d - timedelta(days=d.weekday())
    return monday, monday + timedelta(days=6)


def fortnight_bounds(d: date) -> tuple[date, date]:
    if d.day <= 15:
        return d.replace(day=1), d.replace(day=15)
    nxt = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return d.replace(day=16), nxt - timedelta(days=1)
