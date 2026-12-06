"""Lectura "batch" de archivos exportados por relojes checadores.

Formatos soportados:
- `csv`: CSV genérico con encabezados. Columnas configurables:
    empleado (obligatoria), fecha_hora (obligatoria, ISO 8601 o "YYYY-MM-DD HH:MM[:SS]"),
    tipo (opcional: IN/OUT/BREAK_START/BREAK_END o E/S/C/R).
- `zkteco`: archivo attlog.dat de relojes ZKTeco y compatibles (separado por tabuladores:
    id, fecha hora, verificación, estado, ...). Estado 0=entrada, 1=salida, 2=salida a
    comida, 3=regreso de comida, 4=entrada extra, 5=salida extra.

Cuando la fuente no indica el tipo, el servicio de importación lo infiere alternando
entrada/salida por día (ver service.infer_kinds).
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from datetime import datetime
from zoneinfo import ZoneInfo

from presente.ingest.base import IngestError, RawPunch
from presente.models import PunchKind

KIND_ALIASES = {
    "IN": PunchKind.IN, "E": PunchKind.IN, "ENTRADA": PunchKind.IN,
    "OUT": PunchKind.OUT, "S": PunchKind.OUT, "SALIDA": PunchKind.OUT,
    "BREAK_START": PunchKind.BREAK_START, "C": PunchKind.BREAK_START, "COMIDA": PunchKind.BREAK_START,
    "BREAK_END": PunchKind.BREAK_END, "R": PunchKind.BREAK_END, "REGRESO": PunchKind.BREAK_END,
}
ZK_STATUS = {
    "0": PunchKind.IN, "1": PunchKind.OUT, "2": PunchKind.BREAK_START,
    "3": PunchKind.BREAK_END, "4": PunchKind.IN, "5": PunchKind.OUT,
}


def parse_ts(value: str, tz: ZoneInfo) -> datetime:
    value = value.strip()
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
            try:
                dt = datetime.strptime(value, fmt)  # noqa: DTZ007
                break
            except ValueError:
                continue
        else:
            raise IngestError(f"Fecha/hora no reconocida: {value!r}") from None
    return dt if dt.tzinfo else dt.replace(tzinfo=tz)


class CsvSource:
    name = "csv"
    ref_type = "code"

    def __init__(self, content: bytes, tz: ZoneInfo, *, col_employee: str = "empleado",
                 col_ts: str = "fecha_hora", col_kind: str = "tipo", delimiter: str = ","):
        self.content, self.tz = content, tz
        self.col_employee, self.col_ts, self.col_kind = col_employee, col_ts, col_kind
        self.delimiter = delimiter
        self.rejected: list[str] = []

    def read(self) -> Iterable[RawPunch]:
        text = self.content.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text), delimiter=self.delimiter)
        if not reader.fieldnames or self.col_employee not in reader.fieldnames \
                or self.col_ts not in reader.fieldnames:
            raise IngestError(
                f"El CSV debe tener las columnas '{self.col_employee}' y '{self.col_ts}'")
        for n, row in enumerate(reader, start=2):
            try:
                ref = (row.get(self.col_employee) or "").strip()
                if not ref:
                    raise IngestError("empleado vacío")
                ts = parse_ts(row[self.col_ts], self.tz)
                raw_kind = (row.get(self.col_kind) or "").strip().upper()
                kind = KIND_ALIASES.get(raw_kind) if raw_kind else None
                if raw_kind and kind is None:
                    raise IngestError(f"tipo desconocido {raw_kind!r}")
                yield RawPunch(employee_ref=ref, ts=ts, kind=kind)
            except (IngestError, KeyError) as exc:
                self.rejected.append(f"Línea {n}: {exc}")


class ZktecoAttlogSource:
    name = "zkteco"
    ref_type = "code"

    def __init__(self, content: bytes, tz: ZoneInfo):
        self.content, self.tz = content, tz
        self.rejected: list[str] = []

    def read(self) -> Iterable[RawPunch]:
        for n, line in enumerate(self.content.decode("utf-8", errors="replace").splitlines(), 1):
            if not line.strip():
                continue
            parts = [p.strip() for p in line.split("\t")]
            try:
                if len(parts) < 2:
                    raise IngestError("faltan columnas")
                ts = parse_ts(parts[1], self.tz)
                status = parts[3] if len(parts) > 3 else ""
                yield RawPunch(employee_ref=parts[0], ts=ts, kind=ZK_STATUS.get(status))
            except IngestError as exc:
                self.rejected.append(f"Línea {n}: {exc}")
