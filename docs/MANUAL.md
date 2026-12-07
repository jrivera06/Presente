---
title: "Manual de Presente"
subtitle: "Registro electrónico de jornada laboral · versión 0.3.0"
date: "Diciembre 2026"
lang: es-MX
---

# 1. Qué es Presente

Presente es el sistema que registra el inicio y fin de la jornada de cada persona trabajadora,
como exige el artículo 132 fracción XXXIV de la Ley Federal del Trabajo a partir del 1 de enero
de 2027.

Lo que hace:

- **Recibe checadas** de Teams Turnos y de relojes checadores (archivos que se cargan).
- **Calcula** horas trabajadas, ordinarias y extra según la ley de cada año (46 horas semanales en 2027).
- **Recuerda por Teams** cuándo checar entrada, comida y salida.
- **Controla el tiempo extra:** solo cuenta si el jefe lo autoriza, la persona lo acepta y está dentro de los topes legales.
- **Genera resúmenes** semanales y quincenales que firman en línea la persona y su jefe.
- **Conserva todo** al menos 5 años, con una bitácora que detecta cualquier alteración.

El objetivo no es vigilar: es que ambas partes tengan certeza de las horas trabajadas y que se
respete el tiempo personal de cada quien.

# 2. Conceptos básicos

| Término | Significado |
|---|---|
| Checada | Registro de entrada, salida a comer, regreso de comer o salida. Nunca se modifica ni se borra. |
| Jornada | Horario pactado: días laborables, hora de entrada y salida, y comida. |
| Vigencia | Fecha a partir de la cual una persona tiene cierta jornada. Cambiar la jornada no altera semanas anteriores. |
| Enmienda | Checada que se registra después (por ejemplo, olvidó checar salida). La aprueba su jefe y queda marcada en el kardex. |
| Tiempo extra autorizado | Tiempo después de la jornada que el jefe autorizó y la persona aceptó. Es el único que se reconoce y paga como extra. |
| Tiempo sin autorizar | Tiempo fuera de jornada sin autorización. No se borra: se marca para aclararlo (autorizándolo o con una enmienda). |
| Horas dobles y triples | Las primeras horas extra de la semana se pagan dobles; las siguientes, triples, hasta el tope legal. |
| Resumen | Hoja semanal o quincenal con las horas de la persona. Primero firma la persona y luego su jefe (o RH). |
| Inconformidad | Cuando la persona no está de acuerdo con su resumen y escribe el motivo. |

# 3. Roles: quién hace qué

| Rol | Qué puede hacer |
|---|---|
| Persona trabajadora | Ve su jornada, firma sus resúmenes y registra enmiendas. |
| Supervisor | Lo mismo que la persona, y además aprueba enmiendas y tiempo extra de su equipo y firma sus resúmenes como patrón. |
| Recursos Humanos (cuenta `RH`) | Administra personas, jornadas, reportes y firmas pendientes. No tiene jornada ni checa. Aprueba **solo cuando el jefe no está**: personas sin jefe, jefe dado de baja o jefe ausente. |
| Sistemas (cuenta `SIS`) | Administra la parte técnica: respaldos, restauraciones, estado del sistema y contraseñas de todas las cuentas (RH, jefes y empleados). No aprueba horas ni ve reportes de asistencia. |

Reglas que el sistema aplica siempre:

- Nadie aprueba ni firma como patrón lo suyo.
- No se permiten cadenas circulares (A es jefe de B y B es jefe de A).
- Si el jefe se va de vacaciones, RH lo marca como ausente y mientras tanto RH aprueba por él.
- **Segregación de funciones:** RH no restaura respaldos ni toca la cuenta de Sistemas, y Sistemas no aprueba ni ve reportes. Así ninguna persona puede, sola, alterar horas y además borrar el rastro.

# 4. Instalación en Windows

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
   (`PRESENTE_RH_EMAIL` y `PRESENTE_SIS_EMAIL`); usa buzones exclusivos, que no tenga ninguna persona.

# 5. Uso diario

## 5.1 Abrir una ventana para trabajar con Presente

