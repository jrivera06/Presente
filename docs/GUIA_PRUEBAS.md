---
title: "Presente — Guía de pruebas con datos ficticios"
subtitle: "12 personas, 2 meses de checadas · versión 0.4.1"
date: "Diciembre 2026"
lang: es-MX
---

# 1. Qué contiene la base de prueba

Todos los datos son **ficticios** (correos `@demo.presente.test`). Si la cargas la semana del 7 al
13 de diciembre de 2026, las fechas coinciden con esta guía; si la cargas después, todo se recorre
a las 9 semanas anteriores al domingo más reciente.

- **Periodo:** 05/10/2026 al 06/12/2026 (9 semanas completas).
- **Equipo A:** supervisora Mariana Torres y 5 personas. Checan en Teams Turnos.
- **Equipo B:** supervisor Roberto Salinas y 5 personas. Checan en reloj checador.
- **Roberto Salinas está de vacaciones hasta el 18/12/2026:** Recursos Humanos valida en su lugar.
  Cada una de las 5 personas de su equipo (la mitad de los empleados) le deja a RH **al menos 2 pendientes**.
- **Jornadas:** *Oficina demo* (L-V 9:00-18:00, comida 14:00) y *Matutina demo* (L-V 7:00-15:00, comida pagada).
  Carla Méndez cambia de Oficina a Matutina el **16/11/2026**.
- Unas 2,100 checadas con retardos ocasionales, salidas tarde sin autorización, checadas olvidadas
  (20 aprobadas como enmienda y 3 pendientes), 40 autorizaciones de tiempo extra y una falta
  (Hugo Paredes, 28/10/2026).
- Resúmenes semanales y quincenales: los anteriores ya están firmados por ambas partes; los
  recientes están pendientes.

# 2. Cuentas de prueba

Contraseña de todas: **PruebaPresente-2026**

| Código | Nombre | Perfil | Equipo | Correo |
|---|---|---|---|---|
| S101 | Mariana Torres | Supervisora | A | mariana.torres@demo.presente.test |
| S102 | Roberto Salinas | Supervisor (de vacaciones) | B | roberto.salinas@demo.presente.test |
| E101 | Ana López | Empleada | A | ana.lopez@demo.presente.test |
| E102 | Bruno Castillo | Empleado | A | bruno.castillo@demo.presente.test |
| E103 | Carla Méndez | Empleada | A | carla.mendez@demo.presente.test |
| E104 | Diego Herrera | Empleado | A | diego.herrera@demo.presente.test |
| E105 | Elena Vargas | Empleada | A | elena.vargas@demo.presente.test |
| E106 | Fernando Ríos | Empleado | B | fernando.rios@demo.presente.test |
| E107 | Gabriela Núñez | Empleada | B | gabriela.nunez@demo.presente.test |
| E108 | Hugo Paredes | Empleado | B | hugo.paredes@demo.presente.test |
| E109 | Isabel Cruz | Empleada | B | isabel.cruz@demo.presente.test |
| E110 | Jorge Medina | Empleado | B | jorge.medina@demo.presente.test |

Recursos Humanos y Sistemas usan sus cuentas de siempre.

# 3. Pruebas con Recursos Humanos

