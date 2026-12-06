from datetime import date, datetime, time

import pytest

from presente.models import PunchKind as K
from presente.rules.engine import (
    PunchData,
    ScheduleSpec,
    build_days,
    max_authorizable_minutes,
    summarize_period,
)
from presente.rules.policy import policy_for_year
from tests.conftest import TZ

SPEC = ScheduleSpec(weekdays=frozenset({0, 1, 2, 3, 4}), start=time(9), end=time(18),
                    meal_start=time(14), meal_minutes=60)
P27 = policy_for_year(2027)
MON = date(2027, 1, 4)  # lunes


def p(d: date, hh: int, mm: int, kind: K) -> PunchData:
    return PunchData(datetime.combine(d, time(hh, mm), tzinfo=TZ), kind)


def day(d: date, out_h: int = 18, out_m: int = 0) -> list[PunchData]:
    return [p(d, 9, 0, K.IN), p(d, 14, 0, K.BREAK_START), p(d, 15, 0, K.BREAK_END),
            p(d, out_h, out_m, K.OUT)]


def test_politica_2027():
    assert (P27.weekly_ordinary_max_h, P27.ot_double_week_h, P27.ot_triple_week_h) == (46, 9, 4)
    assert (P27.ot_daily_max_h, P27.ot_days_week_max, P27.total_daily_max_h) == (4, 4, 12)
    assert policy_for_year(2035).weekly_ordinary_max_h == 40


def test_dia_normal_sin_excedente():
    days = build_days(day(MON), SPEC, TZ, MON, MON)
    r = days[MON]
    assert (r.scheduled_min, r.worked_min, r.break_min, r.excess_min) == (480, 480, 60, 0)
    assert r.anomalies == []


def test_olvido_salida_genera_observacion():
    punches = [p(MON, 9, 0, K.IN)]
    r = build_days(punches, SPEC, TZ, MON, MON)[MON]
    assert r.worked_min == 0
    assert any("Entrada sin salida" in a for a in r.anomalies)


def test_comida_cuenta_como_trabajo_si_no_puede_salir():
    spec = ScheduleSpec(SPEC.weekdays, SPEC.start, SPEC.end, time(14), 60,
                        meal_counts_as_work=True)
    r = build_days(day(MON), spec, TZ, MON, MON)[MON]
    assert (r.scheduled_min, r.worked_min) == (540, 540)


def test_excedente_no_autorizado_no_es_tiempo_extra():
    days = build_days(day(MON, 20, 0), SPEC, TZ, MON, MON)
    s = summarize_period(days, {}, P27)
    assert s.ot_double_min == 0 and s.ot_unauthorized_min == 120


def test_clasificacion_dobles_y_triples_2027():
    dates = [date(2027, 1, 4 + i) for i in range(4)]  # lunes a jueves, 3 h extra c/u
    punches = [x for d in dates for x in day(d, 21, 0)]
    days = build_days(punches, SPEC, TZ, dates[0], dates[-1])
    s = summarize_period(days, {d: 180 for d in dates}, P27)
    assert s.ot_double_min == 9 * 60
    assert s.ot_triple_min == 3 * 60
    assert s.ot_over_limit_min == 0
    assert s.violations == []


def test_detecta_incumplimientos():
    dates = [date(2027, 1, 4 + i) for i in range(5)]  # 5 días con extra
    punches = [x for d in dates for x in day(d, 22, 30)]  # 4.5 h extra diarias
    days = build_days(punches, SPEC, TZ, dates[0], dates[-1])
    s = summarize_period(days, {d: 270 for d in dates}, P27)
    texto = " | ".join(s.violations)
    assert "mayor a 4 h" in texto
    assert "más de 4 días" in texto
    assert "rebasan el tope legal" in texto
    assert s.ot_double_min + s.ot_triple_min == 13 * 60


@pytest.mark.parametrize("allow_triple,expected", [(False, 9 * 60), (True, 13 * 60)])
def test_capacidad_semanal(allow_triple, expected):
    total = sum(
        max_authorizable_minutes(P27, day=date(2027, 1, 4 + i), ordinary_min_today=480,
                                 already_authorized={}, allow_triple=allow_triple)
        for i in range(1))
    assert total == 240  # máximo 4 h en un día
    used = {date(2027, 1, 4): 240, date(2027, 1, 5): 240}
    left = max_authorizable_minutes(P27, day=date(2027, 1, 6), ordinary_min_today=480,
                                    already_authorized=used, allow_triple=allow_triple)
    assert left == min(240, expected - 480)


def test_capacidad_respeta_tope_de_dias():
    used = {date(2027, 1, 4 + i): 60 for i in range(4)}
    assert max_authorizable_minutes(P27, day=date(2027, 1, 8), ordinary_min_today=480,
                                    already_authorized=used, allow_triple=True) == 0
