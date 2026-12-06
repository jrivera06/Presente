# 0004 — Firma electrónica simple y bitácora con hash encadenado

- **Estado:** aceptada (validar con el área legal)
- **Fecha:** 2026-12-05

## Contexto
El registro hace prueba plena si fue acordado entre trabajador y patrón, y debe conservar el
historial de modificaciones. Se pidió que ambos firmen resúmenes semanales y quincenales.

## Decisión
- Resumen = foto JSON canónica + SHA-256. La firma guarda el hash firmado, persona, fecha UTC,
  IP, navegador y si fue de conformidad o con inconformidad (motivo obligatorio).
- Orden: primero la persona trabajadora, después el patrón (supervisor o admin).
- Cambios posteriores generan versión nueva; la anterior queda `superseded`.
- Toda acción va a `audit_log` con `hash = SHA256(prev_hash + evento)`; `presente
  verificar-bitacora` detecta alteraciones.

## Alternativas consideradas
| Opción | A favor | En contra |
|---|---|---|
| e.firma SAT / firma avanzada | Máximo valor probatorio | Complejo para cada trabajador |
| Servicio externo (DocuSign, etc.) | Reconocido | Costo por firma, dependencia externa |

## Consecuencias
Suficiente para el MVP. Si legal lo requiere, en v0.2 se agrega sello de tiempo (TSA) o
exportación a PDF firmado.
