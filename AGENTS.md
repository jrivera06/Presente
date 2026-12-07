# AGENTS.md — Presente

Instrucciones para cualquier agente de IA (Claude Code, Codex, Copilot, Cursor, Gemini, etc.).
Este archivo es la **fuente única**: CLAUDE.md y .github/copilot-instructions.md solo apuntan aquí.

## 1. Qué es este proyecto

**Presente** es el motor central de registro electrónico de jornada laboral para México
(LFT art. 132 fr. XXXIV, vigente desde el 1 de enero de 2027). Recibe checadas de varias
fuentes (Teams Turnos, archivos batch de relojes checadores), calcula horas ordinarias y extra
según la política legal del año, envía recordatorios por Teams, y genera resúmenes semanales y
quincenales que firman electrónicamente la persona trabajadora y el patrón.

Lee antes de trabajar, en este orden:
1. `docs/PROYECTO.md` — qué y por qué (requisitos y reglas legales).
2. `docs/ESTADO.md` — dónde nos quedamos y el siguiente paso.
3. `docs/ARQUITECTURA.md` — componentes y flujo de datos.
4. `docs/decisiones/` — ADR ya tomados. **No los contradigas sin crear un ADR nuevo.**

## 2. Comandos

```bash
# Entorno (Windows: py -3.12 -m venv .venv ; .venv\Scripts\activate)
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# Calidad (deben pasar antes de cada commit)
ruff check src tests migrations
python -m pytest -q
pip-audit

# Base de datos
presente migrar                                   # alembic upgrade head
alembic revision --autogenerate -m "descripcion"  # nueva migración (revisarla a mano)

# Operación
presente --help
presente diagnostico                              # revisa .env, BD, esquema y puerto
presente servir                                   # portal + tareas programadas (puerto 8090)
presente importar archivo.csv --formato csv|zkteco
presente sincronizar-turnos
presente verificar-bitacora
```

## 3. Estructura

```
src/presente/
  config.py          configuración 12-factor (variables PRESENTE_*)
  db.py              motor SQLAlchemy portable, UTCDateTime
  models.py          tablas
  audit.py           bitácora con hash encadenado
  rules/             motor de cálculo (funciones puras) + politicas/mx_lft.yaml
  ingest/            adaptadores de entrada (base, csv_batch, teams_shifts) + service
  services/          timesheet, workflow (enmiendas, tiempo extra), statements, reminders,
                     authority (quién aprueba a quién), hr (personas, jornadas, reportes)
  notify.py          avisos (console, teams_workflow)
  scheduler.py       tareas programadas (APScheduler)
  web.py, templates/ portal y API (FastAPI + Jinja2)
  web_rh.py          portal de Recursos Humanos (/rh), solo rol admin
  web_sis.py         portal de Sistemas (/sistemas), solo rol systems
  maintenance.py     migrar y cuentas de sistema (RH, SIS)
  services/backup.py respaldos y restauración (pg_dump / pg_restore)
  services/accounts.py contraseñas y cambio obligatorio
  cli.py             comandos `presente ...`
migrations/          Alembic
tests/               pytest, datos ficticios
docs/                PROYECTO, ARQUITECTURA, ESTADO, decisiones/, integraciones/
```

## 4. Convenciones

- Python 3.12+, tipado en firmas públicas, `ruff` como linter/formateador (línea 110).
- Código e identificadores en inglés; **textos para usuarios, comentarios de negocio,
  documentación y mensajes de commit en español latino**.
