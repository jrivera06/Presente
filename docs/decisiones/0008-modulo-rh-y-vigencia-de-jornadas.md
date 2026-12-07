# 0008 — Módulo de Recursos Humanos y jornadas con vigencia

- **Estado:** aceptada
- **Fecha:** 2026-12-07

## Contexto
RH necesita dar de alta personas y jornadas, asignar horarios, sacar reportes de horas extra y
kardex de asistencia, y ver quién tiene firmas pendientes, sin usar la línea de comandos.
Si un cambio de horario se aplicara "hacia atrás", cambiarían cálculos ya revisados o firmados,
lo que rompe el valor probatorio del registro.

## Decisión
- Portal `/rh` solo para rol admin (cuenta RH), con la lógica en `services/hr.py` (la CLI usa
  el mismo servicio).
- **Historial de jornadas** (`employee_schedules`, migración 0003): cada asignación tiene fecha
  "a partir de". El motor calcula cada día con la jornada vigente ese día. La migración deja la
  jornada actual de cada persona vigente desde 2000-01-01, sin cambiar resultados previos.
- No se permite que una asignación empiece dentro de un periodo ya firmado por ambas partes.
- Una jornada ya asignada no se edita; se duplica y se reasigna con vigencia.
- Personas: baja lógica, nunca borrado.
- Reportes en pantalla, CSV UTF-8 con BOM (Excel en español) e impresión/PDF desde el navegador.

## Alternativas consideradas
| Opción | A favor | En contra |
|---|---|---|
| Editar la jornada en sitio | Simple | Altera cálculos y firmas pasadas |
| Versionar la jornada (tabla de versiones) | Fino | Más complejo que el historial por persona |
| Exportar a .xlsx | Formato nativo | Agrega dependencia; CSV basta para v0.2 |

## Consecuencias
Las consultas de cálculo leen el historial (una consulta extra por persona). `Employee.schedule_id`
queda como "jornada vigente hoy" para compatibilidad y lo mantiene `hr.assign_schedule`.
