"""Agente de Active Directory (PC Windows del usuario): consultas de SOLO LECTURA a pedido del chat de IVO.

- Usa la sesión de Windows ya iniciada en el dominio (aiep.corp) y el módulo ActiveDirectory de RSAT
  (Get-ADUser, Get-ADGroup, Get-ADGroupMember, Get-ADComputer, Search-ADAccount). Sin cuentas de servicio.
- Solo cmdlets Get-*/Search-*: no desbloquea, no cambia contraseñas ni grupos.
- El script de PowerShell es fijo; lo que escribe el usuario llega como dato (variable de entorno JSON) y los
  filtros LDAP se escapan aquí (RFC 4515), nunca se arma código con el texto del chat.
- Pide al servidor sus consultas (GET /agent/ad, X-API-Key del usuario) y devuelve el resultado
  (POST /agent/ad/{id}). No guarda nada en el PC.

Uso:  set JARVIS_URL=https://ivo.lan & set JARVIS_KEY=<clave>
      python ad_agent.py          (siempre vivo, revisa cada 2 s)
      python ad_agent.py --once   (una pasada)
      python ad_agent.py --probar juan.perez   (consulta local, sin servidor)
Requisitos: RSAT «Active Directory Domain Services» (Get-WindowsCapability -Online -Name Rsat.ActiveDirectory*)
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import time

import httpx
from acceso import cabeceras

SERVER = os.getenv("JARVIS_URL", "https://ivo.lan")
VERIFY = os.getenv("JARVIS_CA", True)
POLL = float(os.getenv("AD_POLL_SECONDS", "2"))
TIMEOUT = int(os.getenv("AD_TIMEOUT_SECONDS", "25"))
SERVIDOR_AD = os.getenv("AD_SERVER", "")          # opcional: un DC concreto; vacío = el del dominio del PC
TIPOS = ("usuario", "buscar", "grupos", "miembros", "equipo", "bloqueados")
_RUT = re.compile(r"^(\d{1,2})\.?(\d{3})\.?(\d{3})-?([\dkK])$")
_CREATE_NO_WINDOW = 0x08000000


def ldap_escape(v: str) -> str:
    """Escapa un valor para un filtro LDAP (RFC 4515): \\ * ( ) NUL."""
    return "".join({"\\": r"\5c", "*": r"\2a", "(": r"\28", ")": r"\29", "\0": r"\00"}.get(c, c) for c in v)


def _contiene(v: str) -> str:
    """«juan perez» → *juan*perez* (cada palabra escapada)."""
    partes = [ldap_escape(p) for p in v.split() if p]
    return "*" + "*".join(partes) + "*"


def filtros(tipo: str, q: str) -> dict:
    """Filtros LDAP ya escapados que usa el script. Exacto (usuario, correo, UPN) y por contenido (nombre)."""
    q = (q or "").strip()
    e = ldap_escape(q)
    if tipo == "equipo":
        nombre = e.rstrip("$")
        return {"exacto": f"(&(objectCategory=computer)(|(name={nombre})(dNSHostName={nombre})))",
                "parcial": f"(&(objectCategory=computer)(|(name={_contiene(q.rstrip('$'))})(description={_contiene(q)})))"}
    if tipo == "miembros":
        return {"exacto": f"(&(objectCategory=group)(|(sAMAccountName={e})(name={e})(cn={e})))",
                "parcial": f"(&(objectCategory=group)(|(name={_contiene(q)})(sAMAccountName={_contiene(q)})))"}
    if m := _RUT.match(q):                 # RUT: solo para buscar; nunca se devuelve
        rut = f"{m.group(1)}{m.group(2)}{m.group(3)}"
        dv = m.group(4).upper()
        exacto = "(|" + "".join(f"({a}={v})" for a in ("employeeID", "employeeNumber")
                                for v in (f"{rut}-{dv}", f"{rut}{dv}", rut)) + ")"
        return {"exacto": f"(&(objectCategory=person)(objectClass=user){exacto})", "parcial": ""}
    sam = e.split("@")[0]                  # juan.perez@aiep.cl → juan.perez
    exacto = f"(&(objectCategory=person)(objectClass=user)(|(sAMAccountName={sam})(userPrincipalName={e})(mail={e})(proxyAddresses=smtp:{e})))"
    c = _contiene(q)
    parcial = (f"(&(objectCategory=person)(objectClass=user)(|(displayName={c})(name={c})(sAMAccountName={c})(mail={c})"
               f"(userPrincipalName={c})))")
    return {"exacto": exacto, "parcial": parcial}


# Script fijo. Recibe $env:IVO_AD_Q = {"tipo","exacto","parcial","server"} y escribe JSON por la salida estándar.
PS = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
function Salir($o) { $o | ConvertTo-Json -Depth 5 -Compress; exit 0 }
try { Import-Module ActiveDirectory -ErrorAction Stop } catch {
  Salir @{ error = 'Este PC no tiene el módulo ActiveDirectory (RSAT). Instálalo con: Get-WindowsCapability -Online -Name Rsat.ActiveDirectory* | Add-WindowsCapability -Online' }
}
$q = $env:IVO_AD_Q | ConvertFrom-Json
$srv = @{}; if ($q.server) { $srv.Server = $q.server }
function F($d) { if ($d -and $d -is [datetime] -and $d.Year -gt 1601) { $d.ToString('yyyy-MM-dd HH:mm') } else { $null } }
function OU($dn) { if ($dn) { (($dn -split '(?<!\\),', 2)[1] -split '(?<!\\),' | Where-Object { $_ -like 'OU=*' } | ForEach-Object { $_.Substring(3) }) -join ' / ' } }
function CN($dn) { if ($dn) { ($dn -split '(?<!\\),')[0] -replace '^CN=', '' -replace '\\', '' } }
$propsU = 'displayName','mail','title','department','physicalDeliveryOfficeName','telephoneNumber','manager','Enabled',
  'LockedOut','badPwdCount','LastBadPasswordAttempt','LastLogonDate','PasswordLastSet','PasswordExpired',
  'PasswordNeverExpires','msDS-UserPasswordExpiryTimeComputed','AccountExpirationDate','whenCreated','description',
  'memberOf','userPrincipalName','pwdLastSet'
function Fila($u) { @{ nombre = $u.displayName; usuario = $u.SamAccountName; correo = $u.mail; habilitada = [bool]$u.Enabled;
  bloqueada = [bool]$u.LockedOut; ultimo_logon = (F $u.LastLogonDate); cargo = $u.title; ou = (OU $u.DistinguishedName) } }
function Usuarios($props) {
  $r = @(Get-ADUser @srv -LDAPFilter $q.exacto -Properties $props -ResultSetSize 5)
  if ($r.Count -eq 0 -and $q.parcial) { $r = @(Get-ADUser @srv -LDAPFilter $q.parcial -Properties $props -ResultSetSize 26) }
  ,$r
}
try {
  switch ($q.tipo) {
    'usuario' {
      $r = Usuarios $propsU
      if ($r.Count -ne 1) { Salir @{ lista = @($r | Select-Object -First 25 | ForEach-Object { Fila $_ }); total = $r.Count } }
      $u = $r[0]
      # Bloqueo y último inicio reales: el DC del sitio puede no tener el último dato; LockedOut lo calcula el DC.
      $exp = $u.'msDS-UserPasswordExpiryTimeComputed'
      $vence = if ($u.PasswordNeverExpires -or -not $exp -or $exp -ge 9223372036854775807 -or $exp -le 0) { $null } else { [datetime]::FromFileTime($exp).ToString('yyyy-MM-dd HH:mm') }
      $grupos = @($u.memberOf | ForEach-Object { CN $_ } | Sort-Object)
      Salir @{ usuario = @{
        nombre = $u.displayName; usuario = $u.SamAccountName; upn = $u.userPrincipalName; correo = $u.mail
        cargo = $u.title; departamento = $u.department; oficina = $u.physicalDeliveryOfficeName; telefono = $u.telephoneNumber
        jefe = (CN $u.manager); habilitada = [bool]$u.Enabled; bloqueada = [bool]$u.LockedOut
        intentos_fallidos = [int]$u.badPwdCount; ultimo_intento_fallido = (F $u.LastBadPasswordAttempt)
        ultimo_logon = (F $u.LastLogonDate); clave_cambiada = (F $u.PasswordLastSet); clave_vence = $vence
        clave_vencida = [bool]$u.PasswordExpired; clave_no_vence = [bool]$u.PasswordNeverExpires
        debe_cambiar_clave = ($u.pwdLastSet -eq 0); cuenta_expira = (F $u.AccountExpirationDate)
        creada = (F $u.whenCreated); ou = (OU $u.DistinguishedName); descripcion = $u.description; grupos = $grupos } }
    }
    'buscar' {
      $r = Usuarios @('displayName','mail','title','Enabled','LockedOut','LastLogonDate')
      Salir @{ lista = @($r | Select-Object -First 25 | ForEach-Object { Fila $_ }); total = $r.Count }
    }
    'grupos' {
      $r = Usuarios @('displayName','memberOf')
      if ($r.Count -ne 1) { Salir @{ lista = @($r | Select-Object -First 25 | ForEach-Object { Fila $_ }); total = $r.Count } }
      # memberOf directo (Get-ADPrincipalGroupMembership falla con algunos grupos); el grupo primario no aparece aquí
      $g = @($r[0].memberOf | ForEach-Object { CN $_ } | Sort-Object)
      Salir @{ lista = @($g | ForEach-Object { @{ nombre = $_ } }); total = $g.Count }
    }
    'miembros' {
      $g = @(Get-ADGroup @srv -LDAPFilter $q.exacto)
      if ($g.Count -eq 0) { $g = @(Get-ADGroup @srv -LDAPFilter $q.parcial -ResultSetSize 10) }
      if ($g.Count -eq 0) { Salir @{ lista = @(); total = 0 } }
      if ($g.Count -gt 1) { Salir @{ lista = @($g | ForEach-Object { @{ nombre = $_.Name; tipo = 'grupo' } }); total = $g.Count } }
      $m = @(Get-ADGroupMember @srv -Identity $g[0] | Sort-Object Name)
      Salir @{ grupo = $g[0].Name; total = $m.Count
        lista = @($m | Select-Object -First 25 | ForEach-Object { @{ nombre = $_.Name; usuario = $_.SamAccountName; tipo = $_.objectClass } }) }
    }
    'equipo' {
      $p = 'OperatingSystem','OperatingSystemVersion','LastLogonDate','IPv4Address','description','whenCreated','Enabled','DNSHostName'
      $c = @(Get-ADComputer @srv -LDAPFilter $q.exacto -Properties $p)
      if ($c.Count -eq 0) { $c = @(Get-ADComputer @srv -LDAPFilter $q.parcial -Properties $p -ResultSetSize 26) }
      if ($c.Count -ne 1) {
        Salir @{ total = $c.Count; lista = @($c | Select-Object -First 25 | ForEach-Object { @{ nombre = $_.Name; habilitada = [bool]$_.Enabled
          ultimo_logon = (F $_.LastLogonDate); tipo = $_.OperatingSystem; ou = (OU $_.DistinguishedName) } }) }
      }
      $e = $c[0]
      Salir @{ equipo = @{ nombre = $e.Name; dns = $e.DNSHostName; habilitado = [bool]$e.Enabled; so = $e.OperatingSystem
        so_version = $e.OperatingSystemVersion; ultimo_logon = (F $e.LastLogonDate); ip = $e.IPv4Address
        descripcion = $e.description; ou = (OU $e.DistinguishedName); creado = (F $e.whenCreated) } }
    }
    'bloqueados' {
      $r = @(Search-ADAccount @srv -LockedOut -UsersOnly | Get-ADUser @srv -Properties displayName,mail,title,LastLogonDate,LockedOut)
      Salir @{ lista = @($r | Select-Object -First 25 | ForEach-Object { Fila $_ }); total = $r.Count }
    }
  }
  Salir @{ error = 'tipo de consulta desconocido' }
} catch { Salir @{ error = "AD: $($_.Exception.Message)" } }
"""
_PS_B64 = base64.b64encode(PS.encode("utf-16-le")).decode()