Cada vez que abras PowerShell para usar Presente:

```powershell
cd C:\PRESENTE
.\.venv\Scripts\activate
```

| Línea | Qué hace |
|---|---|
| `cd C:\PRESENTE` | Se cambia a la carpeta del programa. Ahí está el archivo `.env` con la configuración. |
| `.\.venv\Scripts\activate` | Activa el entorno de Python de Presente. Sabrás que está activo porque el renglón empieza con `(.venv)`. Sin esto, PowerShell no reconoce el comando `presente`. |

## 5.2 Arrancar y detener

```powershell
presente servir
```

Arranca el portal web y las tareas automáticas (recordatorios, sincronización con Turnos y
resúmenes). Muestra la dirección, por ejemplo `http://localhost:8090`. Mientras la ventana esté
abierta, Presente está funcionando. Para detenerlo, presiona `Ctrl+C`.

En un servidor conviene instalarlo como servicio de Windows para que arranque solo (ver
sección 13).

## 5.3 Revisar que todo esté bien

```powershell
presente diagnostico
```

Revisa la configuración, la conexión a la base de datos, las tablas, la cuenta de RH, el puerto y
quién no tiene jefe disponible. No muestra contraseñas. Todo debe salir en **[OK]**.

# 6. Actualizar a una versión nueva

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

# 7. Configuración inicial (Recursos Humanos)

Orden recomendado. Todo se hace desde el portal en `/rh` o con comandos.

1. **Crear las jornadas** (Jornadas → Nueva jornada): nombre, días, entrada, salida y comida.
   Si la persona no puede salir a comer, marca que la comida cuenta como trabajada (art. 64).
   El sistema avisa si la jornada rebasa el máximo legal semanal.
2. **Dar de alta a los supervisores** (Empleados → Alta), con rol *Supervisor*.
3. **Dar de alta a las personas**, con su jefe directo, su jornada y la fecha "vigente desde".
   - El **número de empleado** debe ser el mismo que usa el reloj checador.
   - El **ID de Entra** es necesario para leer sus checadas de Teams Turnos.
4. **Asignar contraseña** del portal a cada persona desde su ficha.
5. **Revisar** en Inicio que nadie quede "sin jefe" por error.

# 8. Portal de la persona trabajadora

En `http://localhost:8090` (o la dirección del servidor), con su correo y contraseña:

- **Mi jornada:** horas de la semana día por día, tiempo extra autorizado y observaciones (por ejemplo, "Entrada sin salida").
- **Resúmenes para firmar:** botón *Firmar de conformidad* o *No estoy de acuerdo*. Para estar en desacuerdo es obligatorio escribir el motivo.
- **Registrar una checada olvidada:** tipo, fecha, hora y motivo. Se envía a su jefe para que la apruebe.
- **Mi contraseña:** cambiarla cuando quiera (pide la actual). Si RH o Sistemas le asignaron una contraseña, el portal le pide cambiarla antes de continuar.

# 9. Portal del supervisor

Además de lo anterior, en **Mi equipo**:

- **Enmiendas por resolver:** aprobar o rechazar.
- **Tiempo extra:** autorizarlo indicando persona, día, minutos y motivo. Hay que marcar que la persona aceptó, porque el tiempo extra es voluntario. El sistema no permite pasar de los topes legales; de inicio, solo autoriza hasta el tope de horas dobles.
- **Resúmenes por firmar (patrón):** firmar después de que la persona firmó.

# 10. Portal de Recursos Humanos (`/rh`)

