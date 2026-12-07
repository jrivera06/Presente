---
title: "Presente — Guía de administración técnica"
subtitle: "Instalación, actualización, comandos y respaldos · versión 0.4.0"
date: "Diciembre 2026"
lang: es-MX
---

> **Uso interno de Sistemas.** Esta guía describe comandos que se ejecutan en el servidor donde
> corre Presente. Quien tiene acceso a ese servidor y al archivo `.env` puede administrar todo el
> sistema (incluidas las contraseñas de RH y Sistemas), por lo que el acceso al servidor debe
> limitarse al personal de Sistemas. El manual para usuarios es `docs/MANUAL.md`.

# 1. Instalación en Windows

Se hace una sola vez por equipo.

1. **Instalar los programas base.** En PowerShell:

   ```powershell
   winget install Python.Python.3.12
   winget install PostgreSQL.PostgreSQL.16
   winget install Git.Git
   ```

   Anota en un lugar seguro la contraseña del usuario `postgres` que pide el instalador de PostgreSQL.

2. **Descargar Presente:**

   ```powershell
   git clone https://github.com/jrivera06/Presente.git C:\PRESENTE
   cd C:\PRESENTE
   ```

3. **Ejecutar el instalador:**

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\windows\instalar.ps1
   ```

   El instalador hace lo siguiente:

   - crea el entorno de Python (`.venv`) e instala lo necesario;
   - crea el archivo de configuración `.env` con una llave aleatoria, que solo tu usuario puede leer;
   - detecta los PostgreSQL instalados y su puerto (si hay varios, pregunta cuál usar);
   - si respondes S, crea el usuario y la base `presente` con una contraseña aleatoria (solo pide la contraseña de `postgres`);
   - busca un puerto web libre (8090 o el siguiente);
   - crea las tablas y la cuenta de Recursos Humanos, y al final ejecuta un diagnóstico.

4. **Darles contraseña a las cuentas de sistema:**

   ```powershell
   .\.venv\Scripts\activate
   presente cambiar-contrasena RH
   presente cambiar-contrasena SIS
   ```

   `RH` es la cuenta de Recursos Humanos y `SIS` la de Sistemas. Sus correos se definen en `.env`
   (`PRESENTE_RH_EMAIL` y `PRESENTE_SIS_EMAIL`) antes del primer `presente migrar`; usa buzones
   exclusivos, que no tenga ninguna persona. Después se pueden cambiar desde el portal de Sistemas
   (*Cuentas y contraseñas → Cambiar correo*).

5. **Correos de las personas:** usa el correo corporativo de Microsoft 365 de cada persona (su UPN).
   Para preparar la carga masiva puedes exportarlos de Entra ID, por ejemplo:

   ```powershell
   Connect-MgGraph -Scopes User.Read.All
   Get-MgUser -All -Property employeeId,displayName,userPrincipalName,id |
     Select-Object employeeId,displayName,userPrincipalName,id |
     Export-Csv usuarios_entra.csv -NoTypeInformation -Encoding UTF8
   ```

   Copia esas columnas a la plantilla (`numero_empleado`, `nombre`, `correo`, `id_entra`).

# 2. Uso diario

## 2.1 Abrir una ventana para trabajar con Presente

Cada vez que abras PowerShell para usar Presente:

```powershell
cd C:\PRESENTE
.\.venv\Scripts\activate
```

| Línea | Qué hace |
|---|---|
| `cd C:\PRESENTE` | Se cambia a la carpeta del programa. Ahí está el archivo `.env` con la configuración. |
| `.\.venv\Scripts\activate` | Activa el entorno de Python de Presente. Sabrás que está activo porque el renglón empieza con `(.venv)`. Sin esto, PowerShell no reconoce el comando `presente`. |

## 2.2 Arrancar y detener

```powershell
presente servir
```

Arranca el portal web y las tareas automáticas (recordatorios, sincronización con Turnos y
resúmenes). Muestra la dirección, por ejemplo `http://localhost:8090`. Mientras la ventana esté
abierta, Presente está funcionando. Para detenerlo, presiona `Ctrl+C`.