| # | Prueba | Resultado esperado |
|---|---|---|
| 1 | Entrar con la cuenta de RH | Abre *Recursos Humanos → Inicio*: 12 personas activas, 1 resumen esperando a la persona, 23 esperando al jefe o RH, 1 inconformidad, 6 solicitudes por aprobar. |
| 2 | Revisar *Personas que atiende RH* | Aparecen las 5 personas del equipo B ("Jefe ausente hasta 18/12/2026") y los dos supervisores ("Sin jefe asignado"). |
| 3 | *Aprobaciones*: enmiendas | Gabriela Núñez (salida del 01/12) y Jorge Medina (salida del 03/12). Aprobar una y rechazar otra. No aparece la de Carla (equipo A). |
| 4 | *Aprobaciones*: tiempo extra | Fernando Ríos (01/12) y Hugo Paredes (02/12), 90 min cada uno. Aprobar uno: Presente revisa que no pase de los límites legales. |
| 5 | *Aprobaciones*: firmar resúmenes | Firmar como patrón la semana 30/11–06/12 y la quincena 16/11–30/11 de varias personas del equipo B. |
| 6 | *Firmas pendientes* | La columna "Quién debe firmar" dice "Recursos Humanos" para el equipo B y los supervisores, y "Mariana Torres" para el equipo A. Filtrar por *Inconformidades*: la semana 23/11–29/11 de Gabriela. Descargar el CSV y abrirlo en Excel. |
| 7 | *Kardex* de Carla Méndez del 02/11 al 22/11 | Antes del 16/11 su horario es 09:00-18:00 y desde el 16/11 es 07:00-15:00. |
| 8 | *Kardex* de Hugo Paredes de octubre | El 28/10 aparece "Sin registros en día laborable" (falta). |
| 9 | *Kardex* de cualquier persona | Checadas con `*` son enmiendas; imprimir o guardar como PDF. |
| 10 | *Horas extra* del 05/10 al 06/12 | 12 personas con horas dobles y tiempo sin autorizar; filtrar por equipo de Mariana; descargar CSV. |
| 11 | Ficha de Roberto Salinas → *Terminar ausencia* | En *Inicio* el equipo B deja de aparecer como atendido por RH y sus pendientes pasan a Roberto. Vuelve a marcarlo ausente hasta el 18/12 para seguir probando. |
| 12 | *Jornadas* → *Oficina demo* | Aparece "En uso": no se edita, solo se duplica. |
| 13 | *Empleados* → *Carga masiva (Excel)* | Descargar la plantilla, agregar 2 personas nuevas y subirla: revisión fila por fila y confirmación. |

# 4. Pruebas con supervisores y empleados

| # | Cuenta | Prueba | Resultado esperado |
|---|---|---|---|
| 14 | Mariana Torres | *Mi equipo* | Enmienda de Carla (02/12) y tiempo extra de Ana (03/12) por resolver; resúmenes de su equipo por firmar (menos la semana de Bruno, que él no ha firmado). |
| 15 | Mariana Torres | Autorizar tiempo extra con muchos minutos (por ejemplo 600) | Presente lo rechaza por rebasar el límite legal. |
| 16 | Roberto Salinas | *Mi equipo* | No ve pendientes de su equipo: está de vacaciones y los atiende RH. |
| 17 | Bruno Castillo | *Mi jornada* → *Resúmenes para firmar* | La semana 30/11–06/12 está pendiente. Firmarla y ver que pasa a Mariana. |
| 18 | Gabriela Núñez | *Mi jornada* | Su semana 23/11–29/11 aparece con inconformidad. |
| 19 | Cualquier empleado | *Registrar una checada olvidada* | Se envía a su jefe (o a RH si es del equipo B). |
| 20 | Cualquier cuenta | *Mi contraseña* | Cambiarla escribiendo la actual. |

# 5. Pruebas con Sistemas

| # | Prueba | Resultado esperado |
|---|---|---|
| 21 | *Estado* | Todo en OK; aparece el respaldo "antes_datos_prueba". |
| 22 | *Respaldos* → Generar y Verificar | Respaldo nuevo con huella correcta. |
| 23 | *Cuentas y contraseñas* → Generar temporal a una persona de prueba | Se muestra una vez; al entrar, la persona debe cambiarla. |
| 24 | **Al terminar las pruebas:** *Restaurar* el respaldo "antes_datos_prueba" | La base vuelve a como estaba antes de cargar los datos de prueba. |

# 6. Notas

- Los días festivos todavía no se configuran en Presente: en la prueba, el 16/11 se trabajó normal.
- Los recordatorios por Teams no llegan hasta configurar Teams Workflows; en la prueba solo se
  registran en la ventana de Presente.
- Los datos de prueba **no deben cargarse en la base de producción**.
