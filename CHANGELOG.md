# Cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y versionado semántico.

## [0.4.3] - 2026-12-08

### Cambiado
- Logotipo corregido (sin el punto sobre la "e" ni la sombra en la "P").

## [0.4.2] - 2026-12-08

### Agregado
- Logotipo de Presente en la pantalla de ingreso y en el banner del portal; ícono de pestaña.
  Imágenes en `src/presente/static/` (servidas en `/static`).

### Cambiado
- El banner ahora es blanco con una línea azul-verde (colores del logotipo); la pantalla de
  ingreso muestra solo el logotipo grande, sin banner.

## [0.4.1] - 2026-12-07

### Agregado
- Generador de datos de prueba (`scripts/datos_prueba.py`, `presente.demo_data`): 12 personas en
  2 equipos, 9 semanas de checadas, enmiendas, tiempo extra, resúmenes firmados y pendientes, y un
  supervisor de vacaciones para probar la validación por Recursos Humanos. Respaldo previo.
- Guía de pruebas (`docs/GUIA_PRUEBAS.md` y Word).

### Cambiado
- "Firmas pendientes" cuenta los días desde el cierre del periodo (antes, desde que se generó).
- "Quién debe firmar" ya no repite "Recursos Humanos (Recursos Humanos)".

## [0.4.0] - 2026-12-07

### Agregado
- **Carga masiva de personas** desde Excel (.xlsx) o CSV: plantilla descargable con
  instrucciones y lista de jornadas; revisión previa fila por fila sin guardar nada; confirmación
  que guarda todo o nada. Actualiza por número de empleado; no da de baja a quien no viene.
  Portal (`/rh/empleados/importar`) y comando `importar-empleados [--aplicar]`.
- Sistemas puede cambiar el correo de las cuentas de sistema (RH y SIS).
- Listados muestran la próxima jornada programada ("Oficina desde 04/01/2027").

### Dependencias
- `openpyxl` (lectura y escritura de Excel).

## [0.3.0] - 2026-12-07

### Agregado
- **Módulo de Sistemas** (`/sistemas`, rol `systems`, cuenta `SIS` creada por `migrar`): estado del
  sistema, respaldos (generar, verificar, descargar, restaurar) y contraseñas de todas las cuentas.
- Respaldos PostgreSQL con huella SHA-256 y bitácora en archivo; automático diario
  (`PRESENTE_BACKUP_HOUR`), antes de `migrar` y antes de restaurar.
- Restauración segura: verificación, respaldo de seguridad, modo mantenimiento y una sola transacción.
- Comandos `respaldar`, `respaldos`, `verificar-respaldo`, `restaurar`; `migrar --sin-respaldo`;
  `cambiar-contrasena --forzar-cambio`.
- "Mi contraseña" para todas las personas; cambio obligatorio cuando RH o Sistemas asignan la
  contraseña (migración 0004). Contraseñas temporales que se muestran una sola vez.
- ADR 0009. Prueba de integración real con PostgreSQL (`PRESENTE_TEST_PG_URL`).
- Documentación separada: **manual de usuario** (`docs/MANUAL.md`, solo portal, sin comandos) y
  **guía de administración técnica** (`docs/ADMINISTRACION.md`, instalación, comandos y respaldos).

### Cambiado
- Las cuentas de sistema (RH y SIS) no aparecen en reportes, firmas ni listados de asistencia.
- RH no puede modificar la cuenta de Sistemas; Sistemas no aprueba ni entra a `/rh`.

## [0.2.0] - 2026-12-07

### Agregado
- **Portal de Recursos Humanos** (`/rh`, solo rol admin): tablero, empleados (alta, edición,
  jefe, contraseña, ausencias, baja/reactivación), jornadas (alta, edición, duplicado),
  reporte de horas extra, kardex de asistencia y firmas pendientes; CSV para Excel e
  impresión/PDF.
- Historial de jornadas por persona con fecha de vigencia (migración 0003, ADR 0008).
- `asignar-jornada` y `crear-empleado` aceptan `--desde`; `crear-jornada` acepta `--comida-pagada`.
- Generación manual de resúmenes desde el portal.

- Manual de uso completo: `docs/MANUAL.md` y `docs/Manual_Presente.docx`
  (se regenera con `python scripts/generar_manual.py`).

### Cambiado
- El cálculo usa la jornada vigente de cada día; cambiar un horario no altera periodos anteriores.
- No se puede asignar una jornada que empiece dentro de un periodo ya firmado.
- Una jornada en uso no se edita (se duplica). Aviso si una jornada rebasa el máximo legal semanal.
- RH entra directo a `/rh`; menú "Recursos Humanos" y "Aprobaciones".

## [0.1.2] - 2026-12-05

### Agregado
- Cuenta de sistema **Recursos Humanos** (código `RH`, rol admin, sin jornada), creada por
  `presente migrar`; correo configurable con `PRESENTE_RH_EMAIL`.
- `presente ausencia CODIGO --hasta FECHA | --quitar`: mientras el jefe está ausente, aprueba RH.
- Regla única de autoridad (`services/authority.py`, ADR 0007).
- Migración 0002: `employees.away_until`.

### Cambiado
- RH/admin aprueba y firma como patrón **solo en ausencia del jefe** (antes podía siempre).
- Avisos de tiempo extra sin jefe disponible llegan a RH (antes no llegaban a nadie del patrón).
- `asignar-supervisor` impide cadenas circulares y asignar a RH como jefe.
- `diagnostico` revisa la cuenta RH y su contraseña, y lista a quién atiende RH;
  `listar-empleados` marca "SIN JEFE -> RH" y "ausente -> RH".
- El portal lleva a RH directo a "Mi equipo" y le muestra solo lo que le toca aprobar.
- No se generan resúmenes para cuentas sin jornada.

## [0.1.1] - 2026-12-05

Mejoras surgidas de la primera instalación en Windows.

### Agregado
- `presente diagnostico`: revisa `.env`, conexión, esquema, llave secreta y puerto sin mostrar secretos.
- `presente asignar-supervisor`, `asignar-jornada`, `cambiar-contrasena`, `listar-empleados`, `version`.
- Instalador: detecta los PostgreSQL instalados y su puerto, crea o repara el usuario y la base
  `presente` con contraseña aleatoria, elige un puerto web libre, respalda `.env` como `.env.vN.bak`
  y termina con `migrar` + `diagnostico`.
- Sección "Solución de problemas" en el README.

### Cambiado
- Puerto web por defecto: 8090 (antes 8000, solía chocar con otras aplicaciones).
- Al pedir contraseña: hasta 3 intentos, confirmación, aviso sobre cómo pegar en PowerShell y
  opción `--mostrar`. Ya no termina con un error técnico.
- `crear-empleado` valida que existan la jornada y el supervisor, y que el código/correo no se repitan.
- Errores de conexión a la base y de puerto ocupado se muestran en una línea clara.
- Licencia en formato SPDX (quita el aviso de setuptools) y se silencia un aviso de pruebas.
- `.env.example` e instalador solo con caracteres ASCII (compatibles con Windows PowerShell 5.1).

## [0.1.0] - 2026-12-05
- Primera versión en Python (ver docs/ESTADO.md).
