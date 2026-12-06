# 0007 — Cuenta de Recursos Humanos y regla única de autoridad

- **Estado:** aceptada
- **Fecha:** 2026-12-05

## Contexto
Al probar la v0.1.1 surgió la pregunta "¿quién revisa las checadas del supervisor?". Con la
regla anterior, cualquier admin aprobaba a cualquiera y quien no tenía jefe quedaba sin aviso.

## Decisión
- Existe siempre una **cuenta de sistema "RH" (Recursos Humanos)**, rol admin, sin jornada.
  `presente migrar` la crea si falta (correo en `PRESENTE_RH_EMAIL`). No checa ni firma resúmenes
  propios; administra el sistema.
- Aprueba y firma como patrón **el supervisor asignado**. RH lo hace **solo en ausencia del jefe**:
  sin jefe asignado, jefe inactivo o ausente (`presente ausencia CODIGO --hasta FECHA`).
- Los avisos de tiempo extra van al jefe o, en su ausencia, a RH.
- No se permiten cadenas circulares de supervisión ni asignar RH como jefe.
- Toda la regla vive en `services/authority.py` (fuente única).

## Alternativas consideradas
| Opción | A favor | En contra |
|---|---|---|
| Admin aprueba siempre | Simple | Se salta al jefe; diluye responsabilidad |
| Delegaciones por persona con fechas | Flexible | Más complejo; se puede agregar después |

## Consecuencias
Personal de RH que además trabaja con horario tiene **dos cuentas**: la suya como persona
trabajadora (con jornada y jefe) y la de sistema RH. Conviene que la contraseña de RH la custodie
la jefatura de RH.
