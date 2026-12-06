# Ficha del proyecto — Presente

| Campo | Valor |
|---|---|
| Nombre | **Presente** |
| Responsable | Javier — Microinformática, Grupo CENCOR |
| Repositorio | github.com/jrivera06/Presente |
| Lenguaje | Python 3.12+ (decidido por el responsable; ver ADR 0001) |
| Desarrollo | Claude Code, siguiendo AGENTS.md |
| Versión actual | 0.1.0 (MVP) |
| Fecha | diciembre 2026 |

## 1. Problema

A partir del **1 de enero de 2027** el patrón debe llevar un **registro electrónico** del inicio y
fin de la jornada de cada persona trabajadora y entregarlo cuando la autoridad laboral lo pida
(LFT art. 132 fr. XXXIV; la STPS define alcance, lineamientos y excepciones). Incumplir se
sanciona con **250 a 5,000 UMA** (art. 994 fr. IV Bis). Además, la jornada ordinaria baja a
**46 h semanales en 2027** (camino a 40 h en 2030) y cambian los topes de tiempo extra.

Hoy las checadas están dispersas (relojes de distintas marcas, Teams Turnos) y no hay un
mecanismo para que trabajador y patrón **estén de acuerdo** con las horas laboradas ni para
controlar el tiempo extra antes de que ocurra.

## 2. Objetivo

Un **motor central** que:
1. Reciba checadas de cualquier fuente (en esta versión: **Teams Turnos** y archivos **batch** de
   relojes checadores).
2. Calcule horas ordinarias y extraordinarias según la política legal vigente del año.
3. Recuerde por Teams a cada persona cuándo checar y cuándo termina su jornada.
4. Obligue a que el tiempo extra sea **autorizado** por el patrón y **aceptado** por la persona,
   dentro de los topes legales, evitando pagos excesivos.
5. Produzca resúmenes **semanales** y **quincenales** firmados electrónicamente por ambas partes.
6. Conserve todo al menos **5 años** con evidencia de integridad.

**Cultura laboral:** el sistema existe para proteger el tiempo de las personas y dar certeza a
ambas partes, no para vigilar. Los mensajes son amables, explican el porqué y la persona siempre
puede ver y aclarar su información.

## 3. Alcance

### Incluido en v0.1 (standalone en un equipo Windows)
- Ingesta batch: CSV genérico configurable y archivo `attlog.dat` de relojes ZKTeco/compatibles.
- Ingesta de **Teams Turnos (Shifts)**: tarjetas de tiempo vía Microsoft Graph cada 10 min.
- Importación idempotente (no duplica checadas ni archivos).
- Jornadas configurables (días, entrada, salida, comida; comida pagada o no — art. 64).
- Motor de reglas con política por año en YAML (2026–2030).
- Recordatorios por Teams: entrada (inicio + 15 min), comida, salida, y aviso al supervisor
  si la persona sigue sin checar salida y no tiene tiempo extra autorizado.
- Enmiendas (checadas extemporáneas) con aprobación electrónica del supervisor.
- Autorización de tiempo extra con validación de topes legales y aceptación de la persona.
- Resúmenes semanales y quincenales con firma de la persona y del patrón; versiones si cambian.
- Bitácora de auditoría inmutable con hashes encadenados.
- Portal web básico (persona trabajadora y supervisor) y línea de comandos.
- PostgreSQL gratuito; diseño portable a MySQL o SQL Server.

### Fuera de alcance en v0.1 (siguientes versiones)
- Inicio de sesión con Entra ID (SSO) — en v0.1 hay cuentas locales con contraseña.
- Bot de Teams propio (Bot Framework) — en v0.1 los avisos van por Teams Workflows.
- Conexión en línea con relojes (SDK/push); en v0.1 se cargan archivos exportados.
- Reportes PDF para la autoridad y exportación a nómina.
- Despliegue en Azure/AWS (el diseño lo permite; ver ADR 0006).
- Regla de menores de edad (prohibición de tiempo extra) y días de descanso/festivos.

## 4. Requisitos funcionales