def consultar(tipo: str, q: str = "") -> dict:
    """Ejecuta la consulta en PowerShell (script fijo) y devuelve {datos} o {error}."""
    if tipo not in TIPOS:
        return {"error": "tipo de consulta desconocido"}
    datos = {"tipo": tipo, "server": SERVIDOR_AD, **(filtros(tipo, q) if tipo != "bloqueados" else {})}
    env = {**os.environ, "IVO_AD_Q": json.dumps(datos)}
    try:
        p = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-EncodedCommand", _PS_B64], capture_output=True, stdin=subprocess.DEVNULL, timeout=TIMEOUT, env=env,
                           creationflags=_CREATE_NO_WINDOW if os.name == "nt" else 0)
    except subprocess.TimeoutExpired:
        return {"error": f"AD no respondió en {TIMEOUT} s (¿VPN o red del dominio?)."}
    except OSError as e:
        return {"error": f"No pude abrir PowerShell: {e}"}
    salida = p.stdout.decode("utf-8", "replace").lstrip("\ufeff").strip()
    try:
        r = json.loads(salida.splitlines()[-1]) if salida else {}
    except ValueError:
        r = {}
    if not r:
        err = p.stderr.decode("utf-8", "replace").strip().splitlines()
        return {"error": "PowerShell no devolvió datos" + (f": {err[-1][:200]}" if err else ".")}
    if r.get("error"):
        return {"error": r["error"]}
    return {"datos": r}