- Commits: Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:`, `test:`, `refactor:`).
- Ramas: `feat/...`, `fix/...`; integrar a `main` solo por Pull Request.
- Versionado semántico; la versión vive en `pyproject.toml` y `src/presente/__init__.py`.
- Toda función nueva del motor de reglas lleva prueba en `tests/`.

## 5. Reglas de negocio que NO se pueden romper

1. **Checadas inmutables.** Nunca `UPDATE`/`DELETE` sobre `punches`. Las correcciones son
   enmiendas aprobadas que crean una checada nueva (`source="amendment"`).
2. **Bitácora.** Toda acción que cambie datos de jornada llama a `audit.record(...)`.
3. **Retención ≥ 5 años.** No crear comandos de purga ni borrado; `retention_years` nunca < 5.
4. **Tiempo extra**: solo cuenta si hay autorización aprobada **y** aceptación de la persona
   (es voluntario). El excedente no autorizado se marca, no se borra.
5. **Topes legales** salen de `rules/politicas/mx_lft.yaml`, nunca de números en el código.
6. **Resúmenes**: se firman sobre el SHA-256 de la foto; si los datos cambian se crea versión
   nueva y la anterior queda `superseded`. Primero firma la persona trabajadora, luego el patrón.
7. **Nadie aprueba lo propio.** Aprueba el supervisor asignado; **Recursos Humanos** (cuenta de
   sistema `RH`, rol admin, sin jornada) solo aprueba cuando no hay jefe disponible (sin jefe,
   jefe inactivo o ausente). La regla vive en `services/authority.py`; no la dupliques. Las
   cadenas de supervisión no pueden ser circulares.
8. **Jornadas con vigencia.** La jornada de una persona se asigna con `hr.assign_schedule(...,
   valid_from)`; nunca cambies `Employee.schedule_id` directamente ni edites una jornada en uso.
   El cálculo usa la jornada vigente de cada día (`hr.schedule_resolver`). No se permite que una
   asignación empiece dentro de un periodo ya firmado.
9. **Segregación de funciones.** RH (rol admin) administra personas y aprueba en ausencia del
   jefe; Sistemas (rol systems) administra respaldos y contraseñas y **no** aprueba ni ve reportes
   de asistencia. Las cuentas de sistema (RH, SIS) no tienen jornada (`SYSTEM_ROLES`).
   Restaurar solo con `services.backup.restore_backup` (respaldo previo obligatorio).
   Nunca pongas la contraseña de la base en la línea de comandos ni en bitácoras.
10. **Bajas, no borrados.** Las personas se dan de baja (`active=False`); nunca se eliminan.
11. **Portabilidad de BD**: solo tipos genéricos de SQLAlchemy; fechas en UTC (`UTCDateTime`);
   nada específico de PostgreSQL. Debe poder migrar a MySQL o SQL Server.
12. **Sin dependencias de nube en el núcleo.** Azure/AWS son destinos de despliegue, no SDKs.
13. **Tono humano.** Los mensajes al personal son respetuosos y explican el porqué; el objetivo
    es cuidar el tiempo de las personas, no vigilarlas.

## 6. Seguridad (obligatorio)

- Cero secretos en código o Git. Todo en `.env` (excluido) o en el almacén de secretos del
  servidor. Solo se versiona `.env.example` con valores ficticios.
- Consultas solo con SQLAlchemy (parametrizadas). Nunca concatenar SQL.
- Validar toda entrada externa (archivos, formularios, Graph). Límite de tamaño en cargas.
- No registrar en bitácoras de aplicación contraseñas, tokens ni datos personales sensibles.
- Datos de prueba 100 % ficticios (dominio `ejemplo.test`). Nunca datos reales de empleados.
- Permisos mínimos en Entra ID: `Schedule.Read.All` (aplicación) para leer Turnos.
- Cualquier dependencia nueva se justifica en el PR y pasa `pip-audit`.

## 7. Al iniciar una sesión

1. Lee los archivos de la sección 1.
2. Resume en 5 líneas dónde estamos y el siguiente paso; espera confirmación si el usuario
   lo pidió.
3. Corre `ruff` y `pytest` para confirmar que partes de verde.

## 8. Al cerrar una sesión

1. `ruff check` y `pytest` en verde.
1. Si cambió algo que ve el usuario en el portal, actualiza `docs/MANUAL.md` (manual de
   usuario: **sin comandos ni temas de servidor**) y regenera el Word con
   `python scripts/generar_manual.py`. Comandos, instalación, actualización y respaldos
   desde consola van en `docs/ADMINISTRACION.md` (guía técnica, uso interno de Sistemas).
2. Actualiza `docs/ESTADO.md`: qué se hizo, archivos tocados, pendientes, siguiente paso.
3. Si hubo una decisión de diseño, crea `docs/decisiones/NNNN-titulo.md` desde la plantilla.
4. Si cambió la arquitectura, actualiza `docs/ARQUITECTURA.md`.
5. Commit (Conventional Commits) y push a tu rama.