En un servidor conviene instalarlo como servicio de Windows para que arranque solo (ver
sección 4).

## 2.3 Revisar que todo esté bien

```powershell
presente diagnostico
```

Revisa la configuración, la conexión a la base de datos, las tablas, la cuenta de RH, el puerto y
quién no tiene jefe disponible. No muestra contraseñas. Todo debe salir en **[OK]**.

# 3. Actualizar a una versión nueva

Cuando haya una versión nueva en GitHub:

1. **Detén Presente** (`Ctrl+C` en la ventana donde corre `presente servir`). Si no lo detienes,
   Windows no deja reemplazar el programa.

2. **Respalda la base de datos:**

   ```powershell
   cd C:\PRESENTE
   .\.venv\Scripts\activate
   presente respaldar --motivo antes_de_actualizar
   ```

   Copia toda la base a un archivo en la carpeta `respaldos`, con su huella SHA-256. Con él se puede
   regresar si algo sale mal. (Desde la versión 0.3.0, `presente migrar` también saca un respaldo
   automático antes de cambiar la base; este paso es una precaución adicional.)

3. **Actualiza.** Ejecuta las líneas **una por una**, presionando Enter después de cada una:

   ```powershell
   git pull
   ```
   ```powershell
   pip install -e ".[dev]"
   ```
   ```powershell
   python -m pytest -q
   ```
   ```powershell
   presente migrar
   ```
   ```powershell
   presente servir
   ```

   | Línea | Qué hace |
   |---|---|
   | `git pull` | Baja de GitHub el código más reciente. No toca `.env`, la base de datos ni los respaldos. |
   | `pip install -e ".[dev]"` | Instala o actualiza las librerías que la versión nueva necesite. |
   | `python -m pytest -q` | Corre las pruebas automáticas. Deben pasar todas (por ejemplo **57 passed**). No toca tu base real. |
   | `presente migrar` | Actualiza la estructura de la base de datos. No borra datos. |
   | `presente servir` | Vuelve a arrancar Presente. |

