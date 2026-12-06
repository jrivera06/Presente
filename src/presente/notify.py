"""Envío de avisos a la persona trabajadora o a su supervisor.

Canales:
- console: escribe en la bitácora (desarrollo).
- teams_workflow: hace POST a un flujo de Teams Workflows (Power Automate) que publica una
  tarjeta adaptable en el chat 1:1 con la persona (Flow bot). Ver docs/integraciones/teams.md.
  La URL del flujo es un secreto: va en PRESENTE_TEAMS_WORKFLOW_URL.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol

import httpx

from presente.config import Settings

log = logging.getLogger("presente.notify")


@dataclass(frozen=True)
class Message:
    recipient_email: str
    title: str
    text: str
    kind: str
    link: str | None = None


class Notifier(Protocol):
    channel: str

    def send(self, msg: Message) -> bool: ...


class ConsoleNotifier:
    channel = "console"

    def __init__(self) -> None:
        self.sent: list[Message] = []

    def send(self, msg: Message) -> bool:
        self.sent.append(msg)
        log.info("[aviso %s] %s: %s", msg.kind, msg.title, msg.text)
        return True


def adaptive_card(msg: Message) -> dict:
    body = [
        {"type": "TextBlock", "text": msg.title, "weight": "Bolder", "size": "Medium",
         "wrap": True},
        {"type": "TextBlock", "text": msg.text, "wrap": True},
    ]
    card = {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
            "type": "AdaptiveCard", "version": "1.4", "body": body}
    if msg.link:
        card["actions"] = [{"type": "Action.OpenUrl", "title": "Abrir Presente", "url": msg.link}]
    return card


class TeamsWorkflowNotifier:
    channel = "teams_workflow"

    def __init__(self, url: str, client: httpx.Client | None = None):
        if not url.startswith("https://"):
            raise ValueError("PRESENTE_TEAMS_WORKFLOW_URL debe ser https")
        self.url = url
        self.client = client or httpx.Client(timeout=15)

    def send(self, msg: Message) -> bool:
        payload = {
            "type": "message",
            "presente": {"recipient": msg.recipient_email, "kind": msg.kind},
            "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive",
                             "content": adaptive_card(msg)}],
        }
        try:
            resp = self.client.post(self.url, json=payload)
            ok = resp.status_code < 300
            if not ok:
                log.warning("Teams Workflow respondió %s", resp.status_code)
            return ok
        except httpx.HTTPError as exc:
            log.warning("No se pudo enviar aviso a Teams: %s", type(exc).__name__)
            return False


def build_notifier(settings: Settings) -> Notifier:
    if settings.notifier == "teams_workflow":
        return TeamsWorkflowNotifier(settings.teams_workflow_url)
    return ConsoleNotifier()
