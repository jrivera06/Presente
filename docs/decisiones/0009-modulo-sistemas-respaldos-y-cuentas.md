# 0009 — Módulo de Sistemas: respaldos, restauración y contraseñas

- **Estado:** aceptada
- **Fecha:** 2026-12-07

## Contexto
Se necesita generar y restaurar respaldos de la base y administrar contraseñas de RH, jefes y
empleados desde el portal. Si RH pudiera también restaurar la base, una sola persona podría
alterar horas y después borrar el rastro.

## Decisión
- **Rol nuevo `systems`** y cuenta de sistema **`SIS`** (creada por `presente migrar`, correo en
  `PRESENTE_SIS_EMAIL`). Sin jornada; no aprueba ni ve reportes de asistencia. RH no puede
  modificar la cuenta SIS. (Segregación de funciones.)
- **Respaldos** con `pg_dump -Fc` en `PRESENTE_BACKUP_DIR`, con huella SHA-256 y bitácora en
  archivo (`bitacora_respaldos.log`), que sobrevive a una restauración. Automáticos: diario
  (`PRESENTE_BACKUP_HOUR`), antes de `migrar` y antes de restaurar. Nunca se borran desde Presente.
- **Herramientas**: se busca `pg_dump`/`pg_restore` de la misma versión mayor que el servidor
  (`PRESENTE_PG_BIN_DIR`, PATH o carpetas típicas). La contraseña va solo en `PGPASSWORD` del
  proceso hijo.
- **Restauración**: verifica el archivo, saca respaldo de seguridad, activa modo mantenimiento
  (portal 503, tareas programadas en pausa), `pg_restore --clean --if-exists --single-transaction`
  (todo o nada), migra a la versión vigente, garantiza RH/SIS y registra `system.restore`.
  Solo archivos dentro de la carpeta de respaldos (nombre validado; sin rutas).
- **Contraseñas**: Sistemas puede asignar o generar temporales para cualquier cuenta; RH para
  personas y jefes. Si la asigna otra persona, `must_change_password` obliga a cambiarla al entrar
  (migración 0004). Cada persona cambia la suya en "Mi contraseña" (pide la actual).
- Con MySQL o SQL Server, los respaldos se hacen con las herramientas del motor (el portal lo indica).

## Alternativas consideradas
| Opción | A favor | En contra |
|---|---|---|
| Que RH haga respaldos | Una sola cuenta | Sin segregación de funciones |
| Respaldo con SQLAlchemy (exportar tablas) | Portable | Lento, sin garantías de consistencia ni de restauración |
| Restaurar sin respaldo previo | Más rápido | Riesgo de pérdida irreversible |

## Consecuencias
Para restaurar, el portal cierra sus conexiones y todas las personas deben volver a entrar.
Si otra aplicación mantiene bloqueadas las tablas, la restauración falla tras 30 s sin cambiar nada.
