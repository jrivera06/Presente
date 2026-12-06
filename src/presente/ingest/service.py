"""Importación idempotente de checadas desde cualquier fuente."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from presente import audit
from presente.ingest.base import AttendanceSource, RawPunch
from presente.models import Employee, ImportBatch, Punch, PunchKind


@dataclass
class ImportResult:
    batch_id: int | None
    records: int = 0
    imported: int = 0
    duplicates: int = 0
    rejected: list[str] = field(default_factory=list)
    already_imported: bool = False


def infer_kinds(punches: list[RawPunch], tz: ZoneInfo) -> list[RawPunch]:
    """Para fuentes sin tipo: alterna IN/OUT por empleado y día local, en orden cronológico."""
    groups: dict[tuple[str, object], list[RawPunch]] = defaultdict(list)
    out: list[RawPunch] = []
    for p in punches:
        if p.kind is None:
            groups[(p.employee_ref, p.ts.astimezone(tz).date())].append(p)
        else:
            out.append(p)
    for items in groups.values():
        for i, p in enumerate(sorted(items, key=lambda x: x.ts)):
            kind = PunchKind.IN if i % 2 == 0 else PunchKind.OUT
            out.append(RawPunch(p.employee_ref, p.ts, kind, p.external_id))
    return out


def _content_hash(source_name: str, raw: bytes | None, punches: list[RawPunch]) -> str:
    h = hashlib.sha256(source_name.encode())
    if raw is not None:
        h.update(raw)
    else:
        for p in sorted(punches, key=lambda x: (x.employee_ref, x.ts.isoformat(), str(x.kind))):
            h.update(f"{p.employee_ref}|{p.ts.isoformat()}|{p.kind}|{p.external_id}\n".encode())
    return h.hexdigest()


def import_from_source(session: Session, source: AttendanceSource, *, tz: ZoneInfo,
                       actor: str, raw: bytes | None = None,
                       file_name: str | None = None) -> ImportResult:
    punches = list(source.read())
    rejected = list(getattr(source, "rejected", []))
    digest = _content_hash(source.name, raw, punches)
    if session.scalar(select(ImportBatch.id).where(ImportBatch.content_sha256 == digest)):
        return ImportResult(batch_id=None, records=len(punches), already_imported=True)

    punches = infer_kinds(punches, tz)
    batch = ImportBatch(source=source.name, file_name=file_name, content_sha256=digest,
                        records=len(punches) + len(rejected))
    session.add(batch)
    session.flush()

    col = Employee.entra_object_id if source.ref_type == "entra" else Employee.code
    refs = {p.employee_ref for p in punches}
    emp_map = {
        ref: eid for ref, eid in session.execute(
            select(col, Employee.id).where(col.in_(refs))) if ref
    } if refs else {}

    result = ImportResult(batch_id=batch.id, records=batch.records, rejected=rejected)
    seen: set[tuple[int, object, PunchKind]] = set()
    for p in punches:
        emp_id = emp_map.get(p.employee_ref)
        if emp_id is None:
            result.rejected.append(f"Empleado no registrado: {p.employee_ref}")
            continue
        key = (emp_id, p.ts, p.kind)
        exists = key in seen or session.scalar(
            select(Punch.id).where(Punch.employee_id == emp_id, Punch.ts == p.ts,
                                   Punch.kind == p.kind))
        if exists:
            result.duplicates += 1
            continue
        seen.add(key)
        session.add(Punch(employee_id=emp_id, ts=p.ts, kind=p.kind, source=source.name,
                          external_id=p.external_id, batch_id=batch.id))
        result.imported += 1

    batch.imported, batch.duplicates = result.imported, result.duplicates
    batch.rejected = len(result.rejected)
    audit.record(session, actor=actor, action="import", entity="import_batch",
                 entity_id=batch.id,
                 payload={"source": source.name, "file": file_name, "sha256": digest,
                          "imported": result.imported, "duplicates": result.duplicates,
                          "rejected": len(result.rejected)})
    return result
