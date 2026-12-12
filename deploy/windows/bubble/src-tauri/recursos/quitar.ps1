# Lo ejecuta el desinstalador de IVO: detiene y quita el agente de Outlook (no toca hosts ni el certificado).
$ErrorActionPreference = "SilentlyContinue"
Get-Process ivo-agentes | Stop-Process -Force
Get-ScheduledTask -TaskPath "\IVO\" | Unregister-ScheduledTask -Confirm:$false
Remove-Item (Join-Path $env:APPDATA "IVO\agentes.json") -Force
