; Ganchos del instalador NSIS de IVO (Tauri v2: bundle.windows.nsis.installerHooks)
!macro NSIS_HOOK_PREINSTALL
  ; en una actualización, el agente de Outlook se detiene para poder reemplazar sus archivos
  nsExec::Exec 'taskkill /F /IM ivo-agentes.exe'
!macroend

!macro NSIS_HOOK_POSTINSTALL
  ; nombre del servidor y certificado de la CA interna (pide permiso de administrador solo si falta algo)
  DetailPrint "Configurando la conexión con el servidor de IVO…"
  nsExec::ExecToLog 'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "$INSTDIR\recursos\configurar.ps1"'
  ; si el agente ya estaba registrado (actualización), vuelve a arrancar
  nsExec::Exec 'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command "Start-ScheduledTask -TaskPath \IVO\ -TaskName Outlook -ErrorAction SilentlyContinue"'
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  nsExec::Exec 'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "$INSTDIR\recursos\quitar.ps1"'
!macroend
