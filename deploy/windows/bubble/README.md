# App Windows (orbe flotante + chat + avisos)

- **Instalar**: ejecuta `IVO_x.y.z_x64-setup.exe` y listo. El instalador trae todo: la app, el agente de Outlook
  (sin Python) y la configuración de la conexión: agrega `ivo.lan` al archivo hosts y confía en el certificado
  de la CA interna del servidor (lo descarga de `https://ivo.lan/ca.crt` y comprueba que firma al servidor).
  Windows pide permiso de administrador una sola vez. Registro: `%TEMP%\ivo-configurar.log`.
  La IP del servidor viene en `src-tauri/recursos/servidor.json`.
- Al iniciar sesión en IVO, la app registra sola la tarea `IVO\Outlook` (agente de correo) con la clave de ese PC.
- **Orbe**: siempre encima. Clic: abre el chat. Arrastrar: lo mueve (recuerda el lugar y la pantalla).
  Clic derecho: abrir chat, configuración, minimizar, salir. Tiene vida: mira el cursor, bosteza y se duerme.
- **Atajos**: `Ctrl+Alt+J` abre el chat en la pantalla donde está el cursor; `Ctrl+Alt+K` minimiza el orbe a la
  bandeja o lo trae de vuelta. El chat se minimiza solo tras 15 s sin uso (configurable).
- **Actualizaciones**: la interfaz se actualiza sola al actualizar el servidor. Para la app, deja
  `IVO_x.y.z_x64-setup.exe` junto al paquete al correr `deploy/proxmox/actualizar.sh`: la app lo detecta, avisa
  con «Instalar», comprueba el SHA-256 y se reinstala sola.

Compilar (lo hace GitHub Actions, workflow «Instalador Windows», artefacto IVO-Windows):

```powershell
npm create tauri-app@latest   # solo la primera vez, para tener el CLI (o: cargo install tauri-cli)
cd deploy\windows\bubble
cargo tauri icon ruta\al\orbe.png     # genera icons/
cargo tauri build                      # instalador NSIS en src-tauri\target\release\bundle\nsis
```

Requisitos: Rust estable, WebView2 (viene con Windows 11), certificado de la CA interna de Caddy
instalado en "Entidades de certificación raíz de confianza" para que `https://ivo.lan` cargue.
