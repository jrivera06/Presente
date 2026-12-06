# 0005 — Avisos por Teams Workflows en v0.1

- **Estado:** aceptada
- **Fecha:** 2026-12-05

## Contexto
Hay que recordar a cada persona por Teams. Microsoft Graph no permite que una app envíe
mensajes de chat a nombre propio; el camino formal es un bot (Bot Framework + Azure Bot).

## Decisión
v0.1 hace POST a un flujo de **Teams Workflows** (Power Automate, desencadenador "Cuando se
recibe una solicitud de webhook de Teams") que publica una tarjeta adaptable en el chat 1:1
con la persona como Flow bot. Interfaz `Notifier` para cambiar de canal sin tocar la lógica.

## Alternativas consideradas
| Opción | A favor | En contra |
|---|---|---|
| Bot de Teams propio | Experiencia completa, botones "checar" | Requiere Azure Bot y endpoint público |
| Notificaciones de actividad (Graph) | Nativas | Requiere app de Teams instalada por usuario |
| Correo | Simple | No es lo pedido; se ignora |

## Consecuencias
Rápido de implementar sin exponer Presente a Internet. La URL del flujo es un secreto.
v0.3: bot propio.
