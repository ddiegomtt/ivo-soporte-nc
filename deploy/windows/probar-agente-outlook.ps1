# Prueba de punta a punta del agente de Outlook de IVO en este PC (v0.23.3).
# Uso (PowerShell normal, sin administrador):
#   powershell -ExecutionPolicy Bypass -File "C:\Proyectos\DeWacOS\Jarvis Soporte\probar-agente-outlook.ps1"
#   ... -Matar    además mata el agente y comprueba que la tarea lo relanza sola (espera hasta 6 min)
param([switch]$Matar)
$ErrorActionPreference = "Continue"
$cfgRuta = Join-Path $env:APPDATA "IVO\agentes.json"
$log = Join-Path $env:LOCALAPPDATA "IVO\agente-outlook.log"
function Ok($t) { Write-Host "  OK    $t" -ForegroundColor Green }
function Mal($t) { Write-Host "  FALLA $t" -ForegroundColor Red; $script:fallas++ }
$fallas = 0

Write-Host "1) Configuración ($cfgRuta)"
if (-not (Test-Path $cfgRuta)) { Mal "no existe: abre IVO e inicia sesión"; exit 1 }
$cfg = Get-Content $cfgRuta -Raw | ConvertFrom-Json
$url = $cfg.JARVIS_URL.TrimEnd("/")
$uri = [Uri]$url
Ok "servidor $url · clave $(if ($cfg.JARVIS_KEY) {'sí'} else {'NO'})"

Write-Host "2) Red"
try { $ips = [Net.Dns]::GetHostAddresses($uri.Host) | ForEach-Object { $_.IPAddressToString }; Ok "$($uri.Host) -> $($ips -join ', ')" }
catch { Mal "no resuelve $($uri.Host): revisa C:\Windows\System32\drivers\etc\hosts" }
$puerto = if ($uri.Port -gt 0) { $uri.Port } else { 443 }
if ((Test-NetConnection $uri.Host -Port $puerto -WarningAction SilentlyContinue).TcpTestSucceeded) { Ok "TCP $puerto abierto" } else { Mal "TCP $puerto cerrado" }

Write-Host "3) Tarea programada \IVO\Outlook"
$tarea = Get-ScheduledTask -TaskPath "\IVO\" -TaskName "Outlook" -ErrorAction SilentlyContinue
if (-not $tarea) { Mal "no existe: abre IVO (la crea al iniciar)" }
else {
  $vigia = $tarea.Triggers | Where-Object { $_.Repetition.Interval -eq "PT5M" }
  if ($vigia) { Ok "vigía cada 5 min presente" } else { Mal "sin vigía: actualiza IVO a 0.23.3 y ábrelo una vez" }
  if ($tarea.Settings.MultipleInstances -eq "IgnoreNew") { Ok "no duplica instancias" } else { Mal "MultipleInstances = $($tarea.Settings.MultipleInstances)" }
  $info = $tarea | Get-ScheduledTaskInfo
  Write-Host "        estado $($tarea.State) · última ejecución $($info.LastRunTime) · resultado $('0x{0:X}' -f $info.LastTaskResult)"
}

function Agente { Get-CimInstance Win32_Process -Filter "Name='ivo-agentes.exe'" | Where-Object { $_.CommandLine -match '\soutlook\b' } }
Write-Host "4) Proceso del agente"
$p = Agente
if ($p) { Ok "corriendo (PID $($p.ProcessId -join ', '))" } else { Mal "no corre; lo lanzo"; Start-ScheduledTask -TaskPath "\IVO\" -TaskName "Outlook"; Start-Sleep 15 }
if (Get-Process OUTLOOK -ErrorAction SilentlyContinue) { Ok "Outlook clásico abierto" }
elseif (Get-Process olk -ErrorAction SilentlyContinue) { Mal "solo está el Outlook nuevo (olk.exe): abre Outlook clásico" }
else { Write-Host "        Outlook no está abierto: el agente lo abre en segundo plano" }

if ($Matar) {
  Write-Host "5) Relanzado automático: mato el agente y espero que la tarea lo levante (hasta 6 min)"
  Agente | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
  $hasta = (Get-Date).AddMinutes(6)
  do { Start-Sleep 10; $p = Agente } until ($p -or (Get-Date) -gt $hasta)
  if ($p) { Ok "relanzado solo (PID $($p.ProcessId))"; Start-Sleep 15 } else { Mal "no se relanzó en 6 min" }
}

Write-Host "6) Prueba real: el servidor pide 1 correo de hoy y el agente lo lee en Outlook"
try {
  $h = @{ "X-API-Key" = $cfg.JARVIS_KEY }
  if ($cfg.JARVIS_ACCESS -and $cfg.JARVIS_ACCESS.Contains(":")) { $id, $sec = $cfg.JARVIS_ACCESS.Split(":", 2); $h["CF-Access-Client-Id"] = $id; $h["CF-Access-Client-Secret"] = $sec }
  $r = Invoke-RestMethod -Uri "$url/agent/outlook/prueba" -Headers $h -TimeoutSec 240
  Write-Host "        agente: $($r.agente.estado) · PC $($r.agente.pc) · último latido hace $($r.agente.hace_seg) s"
  if ($r.busqueda_ok) { Ok "búsqueda de punta a punta en $($r.segundos) s ($($r.correos) correo)" } else { Mal $r.error }
} catch { Mal "no pude llamar al servidor: $($_.Exception.Message)" }

Write-Host ""
if ($fallas) { Write-Host "$fallas falla(s). Últimas líneas del registro ($log):" -ForegroundColor Yellow; Get-Content $log -Tail 15 -ErrorAction SilentlyContinue }
else { Write-Host "Todo OK: el agente de Outlook funciona de punta a punta." -ForegroundColor Green }
