<#
IVO siempre encendido en el PC de soporte (Windows 11). Ejecutar UNA vez en PowerShell **como administrador**:

  .\instalar-ivo.ps1 -Url https://ivo.lan -Clave <tu clave> -ClaveAgente <clave windows-agent> `
                    -ServidorIP 10.45.36.61 -CertificadoCA .\root.crt

Qué hace:
  1. Guarda URL y claves como variables de entorno DEL USUARIO (no en archivos del proyecto).
  2. Registra tareas programadas que arrancan al iniciar sesión y se relanzan solas si se caen
     (cada 1 min, sin límite de reintentos, sin límite de duración, también con batería):
       IVO\Outlook  -> outlook_agent.py  (correos en tiempo real + borradores)
       IVO\Teams    -> teams_agent.py    (chat de Teams; solo si hay GRAPH_CLIENT_ID)
       IVO\Excel    -> excel_agent.py    (cada 1 min, operaciones ya aprobadas)
  3. Energía (con -SinSuspension, activado por defecto): con el equipo enchufado no se suspende ni
     hiberna; la pantalla sí se apaga. Desactiva el inicio rápido para que el arranque sea limpio.
  La app IVO (bandeja) se instala con su instalador IVO_x.y.z_x64-setup.exe y ya arranca con Windows
  e impide la suspensión mientras corre.

Límite real: Outlook y Teams necesitan la SESIÓN DEL USUARIO iniciada (usan su cuenta M365). Con la
sesión bloqueada (Win+L) sigue funcionando; con la sesión cerrada, no. Para que vuelva solo tras un
corte de luz: BIOS -> "Restore on AC power loss = Power On" + inicio de sesión automático (opcional,
ver README).
#>
param(
  [Parameter(Mandatory)] [string] $Url,
  [Parameter(Mandatory)] [string] $Clave,
  [string] $ClaveAgente = "",
  [string] $Python = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source,
  [string] $Carpeta = $PSScriptRoot,
  [switch] $SinSuspension = $true,
  [string] $ServidorIP = "",          # ej. 10.45.36.61: agrega "ivo.lan" al archivo hosts
  [string] $CertificadoCA = ""        # root.crt de Caddy (tls internal) para confiar en https://ivo.lan
)
$ErrorActionPreference = "Stop"
if (-not $Python) { throw "No encontré pythonw.exe. Instala Python 3.12 y vuelve a ejecutar." }
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
      [Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "Ejecuta PowerShell como administrador." }

# 0) Nombre y certificado del servidor (sin DNS interno: archivo hosts)
if ($ServidorIP) {
  $hosts = "$env:SystemRoot\System32\drivers\etc\hosts"
  $lineas = Get-Content $hosts | Where-Object { $_ -notmatch '\sjarvis\.lan(\s|$)' }
  Copy-Item $hosts "$hosts.bak-ivo" -Force
  Set-Content $hosts ($lineas + "$ServidorIP`tivo.lan") -Encoding ascii
}
if ($CertificadoCA) { Import-Certificate -FilePath $CertificadoCA -CertStoreLocation Cert:\LocalMachine\Root | Out-Null }

# 1) Configuración del usuario
[Environment]::SetEnvironmentVariable("JARVIS_URL", $Url, "User")
[Environment]::SetEnvironmentVariable("JARVIS_KEY", $Clave, "User")
if ($ClaveAgente) { [Environment]::SetEnvironmentVariable("JARVIS_AGENT_KEY", $ClaveAgente, "User") }
& $Python.Replace("pythonw.exe","python.exe") -m pip install --quiet --user pywin32 httpx openpyxl msal playwright

# 2) Tareas programadas
$yo = "$env:USERDOMAIN\$env:USERNAME"
$principal = New-ScheduledTaskPrincipal -UserId $yo -LogonType Interactive -RunLevel Limited
$ajustes = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
  -RestartCount 9999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) `
  -MultipleInstances IgnoreNew -Priority 4
function Tarea($nombre, $script, $trigger) {
  $accion = New-ScheduledTaskAction -Execute $Python -Argument "`"$Carpeta\$script`"" -WorkingDirectory $Carpeta
  Register-ScheduledTask -TaskPath "\IVO\" -TaskName $nombre -Action $accion -Trigger $trigger -Principal $principal `
    -Settings $ajustes -Force | Out-Null
  Start-ScheduledTask -TaskPath "\IVO\" -TaskName $nombre
  Write-Host "  ✓ IVO\$nombre"
}
$alIniciar = New-ScheduledTaskTrigger -AtLogOn -User $yo
# vigía: cada 5 min intenta partir; con IgnoreNew no duplica y si el agente murió lo relanza
$vigia = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
Tarea "Outlook" "outlook_agent.py" @($alIniciar, $vigia)
if (Get-Module -ListAvailable ActiveDirectory) { Tarea "AD" "ad_agent.py" $alIniciar }   # consultas AD (RSAT)
if (Test-Path "$env:APPDATA\IVO\aranda.json") { Tarea "Aranda" "aranda_agent.py" $alIniciar }   # tickets al portal de Aranda
if ($env:GRAPH_CLIENT_ID -or [Environment]::GetEnvironmentVariable("GRAPH_CLIENT_ID","User")) { Tarea "Teams" "teams_agent.py" $alIniciar }
if ($ClaveAgente) {
  $cadaMinuto = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1)
  Tarea "Excel" "excel_agent.py" @($alIniciar, $cadaMinuto)
}

# 3) Energía: enchufado nunca suspende ni hiberna
if ($SinSuspension) {
  powercfg /change standby-timeout-ac 0
  powercfg /change hibernate-timeout-ac 0
  powercfg /setacvalueindex SCHEME_CURRENT SUB_SLEEP HYBRIDSLEEP 0
  powercfg /setactive SCHEME_CURRENT
  reg add "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Power" /v HiberbootEnabled /t REG_DWORD /d 0 /f | Out-Null
  Write-Host "  ✓ Sin suspensión con el equipo enchufado (la pantalla sí se apaga)"
}
Write-Host "Listo. Revisa las tareas en el Programador de tareas, carpeta IVO."
