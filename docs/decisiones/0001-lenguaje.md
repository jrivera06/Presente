# 0001 — Lenguaje: Python 3.12+ con FastAPI

- **Estado:** aceptada
- **Fecha:** 2026-12-05

## Contexto
El responsable pidió Python y que el desarrollo lo haga Claude Code. Debe correr en cualquier
equipo Windows y poder subir a Azure/AWS. Existía un prototipo en Node.js/Docker.

## Decisión
Python 3.12+, FastAPI (web/API), SQLAlchemy 2 + Alembic (datos), APScheduler (tareas),
Typer (CLI), MSAL + httpx (Microsoft Graph). El prototipo Node.js queda en la etiqueta
`v0-node-prototype`.

## Alternativas consideradas
| Opción | A favor | En contra |
|---|---|---|
| Python + FastAPI | Pedido por el responsable; gran ecosistema; el lenguaje que mejor dominan las IA; MSAL oficial | Requiere instalar Python en Windows |
| Node.js/TypeScript (prototipo) | Ya había código | No era el lenguaje elegido; el prototipo dependía de Docker |
| C# / .NET 8 | Excelente en Windows/Azure | Curva mayor para el equipo; no fue lo pedido |

## Consecuencias
Instalación sencilla con `pip`; un solo proceso. Hay que fijar versiones y correr `pip-audit`.
