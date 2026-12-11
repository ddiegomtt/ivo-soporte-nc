# App Windows (bandeja + burbuja de avisos)

- Vive en el área de notificación. Clic izquierdo o Ctrl+Alt+J abre/cierra el chat; clic derecho: menú.
- Cuando el servidor publica un aviso (correo clasificado, caso asignado), la ventana aparece abajo a la
  derecha, encima de todo, como orbe + globo de texto, sin robar el foco. Se oculta sola a los 15 s.
- La interfaz es la misma PWA del servidor (`https://jarvis.lan/?mode=tray`); la app solo aporta la
  bandeja, la posición y "siempre encima". La capability limita la IPC a ese origen.
- Arranca con Windows (plugin autostart, se activa en el primer inicio).

```powershell
npm create tauri-app@latest   # solo la primera vez, para tener el CLI (o: cargo install tauri-cli)
cd deploy\windows\bubble
cargo tauri icon ruta\al\orbe.png     # genera icons/
cargo tauri build                      # instalador NSIS en src-tauri\target\release\bundle\nsis
```

Requisitos: Rust estable, WebView2 (viene con Windows 11), certificado de la CA interna de Caddy
instalado en "Entidades de certificación raíz de confianza" para que `https://jarvis.lan` cargue.
