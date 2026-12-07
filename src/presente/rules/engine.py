"""Motor de cálculo de jornada (funciones puras, sin base de datos).

Conceptos:
- Sesión de trabajo: de una checada IN a la siguiente OUT. Se asigna al día local del IN
  (un turno que cruza la medianoche cuenta para el día en que inició).
- Descansos: BREAK_START/BREAK_END dentro de la sesión se restan, salvo que la jornada
  indique que la comida cuenta como tiempo trabajado (art. 64 LFT).
- Excedente: minutos trabajados por encima de la jornada pactada del día (en un día no
  laborable, todo lo trabajado es excedente).
- Tiempo extra reconocido: solo el excedente cubierto por una autorización aprobada.
  El excedente no autorizado NO se borra: se marca como "pendiente de aclarar" para que
  se resuelva con una autorización posterior o con una enmienda (p. ej. olvidó checar salida).
- Clasificación semanal: primeras N horas extra dobles, siguientes M triples (según año);
  lo que rebase el tope legal se reporta como incumplimiento.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from presente.models import PunchKind
from presente.rules.policy import LegalPolicy


@dataclass(frozen=True)
class PunchData:
    ts: datetime  # con zona horaria
    kind: PunchKind


@dataclass(frozen=True)
class ScheduleSpec:
    weekdays: frozenset[int]
    start: time
    end: time
    meal_start: time | None = None
    meal_minutes: int = 60
    meal_counts_as_work: bool = False

    def scheduled_minutes(self, d: date) -> int:
        if d.weekday() not in self.weekdays:
            return 0
        start = datetime.combine(d, self.start)
        end = datetime.combine(d, self.end)
        if end <= start:
            end += timedelta(days=1)
        total = int((end - start).total_seconds() // 60)
        if self.meal_start is not None and not self.meal_counts_as_work:
            total -= self.meal_minutes
        return max(total, 0)


@dataclass
class DayResult:
    day: date
    scheduled_min: int = 0
    worked_min: int = 0
    break_min: int = 0
    first_in: datetime | None = None
    last_out: datetime | None = None
    anomalies: list[str] = field(default_factory=list)

    @property
    def excess_min(self) -> int:
        return max(self.worked_min - self.scheduled_min, 0)

    @property
    def ordinary_min(self) -> int:
        return min(self.worked_min, self.scheduled_min)


@dataclass
class DaySummary:
    day: date
    scheduled_min: int
    worked_min: int
    ordinary_min: int
    excess_min: int
    ot_authorized_min: int
    ot_unauthorized_min: int
    ot_double_min: int = 0
    ot_triple_min: int = 0
    ot_over_limit_min: int = 0
    anomalies: list[str] = field(default_factory=list)


@dataclass
class PeriodSummary:
    days: list[DaySummary]
    ordinary_min: int
    worked_min: int
    ot_double_min: int
    ot_triple_min: int
    ot_over_limit_min: int
    ot_unauthorized_min: int
    violations: list[str]
    policy_year: int

    def as_dict(self) -> dict:
        return {
            "policy_year": self.policy_year,
            "totals": {
                "worked_min": self.worked_min,
                "ordinary_min": self.ordinary_min,
                "ot_double_min": self.ot_double_min,
                "ot_triple_min": self.ot_triple_min,
                "ot_over_limit_min": self.ot_over_limit_min,
                "ot_unauthorized_min": self.ot_unauthorized_min,
            },
            "violations": self.violations,
            "days": [
                {
                    "date": d.day.isoformat(),
                    "scheduled_min": d.scheduled_min,
                    "worked_min": d.worked_min,
                    "ordinary_min": d.ordinary_min,
                    "ot_authorized_min": d.ot_authorized_min,
                    "ot_unauthorized_min": d.ot_unauthorized_min,
                    "ot_double_min": d.ot_double_min,
                    "ot_triple_min": d.ot_triple_min,
                    "ot_over_limit_min": d.ot_over_limit_min,
                    "anomalies": d.anomalies,
                }
                for d in self.days
            ],
        }


def _minutes(a: datetime, b: datetime) -> int:
    return max(int((b - a).total_seconds() // 60), 0)


def build_days(punches: list[PunchData], schedule: ScheduleSpec | Callable[[date], ScheduleSpec],
               tz: ZoneInfo, start: date, end: date) -> dict[date, DayResult]:
    """Arma el resultado por día (inclusive start..end) a partir de checadas crudas.

    `schedule` puede ser una jornada fija o una función día -> jornada vigente ese día (historial).
    """
    spec_for: Callable[[date], ScheduleSpec] = schedule if callable(schedule) else (lambda _d: schedule)
    days: dict[date, DayResult] = {}
    d = start
    while d <= end:
        days[d] = DayResult(day=d, scheduled_min=spec_for(d).scheduled_minutes(d))
        d += timedelta(days=1)

    ordered = sorted(punches, key=lambda p: p.ts)
    session_in: datetime | None = None
    break_start: datetime | None = None
    session_breaks = 0

    def day_of(ts: datetime) -> DayResult | None:
        return days.get(ts.astimezone(tz).date())

    for p in ordered:
        local = p.ts.astimezone(tz)
        if p.kind == PunchKind.IN:
            if session_in is not None:
                r = day_of(session_in)
                if r:
                    r.anomalies.append(f"Entrada sin salida ({session_in.astimezone(tz):%H:%M})")
            session_in, break_start, session_breaks = p.ts, None, 0
            r = day_of(p.ts)
            if r and (r.first_in is None or local < r.first_in):
                r.first_in = local
        elif p.kind == PunchKind.OUT:
            if session_in is None:
                r = day_of(p.ts)
                if r:
                    r.anomalies.append(f"Salida sin entrada ({local:%H:%M})")
                continue
            if break_start is not None:
                session_breaks += _minutes(break_start, p.ts)
                r0 = day_of(session_in)
                if r0:
                    r0.anomalies.append("Inicio de comida sin regreso")
                break_start = None
            r = day_of(session_in)
            if r:
                breaks = 0 if spec_for(r.day).meal_counts_as_work else session_breaks
                r.worked_min += _minutes(session_in, p.ts) - breaks
                r.break_min += session_breaks
                r.last_out = local
            session_in = None
        elif p.kind == PunchKind.BREAK_START:
            if session_in is None or break_start is not None:
                r = day_of(p.ts)
                if r:
                    r.anomalies.append(f"Inicio de comida fuera de jornada ({local:%H:%M})")
                continue
            break_start = p.ts
        elif p.kind == PunchKind.BREAK_END:
            if break_start is None:
                r = day_of(p.ts)
                if r:
                    r.anomalies.append(f"Regreso de comida sin inicio ({local:%H:%M})")
                continue
            session_breaks += _minutes(break_start, p.ts)
            break_start = None

    if session_in is not None:
        r = day_of(session_in)
        if r:
            r.anomalies.append(f"Entrada sin salida ({session_in.astimezone(tz):%H:%M})")

    for r in days.values():
        if r.scheduled_min and r.first_in is None and not r.anomalies:
            r.anomalies.append("Sin registros en día laborable")
    return days


def summarize_period(days: dict[date, DayResult], authorized_min: dict[date, int],
                     policy: LegalPolicy) -> PeriodSummary:
    """Clasifica el tiempo extra autorizado y detecta incumplimientos.

    Los topes semanales se aplican por semana ISO (lunes a domingo). Un periodo quincenal
    se compone de las semanas que lo cruzan.
    """
    out: list[DaySummary] = []
    violations: list[str] = []
    week_used: dict[tuple[int, int], int] = defaultdict(int)
    week_ot_days: dict[tuple[int, int], int] = defaultdict(int)
    week_ordinary: dict[tuple[int, int], int] = defaultdict(int)
    double_cap = policy.ot_double_week_h * 60
    triple_cap = None if policy.ot_triple_week_h is None else policy.ot_triple_week_h * 60

    for d in sorted(days):
        r = days[d]
        wk = tuple(d.isocalendar())[:2]
        auth = min(r.excess_min, authorized_min.get(d, 0))
        ds = DaySummary(
            day=d, scheduled_min=r.scheduled_min, worked_min=r.worked_min,
            ordinary_min=r.ordinary_min, excess_min=r.excess_min,
            ot_authorized_min=auth, ot_unauthorized_min=r.excess_min - auth,
            anomalies=list(r.anomalies),
        )
        week_ordinary[wk] += r.ordinary_min
        if auth:
            week_ot_days[wk] += 1
            if auth > policy.ot_daily_max_h * 60:
                violations.append(f"{d}: tiempo extra diario mayor a {policy.ot_daily_max_h} h")
            if (policy.total_daily_max_h is not None
                    and r.ordinary_min + auth > policy.total_daily_max_h * 60):
                violations.append(
                    f"{d}: jornada total mayor a {policy.total_daily_max_h} h diarias")
            if week_ot_days[wk] == policy.ot_days_week_max + 1:
                violations.append(
                    f"Semana {wk[1]}: tiempo extra en más de {policy.ot_days_week_max} días")
        remaining = auth
        used = week_used[wk]
        dbl = max(min(remaining, double_cap - used), 0)
        remaining -= dbl
        used += dbl
        tpl = remaining if triple_cap is None else max(min(remaining, double_cap + triple_cap - used), 0)
        remaining -= tpl
        used += tpl
        week_used[wk] = used
        ds.ot_double_min, ds.ot_triple_min, ds.ot_over_limit_min = dbl, tpl, remaining
        if remaining:
            violations.append(f"{d}: {remaining} min rebasan el tope legal semanal de tiempo extra")
        out.append(ds)

    for wk, mins in week_ordinary.items():
        if mins > policy.weekly_ordinary_max_h * 60:
            violations.append(
                f"Semana {wk[1]}: jornada ordinaria mayor a {policy.weekly_ordinary_max_h} h "
                "(revisar la jornada pactada)")

    return PeriodSummary(
        days=out,
        ordinary_min=sum(x.ordinary_min for x in out),
        worked_min=sum(x.worked_min for x in out),
        ot_double_min=sum(x.ot_double_min for x in out),
        ot_triple_min=sum(x.ot_triple_min for x in out),
        ot_over_limit_min=sum(x.ot_over_limit_min for x in out),
        ot_unauthorized_min=sum(x.ot_unauthorized_min for x in out),
        violations=violations,
        policy_year=policy.year,
    )


def max_authorizable_minutes(policy: LegalPolicy, *, day: date, ordinary_min_today: int,
                             already_authorized: dict[date, int], allow_triple: bool) -> int:
    """Minutos extra que todavía se pueden autorizar ese día sin rebasar la ley.

    `already_authorized` contiene lo ya aprobado en la semana ISO (incluye `day` si aplica).
    Con allow_triple=False solo se permite llegar al tope de horas dobles (evita pago excesivo).
    """
    wk = day.isocalendar()[:2]
    week = {d: m for d, m in already_authorized.items() if d.isocalendar()[:2] == wk and m > 0}
    today = week.get(day, 0)
    used_week = sum(week.values())
    if day not in week and len(week) >= policy.ot_days_week_max:
        return 0
    week_cap = policy.ot_double_week_h * 60
    if allow_triple:
        week_cap = (policy.ot_week_max_h * 60) if policy.ot_week_max_h is not None else 10**6
    limits = [policy.ot_daily_max_h * 60 - today, week_cap - used_week]
    if policy.total_daily_max_h is not None:
        limits.append(policy.total_daily_max_h * 60 - ordinary_min_today - today)
    return max(min(limits), 0)
