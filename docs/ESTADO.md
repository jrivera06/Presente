# Estado del proyecto — bitácora de traspaso

**Versión:** 0.4.3 · **Rama de trabajo:** `feat/python-v0.1` · **Última sesión:** 2026-12-07

## Dónde estamos

Se reescribió Presente en Python (el prototipo anterior en Node.js/Docker quedó en la etiqueta
`v0-node-prototype`). El MVP standalone está completo y probado:

- Ingesta CSV, ZKTeco y Teams Turnos (Graph `timeCards`), idempotente.
- Motor de reglas LFT 2026–2030 desde YAML, con pruebas.
- Enmiendas, tiempo extra con topes y aceptación, resúmenes semanales/quincenales con firmas.
- Recordatorios (consola o Teams Workflows), bitácora encadenada, portal y CLI.
- 25 pruebas automatizadas en verde; probado de punta a punta en PostgreSQL 16.

## Sesión 2026-12-05 (Claude)

- Archivos creados: todo `src/presente/`, `tests/`, `migrations/`, `docs/`, AGENTS.md, CI.
- Decisiones: ADR 0001–0006.

## Sesión 2026-12-05 (2) — primera instalación en Windows

Instalado en el equipo de desarrollo (C:\PRESENTE). Problemas encontrados y resueltos en v0.1.1:
dos PostgreSQL (16 y 17) en puertos distintos, `.env` con la contraseña `CAMBIAR`, contraseña
corta al crear empleados (pegado con Ctrl+V), puertos 8000 y 8010 ocupados por otras
aplicaciones (SEPAF). Ver CHANGELOG.md.

## Sesión 2026-12-05 (3) — autoridad y Recursos Humanos

Pregunta del responsable: ¿quién revisa al supervisor? Se definió la cuenta de sistema RH
(superadmin sin jornada que aprueba solo en ausencia del jefe), ausencias temporales y bloqueo de
cadenas circulares (ADR 0007, v0.1.2, 46 pruebas).

## Sesión 2026-12-07 — módulo de Recursos Humanos

Portal `/rh` (empleados, jornadas, horas extra, kardex, firmas pendientes), historial de jornadas
con vigencia (ADR 0008, migración 0003). 57 pruebas; validado en PostgreSQL 16 con actualización
de una base existente.

Ideas siguientes para RH: recordatorio por Teams a quien tiene firmas pendientes, reporte para
la autoridad (PDF por persona/periodo con firmas), exportación a nómina, carga masiva de
empleados por CSV, reportes del equipo para supervisores.

## Sesión 2026-12-07 (2) — módulo de Sistemas

Respaldos/restauración PostgreSQL desde portal y consola, cuenta SIS, contraseñas temporales y
cambio obligatorio (ADR 0009, migración 0004). 64 pruebas + integración real en PostgreSQL 16
(respaldo, verificación, alteración detectada, restauración, bitácora íntegra).

Pendiente sugerido: copiar automáticamente la carpeta de respaldos a un recurso compartido,
bloqueo de cuenta tras intentos fallidos de inicio de sesión, y aviso por Teams si falla el
respaldo automático.

## Sesión 2026-12-07 (3) — carga masiva

Carga masiva de personas desde Excel/CSV con revisión previa y aplicación todo-o-nada; cambio de
correo de cuentas de sistema. 86 pruebas; validado en PostgreSQL 16.

Siguiente sugerido: sincronización con Entra ID (correo e ID por employeeId) y luego SSO.

## Sesión 2026-12-07 (4) — datos de prueba

Generador de escenario de prueba y guía de pruebas por perfil. Probado en PostgreSQL 16 limpio
(2,133 checadas, 156 resúmenes; RH con 2 a 4 pendientes por persona del equipo B).

## Pendientes (en orden)

1. **Validación legal** de `rules/politicas/mx_lft.yaml` y de los textos de firma (área legal).
2. **Piloto con Teams Turnos:** registrar la app en Entra ID (`Schedule.Read.All`), obtener los
   `team_id` y probar `presente sincronizar-turnos` con un equipo pequeño.
3. Crear el flujo de **Teams Workflows** y probar avisos reales (docs/integraciones/teams.md).
4. Instalar como servicio de Windows y configurar respaldo diario `pg_dump` con retención ≥ 5 años.
5. v0.2: inicio de sesión con Entra ID (OIDC), reporte PDF por persona/periodo para la autoridad,
   exportación a nómina, días festivos y descanso semanal.
6. v0.3: bot de Teams propio, programador como proceso separado, Dockerfile para Azure/AWS.

## Siguiente paso concreto

Revisar y aprobar el Pull Request de `feat/python-v0.1` a `main`; luego ejecutar el punto 2.
