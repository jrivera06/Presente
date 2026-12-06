"""Contrato común para cualquier fuente de checadas (hardware o software).

Para agregar una fuente nueva: crear un módulo en presente/ingest/ con una clase que
implemente `AttendanceSource` y registrarla en SOURCES (ver ADR 0003).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from presente.models import PunchKind


@dataclass(frozen=True)
class RawPunch:
    """Checada normalizada. `employee_ref` es el número de empleado o el ID de Entra."""

    employee_ref: str
    ts: datetime  # siempre con zona horaria
    kind: PunchKind | None  # None = la fuente no dice si es entrada o salida
    external_id: str | None = None


class AttendanceSource(Protocol):
    name: str
    # "code" = employee_ref es número de empleado; "entra" = ID de objeto de Entra ID
    ref_type: str

    def read(self) -> Iterable[RawPunch]: ...


class IngestError(ValueError):
    pass