def atender(client: httpx.Client) -> int:
    pend = client.get("/agent/ad").raise_for_status().json()
    for c in pend:
        r = consultar(c.get("tipo", ""), c.get("q", ""))
        client.post(f"/agent/ad/{c['id']}", json={"datos": r.get("datos", {}), "error": r.get("error", "")}).raise_for_status()
        print(f"consulta AD {c['id']} ({c.get('tipo')}): {'error' if r.get('error') else 'ok'}")
    return len(pend)


def main() -> int:
    if "--probar" in sys.argv:
        i = sys.argv.index("--probar")
        args = sys.argv[i + 1:]
        tipo, q = (args[0], " ".join(args[1:])) if args and args[0] in TIPOS else ("usuario", " ".join(args))
        print(json.dumps(consultar(tipo, q), ensure_ascii=False, indent=2))
        return 0
    espera = 5
    while True:
        try:
            with httpx.Client(base_url=SERVER, headers=cabeceras(os.environ["JARVIS_KEY"]), verify=VERIFY, timeout=30) as client:
                while True:
                    atender(client)
                    espera = 5
                    if "--once" in sys.argv:
                        return 0
                    time.sleep(POLL)
        except KeyboardInterrupt:
            return 0
        except httpx.HTTPError as e:
            print(f"servidor no disponible ({e}); reintento en {espera} s")
            if "--once" in sys.argv:
                return 1
            time.sleep(espera)
            espera = min(espera * 2, 120)


if __name__ == "__main__":
    sys.exit(main())
