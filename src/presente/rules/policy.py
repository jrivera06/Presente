"""Carga de la política legal por año (archivo YAML, no código)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

import yaml


@dataclass(frozen=True)
class LegalPolicy:
    year: int
    weekly_ordinary_max_h: int
    ot_double_week_h: int
    ot_triple_week_h: int | None
    ot_daily_max_h: int
    ot_days_week_max: int
    total_daily_max_h: int | None

    @property
    def ot_week_max_h(self) -> int | None:
        if self.ot_triple_week_h is None:
            return None
        return self.ot_double_week_h + self.ot_triple_week_h


@lru_cache
def _load(path: str | None = None) -> dict[int, LegalPolicy]:
    if path:
        with open(path, encoding="utf-8") as fh:
            raw = yaml.safe_load(fh)
    else:
        text = resources.files("presente.rules").joinpath("politicas/mx_lft.yaml").read_text("utf-8")
        raw = yaml.safe_load(text)
    out: dict[int, LegalPolicy] = {}
    for year, p in raw["politicas"].items():
        out[int(year)] = LegalPolicy(
            year=int(year),
            weekly_ordinary_max_h=p["jornada_semanal_max"],
            ot_double_week_h=p["extra_dobles_semana"],
            ot_triple_week_h=p["extra_triples_semana"],
            ot_daily_max_h=p["extra_max_diarias"],
            ot_days_week_max=p["extra_max_dias_semana"],
            total_daily_max_h=p["total_max_diario"],
        )
    return out


def policy_for_year(year: int, path: str | None = None) -> LegalPolicy:
    policies = _load(path)
    if year in policies:
        return policies[year]
    # Años posteriores al último definido usan la última política (meta 2030: 40 h).
    known = sorted(policies)
    if year > known[-1]:
        return policies[known[-1]]
    raise KeyError(f"No hay política legal definida para {year}")