| ID | Requisito |
|---|---|
| RF-01 | Importar checadas batch desde archivos de relojes (CSV y ZKTeco) sin duplicar. |
| RF-02 | Sincronizar tarjetas de tiempo de Teams Turnos (entrada, salida, descansos). |
| RF-03 | Definir jornadas y asignarlas a cada persona; asignar supervisor (representante del patrón). |
| RF-04 | Calcular por día y semana: horas trabajadas, ordinarias, extra dobles, extra triples, excedente no autorizado y observaciones (p. ej. entrada sin salida). |
| RF-05 | Recordar por Teams: 09:15 entrada, 14:00 comida, 18:00 salida (jornada 9–18 de ejemplo). |
| RF-06 | Si a la salida + 15 min no hay checada de salida ni tiempo extra autorizado, avisar al supervisor y a la persona. |
| RF-07 | Sin autorización aprobada no se reconoce tiempo extra; el excedente queda marcado para aclararse. |
| RF-08 | El supervisor solo puede autorizar tiempo extra dentro de los topes legales del año; por defecto solo hasta el tope de horas dobles. |
| RF-09 | La persona puede registrar una enmienda (checada olvidada) con motivo; el supervisor la aprueba o rechaza electrónicamente. |
| RF-10 | Cada semana se genera un resumen; la persona firma de conformidad o manifiesta inconformidad con motivo; después firma el patrón. |
| RF-11 | Cada quincena (1–15 y 16–fin de mes) se genera y firma un resumen igual. |
| RF-12 | Si cambian los datos de un periodo ya generado se crea una versión nueva; la anterior se conserva. |
| RF-13 | Exportar o consultar la información a solicitud de la autoridad (v0.1: comando `calcular` y base de datos; PDF en v0.2). |

## 5. Reglas legales (configurables por año)

| Año | Jornada ordinaria semanal | Extra dobles/semana | Extra triples/semana | Extra máx. diaria | Días con extra | Tope diario total |
|---|---|---|---|---|---|---|
| 2026 | 48 h | 9 h | sin tope explícito | 3 h | 3 | — |
| **2027** | **46 h** | **9 h** | **4 h** | **4 h** | **4** | **12 h** |
| 2028 | 44 h | 10 h | 4 h | 4 h | 4 | 12 h |
| 2029 | 42 h | 11 h | 4 h | 4 h | 4 | 12 h |
| 2030 | 40 h | 12 h | 4 h | 4 h | 4 | 12 h |

Fuente: decreto de reforma a la LFT, DOF 1-may-2026 (arts. 59, 66, 68, 132, 994 y transitorios).
Pago: dobles = 100 % adicional; triples = 200 % adicional. Las horas extra son voluntarias.
**Pendiente: validar con el área legal** y ajustar cuando la STPS publique las disposiciones
generales del registro electrónico.

## 6. Requisitos no funcionales

| ID | Requisito |
|---|---|
| RNF-01 | Corre en cualquier equipo Windows 10/11 o Windows Server con Python 3.12+. |
| RNF-02 | Base de datos PostgreSQL gratuita; migrable a MySQL o SQL Server sin cambiar código (SQLAlchemy + Alembic). |
| RNF-03 | Instalable en Azure o AWS (contenedor o VM + base administrada) sin SDKs de nube en el núcleo. |
| RNF-04 | Conservación mínima de 5 años; sin borrado de checadas; respaldos diarios (`pg_dump`). |
| RNF-05 | Integridad verificable: checadas inmutables, bitácora con hash encadenado, resúmenes con SHA-256. |
| RNF-06 | Seguridad: secretos fuera del código, contraseñas con scrypt, CSRF, cookies `SameSite=strict`, mínimo privilegio en Graph. |
| RNF-07 | Fechas guardadas en UTC; presentación en la zona horaria del centro de trabajo. |
| RNF-08 | Interfaz y mensajes en español latino, con tono respetuoso. |

## 7. Usuarios y roles

| Rol | Qué hace |
|---|---|
| Persona trabajadora | Ve su jornada, firma sus resúmenes, registra enmiendas. |
| Supervisor (representante del patrón) | Aprueba enmiendas y tiempo extra de su equipo; firma resúmenes como patrón. |
| Administrador | Carga archivos batch, configura jornadas y personas, opera el sistema. |

## 8. Integraciones

- **Microsoft Graph — Teams Turnos:** `GET /teams/{id}/schedule/timeCards`, permiso de
  aplicación `Schedule.Read.All` con consentimiento de administrador.
- **Teams Workflows (Power Automate):** recibe un POST y publica una tarjeta en el chat 1:1.
- **Relojes checadores:** archivos exportados (CSV o `attlog.dat`).

## 9. Criterios de aceptación de v0.1

- [x] Importa CSV y ZKTeco sin duplicar; rechaza filas inválidas con motivo.
- [x] Mapea tarjetas de tiempo de Turnos a entrada/salida/comida.
- [x] Clasifica dobles/triples 2027 y detecta incumplimientos (pruebas automatizadas).
- [x] Recordatorios en los horarios definidos, una sola vez por día.
- [x] Enmiendas y tiempo extra con aprobación; nadie aprueba lo propio.
- [x] Resumen semanal/quincenal con firma de ambas partes y versiones.
- [x] Bitácora detecta alteraciones.
- [x] Probado de punta a punta en PostgreSQL 16.
- [ ] Prueba piloto con un equipo real en Teams Turnos (pendiente).
- [ ] Validación legal de la política 2027 (pendiente).