| Sección | Qué hace |
|---|---|
| Inicio | Personas activas, resúmenes que esperan firma de la persona o del jefe, inconformidades, solicitudes por aprobar y personas que atiende RH. |
| Empleados | Alta, edición, jefe directo, ID de Entra, contraseña, ausencia del jefe, baja y reactivación. A nadie se le borra: la información se conserva al menos 5 años. |
| Jornadas | Alta y edición. Una jornada ya asignada no se edita: se **duplica**, se ajusta la copia y se asigna con fecha de vigencia. |
| Asignar jornada | En la ficha de la persona, con fecha "a partir del". No se puede asignar dentro de un periodo ya firmado por ambas partes. |
| Horas extra | Por periodo y, si quieres, por equipo: ordinarias, dobles, triples, lo que rebasa el tope legal y el tiempo sin autorizar. |
| Kardex | Asistencia día por día de una persona: horario, checadas (`*` = enmienda), horas, extra, observaciones, enmiendas y estado de firmas. |
| Firmas pendientes | Quién debe firmar (persona o jefe/RH), desde hace cuántos días, e inconformidades. Botón para generar resúmenes a mano. |

Los reportes tienen **Descargar CSV (Excel)** e **Imprimir / PDF** (desde el navegador, *Guardar como PDF*).

**Aprobaciones:** RH ve en *Aprobaciones* solo a las personas que le tocan (sin jefe disponible).

**Ausencia de un jefe:** en la ficha del supervisor, *Ausente hasta* una fecha. Mientras dure, RH
aprueba y firma por su equipo. *Terminar ausencia* lo regresa a la normalidad.

# 11. Portal de Sistemas (`/sistemas`)

Entra con la cuenta `SIS`.

| Sección | Qué hace |
|---|---|
| Estado | Versión, esquema de la base, bitácora íntegra, herramientas de respaldo encontradas, último respaldo, espacio libre y si el respaldo automático está activo. |
| Respaldos | **Generar respaldo ahora**, **Verificar** (huella SHA-256 y que el archivo se pueda leer), **Descargar** y **Restaurar**. Abajo, la bitácora de respaldos y restauraciones. |
| Cuentas y contraseñas | Todas las cuentas (RH, jefes, empleados). **Generar temporal** crea una contraseña que se muestra una sola vez; **Asignar** permite escribirla. En ambos casos la persona debe cambiarla al entrar. |

**Restaurar un respaldo** (con cuidado):

1. En *Respaldos*, abre *Restaurar…* en el archivo deseado.
2. Escribe el motivo y la palabra **RESTAURAR**.
3. Presente verifica el archivo, **saca antes un respaldo de seguridad** del estado actual, se pone en
   mantenimiento (las demás personas ven "en mantenimiento") y restaura todo en una sola operación: si
   algo falla, la base queda como estaba.
4. Al terminar, todas las personas deben volver a iniciar sesión. Lo registrado después del respaldo
   se pierde de la base, pero queda en el respaldo de seguridad.

Solo se pueden restaurar archivos que estén en la carpeta de respaldos; para restaurar uno guardado
en otro lugar, cópialo primero a esa carpeta (junto con su archivo `.sha256`).

# 12. Checadas y recordatorios

## 12.1 Fuentes de checadas

- **Teams Turnos:** con `presente servir` se sincroniza cada 10 minutos. Para leer Turnos hay que registrar una aplicación en Entra ID con el permiso `Schedule.Read.All`; los pasos están en `docs/integraciones/teams.md`. Para probarlo a mano: `presente sincronizar-turnos`.
- **Relojes checadores:** se cargan sus archivos:

  ```powershell
  presente importar C:\ruta\checadas.csv
  presente importar C:\ruta\attlog.dat --formato zkteco
  ```

  El **CSV** debe tener las columnas `empleado`, `fecha_hora` (por ejemplo `2027-01-04 09:01`) y, opcionalmente, `tipo` (E = entrada, S = salida, C = sale a comer, R = regresa). Si no trae el tipo, Presente alterna entrada y salida por persona y día. Un mismo archivo importado dos veces no duplica nada.

## 12.2 Recordatorios (ejemplo con jornada de 9:00 a 18:00)

| Hora | Si... | Aviso |
|---|---|---|
| 9:15 | No hay entrada | A la persona: que registre su entrada. |
| 14:00 | No checó salida a comer | A la persona: hora de comida. |
| 18:00 | No checó salida | A la persona: su jornada terminó. |
| 18:15 | Sigue sin salida y sin tiempo extra autorizado | Al jefe (o a RH si el jefe no está) y a la persona. |

