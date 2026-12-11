# Teams con la cuenta M365 del PC (sin cuenta de servicio)

## Cómo funciona
- `deploy/windows/teams_agent.py` corre en el PC de cada técnico y toma la sesión M365 ya iniciada en Windows (WAM/SSO): no pide contraseña.
- Conversas con el asistente en tu chat "consigo mismo" de Teams (Chat → tu nombre, `48:notes`).
- El agente lee ese chat, manda fotos/texto al núcleo en Proxmox con TU X-API-Key y responde en el mismo chat.

## Límites (inevitables sin bot registrado)
| Límite | Mitigación |
|---|---|
| Las respuestas salen con TU nombre | Marcador `✦ IVO:` + registro de ids enviados: el agente nunca se responde a sí mismo |
| Teams no notifica mensajes propios | El orbe de la burbuja se pone ámbar/verde; opcional notificación de Windows |
| Sin avatar, sin botones | Comandos de texto: `aprobar <id> <hash8>` |
| Solo funciona con el PC encendido y sesión iniciada | El núcleo (Proxmox) sigue atendiendo burbuja y móvil |
| Latencia de 10 s (polling) | Ajustable con `TEAMS_POLL_SECONDS` |

## Lo que sí hace falta en Entra: un "client ID"
Toda app que pida un token de Graph necesita identificarse con un client ID, aunque use tu cuenta. Opciones:

**A. Registro propio (recomendado).** Por defecto en Entra cualquier usuario puede registrar apps (salvo que TI lo haya bloqueado):
1. https://entra.microsoft.com → Registros de aplicaciones → Nuevo registro → "Asistente Soporte NC", solo este directorio.
2. Autenticación → Agregar plataforma → Aplicaciones móviles y de escritorio → URI `ms-appx-web://microsoft.aad.brokerplugin/<CLIENT_ID>` (necesario para WAM).
3. Autenticación → Permitir flujos de cliente público: Sí.
4. Permisos de API → Graph → Delegados: `Chat.ReadWrite`, `ChatMessage.Send`, `User.Read`. Sin secretos.
5. Copiar Id. de aplicación e Id. de directorio a las variables `GRAPH_CLIENT_ID` y `GRAPH_TENANT_ID`.

**B. Sin registrar nada:** usar el client ID público de "Microsoft Graph Command Line Tools" (`14d82eec-204b-4c2f-b7e8-296a70dab67e`). Funciona en muchos tenants, pero algunas organizaciones lo bloquean y no garantiza compatibilidad con WAM (cae a login por navegador).

## ¿Necesita administrador?
- Los tres permisos son delegados y **no requieren consentimiento de administrador** por diseño de Microsoft.
- Pero si el tenant tiene desactivado el "consentimiento del usuario" (común en empresas), al primer login aparecerá "Se necesita aprobación del administrador". En ese caso un admin debe aprobarlo una vez.
- Prueba rápida: ejecutar el agente; si aparece la pantalla de consentimiento normal, no hace falta admin.

## Ejecución (PowerShell, en tu PC)
```powershell
py -m pip install "msal[broker]>=1.31" httpx
$env:JARVIS_URL="https://jarvis.lan"; $env:JARVIS_API_KEY="<tu clave>"
$env:GRAPH_CLIENT_ID="<id>"; $env:GRAPH_TENANT_ID="<tenant>"; $env:ASSISTANT_NAME="IVO"
py deploy\windows\teams_agent.py
```
Para dejarlo permanente: tarea programada "Al iniciar sesión".

## Alternativa futura: bot propio con nombre y avatar
Si TI aprueba un bot (Azure Bot + app de Teams), el asistente aparece como contacto propio, notifica y tiene botones. Requiere admin y endpoint alcanzable por Microsoft. El código del núcleo no cambia.
