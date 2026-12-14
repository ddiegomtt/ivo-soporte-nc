<#
Lo ejecuta el instalador de IVO al terminar (y en cada actualización). Deja el PC listo sin pasos manuales:
  1. "ivo.lan" (y el nombre antiguo jarvis.lan) -> IP del servidor en el archivo hosts (si el DNS no lo resuelve ya).
  2. Certificado raíz de la CA interna del servidor en "Entidades de certificación raíz de confianza"
     (lo descarga de https://ivo.lan/ca.crt y comprueba que es el que firma el certificado del servidor).
  3. Copia del certificado en %ProgramData%\IVO\root.crt para el agente de Outlook.
Si algo de eso falta, se vuelve a abrir como administrador (Windows pide confirmación una vez).
Registro: %TEMP%\ivo-configurar.log
#>
param([string]$ServidorIP = "", [switch]$Elevado)
$ErrorActionPreference = "Stop"
$log = Join-Path $env:TEMP "ivo-configurar.log"
function Log($t) { Add-Content -Path $log -Value ("{0:s}  {1}" -f (Get-Date), $t) }
$cfg = Get-Content (Join-Path $PSScriptRoot "servidor.json") -Raw | ConvertFrom-Json
$nombre = $cfg.nombre
if (-not $ServidorIP) { $ServidorIP = $cfg.ip }
$hosts = "$env:SystemRoot\System32\drivers\etc\hosts"
$destCA = Join-Path $env:ProgramData "IVO\root.crt"

# La app usa una dirección pública (Cloudflare Tunnel): no hace falta hosts ni CA interna.
$cliente = Join-Path $env:APPDATA "IVO\cliente.json"
try {
  $srv = (Get-Content $cliente -Raw -ErrorAction Stop | ConvertFrom-Json).Servidor
  if ($srv -and (@($nombre) + @($cfg.alias)) -notcontains ([Uri]$srv).Host) { Log "servidor público $srv`: nada que configurar"; exit 0 }
} catch { }

function Resuelve { try { ([Net.Dns]::GetHostAddresses($nombre) | ForEach-Object { $_.IPAddressToString }) -contains $ServidorIP } catch { $false } }
function Confiable {
  try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 8 -Uri "https://$nombre/health"; $r.StatusCode -eq 200 } catch { $false }
}
$esAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
  [Security.Principal.WindowsBuiltInRole]::Administrator)

Log "inicio (admin=$esAdmin, ip=$ServidorIP)"
if ((Resuelve) -and (Confiable) -and (Test-Path $destCA)) { Log "ya estaba configurado"; exit 0 }
if (-not $esAdmin) {
  if ($Elevado) { Log "no se obtuvo permiso de administrador"; exit 5 }
  Log "pide permiso de administrador"
  try {
    $p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -WindowStyle Hidden -ArgumentList @(
      "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", "-ServidorIP", $ServidorIP, "-Elevado")
    exit $p.ExitCode
  } catch { Log "permiso rechazado: $_"; exit 5 }
}

# 1) nombre del servidor
if (-not (Resuelve)) {
  $nombres = @($nombre) + @($cfg.alias)
  $lineas = @(Get-Content $hosts -ErrorAction SilentlyContinue | Where-Object { $l = $_; -not ($nombres | Where-Object { $l -match "\s$([regex]::Escape($_))(\s|$)" }) })
  Copy-Item $hosts "$hosts.bak-ivo" -Force -ErrorAction SilentlyContinue
  Set-Content $hosts ($lineas + ($nombres | ForEach-Object { "$ServidorIP`t$_" })) -Encoding ascii
  ipconfig /flushdns | Out-Null
  Log "hosts: $nombre -> $ServidorIP"
}

# 2a) Windows ya confía en el servidor: basta con dejar la copia de la CA para el agente de Outlook
if ((Confiable) -and -not (Test-Path $destCA)) {
  New-Item -ItemType Directory -Force (Split-Path $destCA) | Out-Null
  Invoke-WebRequest -UseBasicParsing -TimeoutSec 10 -Uri "https://$nombre/ca.crt" -OutFile $destCA
  Log "CA copiada para el agente: $destCA"
}
# 2b) certificado raíz (confianza al primer uso, comprobado contra la cadena del servidor)
if (-not (Confiable)) {
  [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
  $script:hoja = $null; $script:inter = @()
  [Net.ServicePointManager]::ServerCertificateValidationCallback = {
    param($s, $cert, $chain, $err)
    $script:hoja = New-Object Security.Cryptography.X509Certificates.X509Certificate2 $cert
    $script:inter = @($chain.ChainElements | ForEach-Object { $_.Certificate }); $true }
  try {
    $tmp = Join-Path $env:TEMP "ivo-ca.crt"
    (New-Object Net.WebClient).DownloadFile("https://$nombre/ca.crt", $tmp)
  } finally { [Net.ServicePointManager]::ServerCertificateValidationCallback = $null }
  $ca = New-Object Security.Cryptography.X509Certificates.X509Certificate2 $tmp
  $bc = $ca.Extensions | Where-Object { $_ -is [Security.Cryptography.X509Certificates.X509BasicConstraintsExtension] }
  if (-not $bc -or -not $bc.CertificateAuthority) { Log "ca.crt no es una CA"; exit 6 }
  if (-not $script:hoja) { Log "no se pudo leer el certificado del servidor"; exit 6 }
  $cadena = New-Object Security.Cryptography.X509Certificates.X509Chain
  $cadena.ChainPolicy.RevocationMode = "NoCheck"
  $cadena.ChainPolicy.VerificationFlags = "AllowUnknownCertificateAuthority"
  $cadena.ChainPolicy.ExtraStore.Add($ca) | Out-Null
  foreach ($c in $script:inter) { $cadena.ChainPolicy.ExtraStore.Add($c) | Out-Null }
  $null = $cadena.Build($script:hoja)
  $raiz = $cadena.ChainElements[$cadena.ChainElements.Count - 1].Certificate
  if ($raiz.Thumbprint -ne $ca.Thumbprint) { Log "la CA descargada no firma al servidor: se cancela"; exit 7 }
  Import-Certificate -FilePath $tmp -CertStoreLocation Cert:\LocalMachine\Root | Out-Null
  New-Item -ItemType Directory -Force (Split-Path $destCA) | Out-Null
  Copy-Item $tmp $destCA -Force
  Remove-Item $tmp -ErrorAction SilentlyContinue
  Log "CA instalada: $($ca.Subject) $($ca.Thumbprint)"
}
if (Confiable) { Log "listo: https://$nombre responde"; exit 0 } else { Log "el servidor no respondió todavía"; exit 8 }
