"""Bitácora de auditoría con encadenamiento de hashes (evidencia de integridad).

Cada registro guarda hash = SHA-256(prev_hash + JSON canónico del evento). Si alguien altera
o borra un registro, `verify_chain` lo detecta. Sirve como respaldo probatorio del historial
de modificaciones que exige el registro electrónico de jornada.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from presente.models import AuditLog

GENESIS = "0" * 64


def canonical_json(data: Any) -> str:
    def default(o: Any) -> str:
        if isinstance(o, datetime):
            return o.astimezone(UTC).isoformat()
        if isinstance(o, date):
            return o.isoformat()
        return str(o)

    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=default)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _event_hash(prev_hash: str, ts: datetime, actor: str, action: str, entity: str,
                entity_id: str | None, payload: dict) -> str:
    body = canonical_json(
        {"ts": ts, "actor": actor, "action": action, "entity": entity,
         "entity_id": entity_id, "payload": payload}
    )
    return sha256_text(prev_hash + body)


def record(session: Session, *, actor: str, action: str, entity: str,
           entity_id: str | int | None = None, payload: dict | None = None) -> AuditLog:
    payload = json.loads(canonical_json(payload or {}))
    last = session.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(1)).first()
    prev = last.hash if last else GENESIS
    ts = datetime.now(UTC).replace(microsecond=0)
    eid = str(entity_id) if entity_id is not None else None
    entry = AuditLog(ts=ts, actor=actor, action=action, entity=entity, entity_id=eid,
                     payload=payload, prev_hash=prev,
                     hash=_event_hash(prev, ts, actor, action, entity, eid, payload))
    session.add(entry)
    session.flush()
    return entry


def verify_chain(session: Session) -> tuple[bool, int | None]:
    """Devuelve (ok, id_del_primer_registro_corrupto)."""
    prev = GENESIS
    for e in session.scalars(select(AuditLog).order_by(AuditLog.id)):
        expected = _event_hash(prev, e.ts, e.actor, e.action, e.entity, e.entity_id, e.payload)
        if e.prev_hash != prev or e.hash != expected:
            return False, e.id
        prev = e.hash
    return True, None
