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

## Funciones (v0.1)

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
git clone https://github.com/jrivera06/Presente.git
cd Presente
.\scripts\windows\instalar.ps1          # crea .venv, instala y prepara .env
```

Crea la base de datos (pgAdmin o `psql`):

```sql
CREATE USER presente PASSWORD 'una-clave-fuerte';
CREATE DATABASE presente OWNER presente;
```

Edita `.env` (copiado de `.env.example`) y luego:

```powershell
.\.venv\Scripts\activate
presente migrar
presente crear-jornada Oficina --inicio 09:00 --fin 18:00 --comida 14:00
presente crear-empleado S001 "Nombre Supervisor" supervisor@empresa.com --jornada Oficina --rol supervisor --con-contrasena
presente crear-empleado E001 "Nombre Persona" persona@empresa.com --jornada Oficina --supervisor supervisor@empresa.com --entra-id <objectId> --con-contrasena
presente importar ejemplos\checadas_ejemplo.csv
presente servir                          # http://localhost:8000
```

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
