# 0002 — PostgreSQL por defecto, portable a MySQL y SQL Server

- **Estado:** aceptada
- **Fecha:** 2026-12-05

## Contexto
Se requiere una base gratuita para empezar y poder migrar a una más grande si crece.

## Decisión
PostgreSQL 16 por defecto. Acceso solo vía SQLAlchemy con tipos genéricos; migraciones con
Alembic (`render_as_batch`). Fechas guardadas en UTC sin zona (`UTCDateTime`) porque MySQL no
guarda zona horaria. Enums como texto (`native_enum=False`). JSON con `sa.JSON`.
Cambiar de motor = cambiar `PRESENTE_DATABASE_URL`, instalar el extra (`.[mysql]` o `.[mssql]`)
y `presente migrar`; los datos se copian con una herramienta ETL o script.

## Alternativas consideradas
| Opción | A favor | En contra |
|---|---|---|
| SQLite | Cero instalación | No apto para varios usuarios ni 5 años de datos |
| PostgreSQL con funciones propias (triggers, JSONB) | Más potencia | Rompe la portabilidad |

## Consecuencias
La inmutabilidad de checadas se garantiza en la aplicación. Opcional en producción: quitar
permisos UPDATE/DELETE sobre `punches` y `audit_log` al usuario de la aplicación en la base.