4. **Si algo sale mal**, se regresa a la versión anterior:

   - Código: `git checkout <versión anterior>` (el número aparece en `CHANGELOG.md` o en GitHub).
   - Base de datos: `presente restaurar <archivo> --motivo "..."` con el respaldo del paso 2 (o desde el portal de Sistemas).
   - En la carpeta `_respaldos\` se guarda una copia de los archivos que cambió cada actualización.

# 4. Respaldos y conservación

- La ley y la política de la empresa exigen conservar los registros **al menos 5 años**. Presente nunca borra checadas, personas ni respaldos.
- **Respaldo automático diario** a la hora de `PRESENTE_BACKUP_HOUR` (02:30 por defecto) mientras Presente esté corriendo. También se respalda antes de cada `presente migrar` y antes de cada restauración.
- Los respaldos quedan en la carpeta `respaldos` con su huella `.sha256`. **Cópiala a otro equipo o almacenamiento** (un recurso compartido con respaldo, por ejemplo): un respaldo en el mismo disco no protege si el disco falla.
- Los respaldos contienen datos personales: restringe el acceso a esa carpeta.
- Prueba restaurar un respaldo cada trimestre, de preferencia en un equipo de pruebas.
- Si Presente no encuentra `pg_dump`, define `PRESENTE_PG_BIN_DIR` con la carpeta `bin` de la misma versión de tu servidor PostgreSQL.
- `presente verificar-bitacora` comprueba que nadie haya alterado el historial.
- Para que Presente arranque solo en un servidor, instálalo como servicio con NSSM: `nssm install Presente "C:\PRESENTE\.venv\Scripts\presente.exe" servir`, con *AppDirectory* = `C:\PRESENTE`.

# 5. Referencia de comandos

Todos se ejecutan en `C:\PRESENTE` con el entorno activado (`(.venv)`). `presente --help` y
`presente <comando> --help` muestran la ayuda.

| Comando | Qué hace | Ejemplo |
|---|---|---|
| `version` | Muestra la versión instalada. | `presente version` |
| `diagnostico` | Revisa configuración, base, RH, puerto y personas sin jefe. | `presente diagnostico` |
| `migrar` | Crea o actualiza las tablas y las cuentas RH y SIS. Si la base ya tiene datos y hay cambios, antes saca un respaldo (`--sin-respaldo` lo omite). | `presente migrar` |
| `servir` | Arranca portal y tareas automáticas. | `presente servir` |
| `crear-jornada` | Crea una jornada. Opciones: `--inicio`, `--fin`, `--comida` (vacío = sin comida), `--minutos-comida`, `--dias` (0 = lunes … 6 = domingo), `--comida-pagada`. | `presente crear-jornada Oficina --inicio 09:00 --fin 18:00 --comida 14:00` |
| `crear-empleado` | Da de alta a una persona. Opciones: `--jornada`, `--desde`, `--supervisor` (correo), `--rol` (employee, supervisor, admin), `--entra-id`, `--con-contrasena`, `--mostrar`. | `presente crear-empleado E001 "Ana López" ana@empresa.com --jornada Oficina --supervisor jefe@empresa.com --con-contrasena` |
| `asignar-jornada` | Cambia la jornada a partir de una fecha (`--desde`). | `presente asignar-jornada E001 Matutina --desde 2027-02-01` |
| `asignar-supervisor` | Asigna o cambia el jefe. | `presente asignar-supervisor E001 jefe@empresa.com` |
| `ausencia` | Marca al jefe como ausente hasta una fecha (`--hasta`) o termina la ausencia (`--quitar`). | `presente ausencia S001 --hasta 2027-01-15` |
| `cambiar-contrasena` | Asigna la contraseña del portal de cualquier cuenta (mínimo 12). `--mostrar` deja ver lo que escribes; `--forzar-cambio` obliga a cambiarla al entrar. Es el acceso de emergencia de Sistemas. | `presente cambiar-contrasena SIS` |
| `respaldar` | Saca un respaldo de la base (PostgreSQL) a la carpeta de respaldos. | `presente respaldar --motivo cierre_quincena` |
| `respaldos` | Lista los respaldos disponibles. | `presente respaldos` |
| `verificar-respaldo` | Comprueba la huella SHA-256 y que el archivo se pueda leer. | `presente verificar-respaldo presente_20270104_023000_automatico.dump` |
| `restaurar` | Restaura un respaldo; antes saca uno de seguridad. Pide escribir RESTAURAR. | `presente restaurar presente_20270104_023000_automatico.dump --motivo "error en carga"` |
| `listar-empleados` | Lista personas con rol, jornada, jefe y acceso. | `presente listar-empleados` |
| `importar-empleados` | Carga masiva de personas desde Excel o CSV (misma plantilla que el portal). Sin `--aplicar` solo revisa. | `presente importar-empleados personal.xlsx --aplicar` |
| `importar` | Carga un archivo de reloj (`--formato csv` o `zkteco`). | `presente importar checadas.csv` |
| `sincronizar-turnos` | Descarga ahora las checadas de Teams Turnos. | `presente sincronizar-turnos` |
| `generar-resumenes` | Genera los resúmenes (`--periodo week` o `fortnight`) del periodo que incluye `--fecha`. | `presente generar-resumenes --periodo fortnight --fecha 2027-01-10` |
| `calcular` | Muestra el cálculo de una persona entre dos fechas (formato técnico). | `presente calcular E001 2027-01-04 2027-01-10` |
| `verificar-bitacora` | Comprueba que el historial no haya sido alterado. | `presente verificar-bitacora` |

# 6. Solución de problemas

| Síntoma | Qué hacer |
|---|---|
| `presente` no se reconoce | Estás en otra carpeta o sin activar el entorno: `cd C:\PRESENTE` y `.\.venv\Scripts\activate`. |
| `la autentificación password falló para el usuario «presente»` | La contraseña o el puerto de la base en `.env` no coinciden. Ejecuta `presente diagnostico`. Si dice "contraseña de 7 caracteres", sigue el valor `CAMBIAR`. Vuelve a correr el instalador y responde S para reparar. |
| Hay dos PostgreSQL (por ejemplo 16 y 17) | Cada uno usa un puerto distinto (5432, 5433). En `.env` debe ir el del servidor donde está la base `presente`. |
| `El puerto ... ya está en uso` | Otra aplicación usa ese puerto. Cambia `PRESENTE_PORT` y `PRESENTE_BASE_URL` en `.env` o vuelve a correr el instalador. |
| `[WinError 32] ... está siendo utilizado por otro proceso` al actualizar | Presente sigue corriendo. Detenlo con `Ctrl+C` (o `Get-Process presente \| Stop-Process`) y repite `pip install -e ".[dev]"`. |
| `unrecognized arguments` o comandos que fallan raro | Se pegaron dos comandos en una línea. Pega cada comando por separado. |
| La contraseña "no tiene 12 caracteres" aunque la pegaste | En PowerShell, Ctrl+V a veces no pega en campos ocultos. Usa clic derecho o `--mostrar`. |
| No puedo cambiar la jornada de alguien desde cierta fecha | Ese periodo ya está firmado por ambas partes. Asígnala a partir del día siguiente al último periodo firmado. |
| No puedo editar una jornada | Ya está asignada. Duplícala, ajusta la copia y asígnala con fecha de vigencia. |
| RH no puede aprobar algo | La persona tiene jefe disponible: lo aprueba su jefe. RH solo aprueba si no hay jefe, si está dado de baja o si está marcado como ausente. |
| "No se encontró pg_dump" o "el servidor es PostgreSQL X y solo se encontró…" | Define `PRESENTE_PG_BIN_DIR` en `.env` con la carpeta `bin` de la misma versión del servidor (por ejemplo `C:\Program Files\PostgreSQL\16\bin`). |
| El portal pide cambiar la contraseña | Fue asignada por RH o Sistemas. Escribe la actual (la temporal) y una nueva de al menos 12 caracteres. |
| El portal dice "en mantenimiento" | Se está restaurando un respaldo. Espera unos minutos. |
| Olvidé la contraseña de RH o de Sistemas | En el servidor: `presente cambiar-contrasena RH` (o `SIS`) con `--mostrar`. Sistemas también puede cambiar la de RH desde su portal. |

# 7. Archivos importantes

| Archivo o carpeta | Qué es |
|---|---|
| `.env` | Configuración: base de datos, llave, puerto, correos de RH y Sistemas, respaldos y datos de Teams. Contiene contraseñas: no se comparte ni se sube a GitHub. |
| `.env.vN.bak` | Copias del `.env` antes de cada cambio. |
| `respaldos\` | Respaldos de la base (`.dump`), su huella (`.sha256`) y `bitacora_respaldos.log` (quién respaldó, descargó o restauró). |
| `_respaldos\vX.Y.Z\` | Copia de los archivos del programa antes de cada actualización. |
| `docs\MANUAL.md` | Manual de usuario del portal (también en Word: `docs\Manual_Presente.docx`). |
| `docs\ADMINISTRACION.md` | Esta guía técnica (uso interno de Sistemas). |
| `docs\integraciones\teams.md` | Pasos para conectar Teams Turnos y los avisos. |
| `CHANGELOG.md` | Qué cambió en cada versión. |

# 8. Datos de prueba

Para probar Presente con datos ficticios (12 personas, 2 meses de checadas, un supervisor de
vacaciones y pendientes para Recursos Humanos), en una base **que no sea la de producción**:

```powershell
cd C:\PRESENTE
.\.venv\Scripts\activate
python scripts\datos_prueba.py
```

- Pide escribir SI, saca antes un respaldo (`antes_datos_prueba`) y se niega a correr dos veces.
- Al final muestra las cuentas (contraseña común `PruebaPresente-2026`) y los pendientes de RH.
- Para quitar los datos de prueba, restaura el respaldo `antes_datos_prueba` desde el portal de
  Sistemas o con `presente restaurar`.
- Qué revisar con cada perfil: `docs/GUIA_PRUEBAS.md` (también en Word).

