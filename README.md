# Presente

**Motor central de registro electrónico de jornada laboral** (México, LFT art. 132 fr. XXXIV,
obligatorio desde el 1 de enero de 2027).

Presente recibe checadas de **Teams Turnos** y de **relojes checadores** (archivos batch), calcula
horas ordinarias y extra según la ley vigente de cada año (46 h semanales en 2027), recuerda por
Teams cuándo checar, exige autorización para el tiempo extra y genera resúmenes **semanales y
quincenales que firman la persona trabajadora y el patrón**. Todo se conserva al menos 5 años con
evidencia de integridad.

> La idea no es vigilar: es que ambas partes tengan certeza de las horas trabajadas, que el
> tiempo extra sea justo y voluntario, y que la jornada se respete.

> **Manual de usuario** (portal, para personas, jefes, RH y Sistemas): [docs/MANUAL.md](docs/MANUAL.md)
> (también en Word: [docs/Manual_Presente.docx](docs/Manual_Presente.docx)).
> **Guía de administración técnica** (instalación, comandos, respaldos; solo Sistemas):
> [docs/ADMINISTRACION.md](docs/ADMINISTRACION.md).

## Funciones

- Importación de checadas: Teams Turnos (Microsoft Graph), CSV genérico y ZKTeco `attlog.dat`.
- Reglas LFT 2026–2030 configurables en `src/presente/rules/politicas/mx_lft.yaml`.
- Recordatorios: entrada (+15 min), comida, salida y aviso al supervisor si no hay salida ni
  tiempo extra autorizado.
- Tiempo extra solo con autorización del patrón, aceptación de la persona y dentro de topes.
- Enmiendas (checadas olvidadas) con aprobación electrónica.
- Resúmenes con firma electrónica, versiones y bitácora con hash encadenado.
- PostgreSQL gratuito; portable a MySQL o SQL Server.

## Instalación en Windows (standalone)

Requisitos: Windows 10/11 o Server 2019+, **Python 3.12+**, **PostgreSQL 16+**.

```powershell
winget install Python.Python.3.12
winget install PostgreSQL.PostgreSQL.16
winget install Git.Git
git clone https://github.com/jrivera06/Presente.git C:\PRESENTE
cd C:\PRESENTE
powershell -ExecutionPolicy Bypass -File .\scripts\windows\instalar.ps1
```

El instalador:
- crea el entorno `.venv` e instala dependencias;
- crea `.env` con una llave aleatoria (solo tu usuario puede leerlo);
- **detecta los PostgreSQL instalados y su puerto** (si hay varios, te pregunta cuál);
- si aceptas, **crea el usuario y la base `presente`** con una contraseña aleatoria y la
  escribe en `.env` (solo te pide la contraseña del usuario `postgres`);
- **elige un puerto web libre** (8090 o el siguiente disponible);
- ejecuta `presente migrar` y `presente diagnostico`.

Antes de cambiar `.env` guarda una copia `.env.vN.bak`. Puedes volver a ejecutarlo para
reparar la instalación; no borra datos.

Después, en una ventana nueva:

```powershell
cd C:\PRESENTE
.\.venv\Scripts\activate
presente crear-jornada Oficina --inicio 09:00 --fin 18:00 --comida 14:00
presente crear-empleado S001 "Nombre Supervisor" supervisor@empresa.com --jornada Oficina --rol supervisor --con-contrasena
presente crear-empleado E001 "Nombre Persona" persona@empresa.com --jornada Oficina --supervisor supervisor@empresa.com --entra-id <objectId> --con-contrasena
presente importar ejemplos\checadas_ejemplo.csv
presente servir                          # http://localhost:8090
```

### Comandos útiles

| Comando | Para qué |
|---|---|
| `presente diagnostico` | Revisa `.env`, conexión a la base, esquema, llave y puerto (sin mostrar secretos). |
| `presente listar-empleados` | Personas con rol, jornada, supervisor y si tienen contraseña. |
| `presente asignar-supervisor E001 sup@empresa.com` | Asigna o cambia el supervisor. |
| `presente asignar-jornada E001 Oficina --desde 2027-01-04` | Asigna o cambia la jornada a partir de una fecha. |
| `presente cambiar-contrasena E001 [--mostrar]` | Asigna o cambia la contraseña del portal (mínimo 12). |
| `presente ausencia S001 --hasta 2027-01-15` | El jefe se va de vacaciones: mientras tanto aprueba RH (`--quitar` para terminar). |
| `presente respaldar` / `respaldos` / `verificar-respaldo` / `restaurar` | Respaldos de la base desde la consola. |
| `presente version` | Versión instalada. |

### Módulo de Recursos Humanos (portal `/rh`)

Entra con la cuenta `RH`. Desde el navegador puedes:

