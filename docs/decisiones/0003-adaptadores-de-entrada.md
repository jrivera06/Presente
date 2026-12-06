# 0003 — Adaptadores de entrada intercambiables

- **Estado:** aceptada
- **Fecha:** 2026-12-05

## Contexto
Presente es el motor central: debe aceptar checadas de hardware y software distintos.

## Decisión
Cada fuente implementa `AttendanceSource` (`ingest/base.py`) y devuelve `RawPunch`
(persona, hora con zona, tipo opcional, id externo). `ingest/service.py` hace el resto:
identifica a la persona (por número de empleado o ID de Entra), infiere entrada/salida si la
fuente no lo dice, evita duplicados (SHA-256 del lote + llave única de checada) y deja bitácora.
Fuentes v0.1: `csv`, `zkteco` (attlog.dat) y `teams_shifts` (Graph timeCards).

## Consecuencias
Agregar un reloj nuevo = un archivo nuevo con un parser, sin tocar reglas ni base de datos.