Cada aviso se envía una sola vez al día. Mientras no se configure Teams Workflows
(`docs/integraciones/teams.md`), los avisos solo se escriben en la ventana de Presente.

# 13. Respaldos y conservación

- La ley y la política de la empresa exigen conservar los registros **al menos 5 años**. Presente nunca borra checadas, personas ni respaldos.
- **Respaldo automático diario** a la hora de `PRESENTE_BACKUP_HOUR` (02:30 por defecto) mientras Presente esté corriendo. También se respalda antes de cada `presente migrar` y antes de cada restauración.
- Los respaldos quedan en la carpeta `respaldos` con su huella `.sha256`. **Cópiala a otro equipo o almacenamiento** (un recurso compartido con respaldo, por ejemplo): un respaldo en el mismo disco no protege si el disco falla.
- Los respaldos contienen datos personales: restringe el acceso a esa carpeta.
- Prueba restaurar un respaldo cada trimestre, de preferencia en un equipo de pruebas.
- Si Presente no encuentra `pg_dump`, define `PRESENTE_PG_BIN_DIR` con la carpeta `bin` de la misma versión de tu servidor PostgreSQL.
- `presente verificar-bitacora` comprueba que nadie haya alterado el historial.
- Para que Presente arranque solo en un servidor, instálalo como servicio con NSSM: `nssm install Presente "C:\PRESENTE\.venv\Scripts\presente.exe" servir`, con *AppDirectory* = `C:\PRESENTE`.

# 14. Reglas legales que aplica

| Año | Jornada semanal | Extra dobles | Extra triples | Extra máx. por día | Días con extra | Tope diario total |
|---|---|---|---|---|---|---|
| 2026 | 48 h | 9 h | sin tope | 3 h | 3 | — |
| 2027 | 46 h | 9 h | 4 h | 4 h | 4 | 12 h |
| 2028 | 44 h | 10 h | 4 h | 4 h | 4 | 12 h |
| 2029 | 42 h | 11 h | 4 h | 4 h | 4 | 12 h |
| 2030 | 40 h | 12 h | 4 h | 4 h | 4 | 12 h |

Fuente: reforma a la LFT publicada en el DOF el 1 de mayo de 2026. Los valores están en
`src/presente/rules/politicas/mx_lft.yaml` y se ajustan sin programar. Pendiente: validarlos con el
área legal y con las disposiciones que publique la STPS.

# 15. Referencia de comandos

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
| `importar` | Carga un archivo de reloj (`--formato csv` o `zkteco`). | `presente importar checadas.csv` |
| `sincronizar-turnos` | Descarga ahora las checadas de Teams Turnos. | `presente sincronizar-turnos` |
| `generar-resumenes` | Genera los resúmenes (`--periodo week` o `fortnight`) del periodo que incluye `--fecha`. | `presente generar-resumenes --periodo fortnight --fecha 2027-01-10` |
| `calcular` | Muestra el cálculo de una persona entre dos fechas (formato técnico). | `presente calcular E001 2027-01-04 2027-01-10` |
| `verificar-bitacora` | Comprueba que el historial no haya sido alterado. | `presente verificar-bitacora` |

# 16. Solución de problemas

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

# 17. Archivos importantes

| Archivo o carpeta | Qué es |
|---|---|
| `.env` | Configuración: base de datos, llave, puerto, correos de RH y Sistemas, respaldos y datos de Teams. Contiene contraseñas: no se comparte ni se sube a GitHub. |
| `.env.vN.bak` | Copias del `.env` antes de cada cambio. |
| `respaldos\` | Respaldos de la base (`.dump`), su huella (`.sha256`) y `bitacora_respaldos.log` (quién respaldó, descargó o restauró). |
| `_respaldos\vX.Y.Z\` | Copia de los archivos del programa antes de cada actualización. |
| `docs\MANUAL.md` | Este manual (también en Word: `docs\Manual_Presente.docx`). |
| `docs\integraciones\teams.md` | Pasos para conectar Teams Turnos y los avisos. |
| `CHANGELOG.md` | Qué cambió en cada versión. |