| Sección | Qué hace |
|---|---|
| **Inicio** | Personas activas, firmas pendientes (de personas y de jefes), inconformidades, solicitudes por aprobar y quién no tiene jefe disponible. |
| **Empleados** | Alta, edición, jefe directo, ID de Entra, contraseña del portal, ausencias del jefe, baja y reactivación (nunca se borra a nadie). |
| **Jornadas** | Alta y edición de jornadas. Una jornada ya asignada no se edita: se duplica y se asigna con fecha de vigencia. Avisa si rebasa el máximo legal semanal. |
| **Asignar jornada** | Desde la ficha del empleado, con fecha "a partir de". Cambiar el horario **no altera** cálculos anteriores ni periodos firmados. |
| **Horas extra** | Por persona y periodo (o por equipo): ordinarias, extra dobles y triples, tiempo que rebasa el tope legal y tiempo fuera de jornada sin autorizar. CSV para Excel o imprimir/PDF. |
| **Kardex** | Asistencia día por día de una persona: horario, checadas (con marca de enmienda), horas, extra, observaciones, enmiendas y estado de firmas. CSV o imprimir/PDF. |
| **Firmas pendientes** | Quién debe firmar (la persona o su jefe/RH), cuántos días lleva pendiente e inconformidades. CSV. Botón para generar resúmenes a mano. |

### Módulo de Sistemas (portal `/sistemas`)

Entra con la cuenta `SIS` (Sistemas/TI). Estado del sistema; **respaldos** (generar, verificar con
SHA-256, descargar y **restaurar** con respaldo de seguridad previo y modo mantenimiento); y
**contraseñas** de RH, jefes y empleados (asignar o generar temporal; la persona la cambia al entrar).
Sistemas no aprueba ni ve reportes de asistencia, y RH no restaura respaldos (segregación de funciones).
Respaldo automático diario a las 02:30 y antes de cada `presente migrar`.

### Quién aprueba qué

- Cada persona la aprueba **su supervisor** (enmiendas, tiempo extra y firma de resúmenes como patrón).
- **Recursos Humanos** es una cuenta de sistema (código `RH`, rol admin, sin jornada) que
  `presente migrar` crea sola. Administra el sistema y **aprueba solo en ausencia del jefe**:
  personas sin jefe, jefe inactivo o marcado como ausente. Asígnale contraseña con
  `presente cambiar-contrasena RH`.
- Nadie aprueba lo suyo y no se permiten cadenas circulares (A jefe de B y B jefe de A).
- `presente diagnostico` y `presente listar-empleados` muestran quién no tiene jefe disponible.

### Solución de problemas

| Síntoma | Causa y solución |
|---|---|
| `la autentificación password falló para el usuario «presente»` | La contraseña o el puerto de `PRESENTE_DATABASE_URL` no coinciden. Ejecuta `presente diagnostico`; si dice "contraseña de 7 caracteres" sigue el valor `CAMBIAR`. Vuelve a correr el instalador y responde S para reparar el usuario. |
| Tienes dos PostgreSQL (p. ej. 16 y 17) | Cada uno usa un puerto distinto (5432, 5433). Usa en `.env` el puerto del servidor donde está la base `presente`. |
| `Puerto ... ya está en uso` | Otra aplicación usa ese puerto. Cambia `PRESENTE_PORT` y `PRESENTE_BASE_URL` en `.env`, o vuelve a correr el instalador. |
| La contraseña "no tiene 12 caracteres" aunque la pegaste | En PowerShell, Ctrl+V a veces no pega en campos ocultos: usa clic derecho o `--mostrar`. |
| `presente` no se reconoce | Abre la ventana en `C:\PRESENTE` y activa el entorno: `.\.venv\Scripts\activate`. |

### Como servicio de Windows

Con [NSSM](https://nssm.cc): `nssm install Presente "C:\ruta\Presente\.venv\Scripts\presente.exe" servir`
y en *AppDirectory* la carpeta del proyecto (donde está `.env`). Alternativa: Programador de
tareas, "Al iniciar el sistema".

### Respaldos (obligatorio)

Programa diario: `pg_dump -Fc -U presente presente > respaldos\presente_AAAAMMDD.dump`, copia
fuera del equipo y conserva **mínimo 5 años**. Prueba la restauración cada trimestre.

## Integraciones

Ver [docs/integraciones/teams.md](docs/integraciones/teams.md): app de Entra ID con
`Schedule.Read.All`, flujo de Teams Workflows para avisos y formatos de archivos de relojes.

## Migrar a una base más grande

```powershell
pip install -e ".[mssql]"   # o ".[mysql]"
# cambia PRESENTE_DATABASE_URL en .env y ejecuta:
presente migrar
```

## Desarrollo

Lee [AGENTS.md](AGENTS.md). Resumen:

```bash
pip install -e ".[dev]"
ruff check src tests migrations
python -m pytest -q
```

Documentación del proyecto: [PROYECTO](docs/PROYECTO.md) · [ARQUITECTURA](docs/ARQUITECTURA.md)
· [ESTADO](docs/ESTADO.md) · [decisiones](docs/decisiones/).

## Aviso legal

Las reglas se basan en la reforma a la LFT publicada en el DOF el 1 de mayo de 2026. Las
disposiciones generales de la STPS pueden ajustar detalles; valida la configuración con tu
área legal antes de usar Presente en producción.
