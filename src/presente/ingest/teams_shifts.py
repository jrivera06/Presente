"""Fuente: tarjetas de tiempo (timeCards) del reloj de Turnos (Shifts) de Microsoft Teams.

API: GET https://graph.microsoft.com/v1.0/teams/{teamId}/schedule/timeCards
Permiso de aplicación (mínimo privilegio): Schedule.Read.All, con consentimiento de administrador.
Autenticación: client credentials (MSAL). El secreto se lee de variables de entorno.

Cada timeCard trae clockInEvent, clockOutEvent y breaks[] (start/end); se convierten en
checadas IN, OUT, BREAK_START y BREAK_END. El usuario se identifica por su ID de objeto de
Entra ID (Employee.entra_object_id).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from datetime import datetime

import httpx
import msal

from presente.config import Settings
from presente.ingest.base import IngestError, RawPunch
from presente.models import PunchKind

GRAPH = "https://graph.microsoft.com/v1.0"
SCOPE = ["https://graph.microsoft.com/.default"]


def _parse_graph_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def timecard_to_punches(card: dict) -> list[RawPunch]:
    user = card.get("userId")
    if not user:
        return []
    cid = card.get("id", "")
    out: list[RawPunch] = []
    events = [
        ("clockInEvent", PunchKind.IN),
        ("clockOutEvent", PunchKind.OUT),
    ]
    for key, kind in events:
        ts = _parse_graph_dt((card.get(key) or {}).get("dateTime"))
        if ts:
            out.append(RawPunch(user, ts, kind, f"{cid}:{key}"))
    for i, br in enumerate(card.get("breaks") or []):
        for key, kind in (("start", PunchKind.BREAK_START), ("end", PunchKind.BREAK_END)):
            ts = _parse_graph_dt((br.get(key) or {}).get("dateTime"))
            if ts:
                out.append(RawPunch(user, ts, kind, f"{cid}:break{i}:{key}"))
    return out


class TeamsShiftsSource:
    name = "teams_shifts"
    ref_type = "entra"

    def __init__(self, settings: Settings, client: httpx.Client | None = None):
        if not (settings.graph_tenant_id and settings.graph_client_id
                and settings.graph_client_secret):
            raise IngestError("Faltan PRESENTE_GRAPH_TENANT_ID / CLIENT_ID / CLIENT_SECRET")
        if not settings.team_ids:
            raise IngestError("Falta PRESENTE_SHIFTS_TEAM_IDS")
        self.settings = settings
        self.client = client or httpx.Client(timeout=30)
        self.rejected: list[str] = []

    def _token(self) -> str:
        app = msal.ConfidentialClientApplication(
            self.settings.graph_client_id,
            authority=f"https://login.microsoftonline.com/{self.settings.graph_tenant_id}",
            client_credential=self.settings.graph_client_secret,
        )
        result = app.acquire_token_for_client(scopes=SCOPE)
        if "access_token" not in result:
            raise IngestError(f"No se obtuvo token de Graph: {result.get('error')}")
        return result["access_token"]

    def _cards(self, token: str, team_id: str) -> Iterator[dict]:
        headers = {"Authorization": f"Bearer {token}"}
        if self.settings.shifts_acts_as_user_id:
            headers["MS-APP-ACTS-AS"] = self.settings.shifts_acts_as_user_id
        url: str | None = f"{GRAPH}/teams/{team_id}/schedule/timeCards"
        while url:
            resp = self.client.get(url, headers=headers)
            if resp.status_code >= 400:
                raise IngestError(f"Graph {resp.status_code} en equipo {team_id}: {resp.text[:300]}")
            data = resp.json()
            yield from data.get("value", [])
            url = data.get("@odata.nextLink")

    def read(self) -> Iterable[RawPunch]:
        token = self._token()
        for team_id in self.settings.team_ids:
            for card in self._cards(token, team_id):
                yield from timecard_to_punches(card)
