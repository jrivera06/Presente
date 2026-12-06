# Arquitectura — Presente v0.1

## Vista general

```
 Fuentes de checadas                    Presente (un solo proceso Python)                      Personas
 ───────────────────                    ─────────────────────────────────                      ────────
 Teams Turnos (Graph) ──cada 10 min──►┐
 Relojes: CSV / attlog.dat ──batch───►├─► ingest (adaptadores) ─► punches (inmutables)
 (futuro: SDK, API, otros) ──────────►┘           │                     │
                                                  ▼                     ▼
                                           audit_log (hash)     rules/engine + politicas YAML
                                                                        │
                       scheduler (APScheduler) ─────────────────────────┤
                        • recordatorios c/min  ──► notify ──► Teams Workflows ──► chat 1:1
                        • resúmenes semanales/quincenales ──► statements ──► portal web ──► firma
                                                                        │
                                         PostgreSQL (o MySQL / SQL Server) vía SQLAlchemy
```

## Componentes

| Componente | Archivo | Responsabilidad |
|---|---|---|
| Configuración | `config.py` | Variables `PRESENTE_*`; valida retención ≥ 5 años. |
| Acceso a datos | `db.py`, `models.py`, `migrations/` | ORM portable; fechas en UTC; migraciones Alembic. |
| Adaptadores | `ingest/*.py` | Convierten cada fuente a `RawPunch`; `service.py` importa sin duplicar. |
| Motor de reglas | `rules/engine.py`, `rules/policy.py` | Funciones puras: arma días, clasifica dobles/triples, detecta incumplimientos, calcula capacidad de autorización. |
| Flujos | `services/workflow.py` | Enmiendas y tiempo extra con aprobación y validación legal. |
| Resúmenes | `services/statements.py` | Foto JSON + SHA-256, firmas, versiones. |
| Recordatorios | `services/reminders.py`, `notify.py` | Qué aviso toca y envío por canal. |
| Auditoría | `audit.py` | Bitácora encadenada y verificación. |
| Interfaz | `web.py`, `templates/`, `cli.py` | Portal (FastAPI + Jinja2) y comandos. |
| Programador | `scheduler.py` | Tareas periódicas dentro del mismo proceso. |

## Modelo de datos

| Tabla | Contenido |
|---|---|
| `work_schedules` | Jornadas pactadas. |
| `employees` | Personas, rol, jornada, supervisor, ID de Entra, contraseña (hash). |
| `import_batches` | Cada archivo o sincronización (SHA-256 único). |
| `punches` | Checadas normalizadas (única por persona + hora + tipo). **Solo inserción.** |
| `amendments` | Checadas extemporáneas solicitadas y su resolución. |
| `overtime_authorizations` | Tiempo extra solicitado/aprobado y aceptación de la persona. |
| `statements` | Resúmenes semanales/quincenales con foto JSON, hash, estado y versión. |
| `signatures` | Firma de persona y patrón (hash firmado, fecha, IP, navegador, conformidad). |
| `notifications` | Avisos enviados (uno por tipo y día). |
| `audit_log` | Bitácora encadenada. |

## Flujo de un día (jornada 09:00–18:00)

1. 09:00 la persona checa en Turnos → en ≤10 min Presente lo sincroniza.
2. 09:15 si no hay entrada → aviso amable.
3. 14:00 si no hay salida a comida → aviso.
4. 18:00 si no hay salida → aviso "tu jornada terminó".
5. 18:15 si sigue sin salida y sin tiempo extra → aviso al supervisor: autorizar (con aceptación
   de la persona y dentro de topes) o pedir que registre su salida.
6. Lunes 06:00 → resumen semanal; la persona firma, luego el supervisor.
7. Días 1 y 16 → resumen quincenal.

## Despliegue

- **v0.1 standalone Windows:** Python 3.12 + PostgreSQL 16 en el mismo equipo; `presente servir`
  como servicio de Windows (NSSM o Programador de tareas). Ver README.
- **Crecimiento:** cambiar `PRESENTE_DATABASE_URL` a MySQL/SQL Server y correr `presente migrar`.
- **Nube (futuro):** contenedor en Azure App Service / Container Apps o AWS ECS/App Runner con
  Azure Database for PostgreSQL o Amazon RDS. Secretos en Key Vault / Secrets Manager vía
  variables de entorno. Ver ADR 0006.

## Escalabilidad conocida

- El programador corre dentro del proceso web: desplegar **una sola instancia** en v0.1. Para
  varias instancias, separar `scheduler` en su propio proceso (pendiente v0.3).
