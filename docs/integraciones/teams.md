# Integración con Microsoft Teams

## A. Leer checadas de Turnos (Shifts)

1. **Entra ID → Registros de aplicaciones → Nuevo registro**: nombre `Presente - Turnos`,
   cuenta de un solo inquilino, sin URI de redirección.
2. **Permisos de API → Microsoft Graph → Permisos de aplicación → `Schedule.Read.All`** y
   **Conceder consentimiento de administrador**. No agregues más permisos (mínimo privilegio).
3. **Certificados y secretos → Nuevo secreto de cliente** (vigencia corta, p. ej. 6 meses; anota
   la fecha de rotación). Copia el valor directo al `.env` del servidor; no lo pegues en chats
   ni correos.
4. Obtén el ID de cada equipo que usa Turnos (Teams → equipo → … → Obtener vínculo, parámetro
   `groupId`, o `Get-Team` en PowerShell) y ponlos en `PRESENTE_SHIFTS_TEAM_IDS` separados por coma.
5. En cada persona registra su ID de objeto de Entra:
   `presente crear-empleado E001 "Nombre" correo@empresa --entra-id <objectId> ...`
6. Prueba: `presente sincronizar-turnos`. Con `presente servir` se sincroniza cada 10 minutos.

Notas:
- Endpoint: `GET https://graph.microsoft.com/v1.0/teams/{teamId}/schedule/timeCards`.
- El encabezado `MS-APP-ACTS-AS` está en desuso; solo configúralo
  (`PRESENTE_SHIFTS_ACTS_AS_USER_ID`) si Graph lo pide en tu inquilino.
- El reloj de Turnos debe estar habilitado en la configuración de Turnos del equipo.

## B. Enviar recordatorios (Teams Workflows)

1. En Teams → **Workflows** → Crear → desencadenador **"Cuando se recibe una solicitud de
   webhook de Teams"** (Teams webhook), con "Quién puede desencadenar: cualquiera" o la opción
   más restrictiva que tu organización permita.
2. Acción **"Publicar tarjeta en un chat o canal"**: publicar como **Flow bot**, en
   **Chat con Flow bot**, destinatario = expresión `triggerBody()?['presente']?['recipient']`,
   tarjeta adaptable = `triggerBody()?['attachments'][0]['content']`.
3. Guarda y copia la URL del desencadenador en `PRESENTE_TEAMS_WORKFLOW_URL` y cambia
   `PRESENTE_NOTIFIER=teams_workflow`.
4. La URL funciona como contraseña: guárdala solo en el `.env` del servidor y rótala si se filtra.

Cuerpo que envía Presente:

```json
{
  "type": "message",
  "presente": {"recipient": "persona@empresa.com", "kind": "exit"},
  "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive",
                   "content": {"type": "AdaptiveCard", "version": "1.4", "body": ["..."]}}]
}
```

## C. Archivos de relojes checadores

- **CSV genérico**: columnas `empleado`, `fecha_hora` y opcional `tipo` (E/S/C/R o
  IN/OUT/BREAK_START/BREAK_END). Ejemplo en `ejemplos/checadas_ejemplo.csv`.
- **ZKTeco `attlog.dat`**: `presente importar attlog.dat --formato zkteco`.
- Si el archivo no trae el tipo, Presente alterna entrada/salida por persona y día.
- Un mismo archivo importado dos veces no duplica nada.
