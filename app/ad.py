"""Consultas a Active Directory (solo lectura) a pedido del chat.

El servidor no está en el dominio ni tiene RSAT: deja la consulta en cola y el agente AD del PC del usuario
(deploy/windows/ad_agent.py, su sesión de Windows en aiep.corp + módulo ActiveDirectory de RSAT) la ejecuta con
cmdlets Get-* y devuelve el resultado. Igual que la búsqueda de correos: el resultado se lee una vez y se borra.
Nunca se devuelven RUT, contraseñas ni atributos sensibles; textos libres pasan por redact_secrets."""
from __future__ import annotations

import json
import re
import time
import uuid

from app.security import redact_secrets

ESPERA_SEG = 30
# shortcut: última conexión del agente AD en memoria (un solo proceso uvicorn); se pierde al reiniciar el servidor.
_VISTO: dict[str, float] = {}
TIPOS = ("usuario", "buscar", "grupos", "miembros", "equipo", "bloqueados")
MAX_LISTA = 60
_IDENT = re.compile(r"^[\w.@' \-áéíóúüñÁÉÍÓÚÜÑ$]{1,100}$")
_RUT = re.compile(r"^\d{1,2}\.?\d{3}\.?\d{3}-?[\dkK]$")


class ADError(Exception):
    pass


def normalizar(tipo: str, q: str) -> tuple[str, str]:
    tipo = (tipo or "usuario").strip().lower()
    q = re.sub(r"\s+", " ", (q or "").strip())
    if tipo not in TIPOS:
        raise ADError(f"Tipo de consulta no válido: {tipo}. Usa: {', '.join(TIPOS)}.")
    if tipo != "bloqueados":
        if not q:
            raise ADError("Falta a quién buscar (usuario, correo, nombre, grupo o equipo).")
        if not _IDENT.match(q) and not _RUT.match(q):
            raise ADError("Ese texto tiene caracteres que no uso para buscar en AD.")
    return tipo, q[:100]


def encolar(con, usuario: str, tipo: str, q: str = "") -> str:
    tipo, q = normalizar(tipo, q)
    cid = uuid.uuid4().hex[:12]
    con.execute("DELETE FROM consultas_ad WHERE creado_en < datetime('now','-1 hour')")
    con.execute("INSERT INTO consultas_ad(id, usuario, consulta, estado) VALUES (?,?,?, 'pendiente')",
                (cid, usuario, json.dumps({"tipo": tipo, "q": q})))
    return cid


def pendientes(con, usuario: str) -> list[dict]:
    """Para el agente AD del PC del usuario; las toma (pasan a «en_curso»)."""
    _VISTO[usuario] = time.time()
    filas = con.execute("SELECT id, consulta FROM consultas_ad WHERE usuario=? AND estado='pendiente' "
                        "AND creado_en >= datetime('now','-2 minutes') ORDER BY creado_en", (usuario,)).fetchall()
    for f in filas:
        con.execute("UPDATE consultas_ad SET estado='en_curso' WHERE id=?", (f["id"],))
    return [{"id": f["id"], **json.loads(f["consulta"])} for f in filas]


# Campos que se aceptan del agente (lo demás se descarta: nada de RUT, employeeID ni hashes).
_CAMPOS_USUARIO = ("nombre", "usuario", "upn", "correo", "cargo", "departamento", "oficina", "telefono", "jefe",
                   "habilitada", "bloqueada", "intentos_fallidos", "ultimo_intento_fallido", "ultimo_logon",
                   "clave_cambiada", "clave_vence", "clave_vencida", "clave_no_vence", "debe_cambiar_clave",
                   "cuenta_expira", "creada", "ou", "descripcion", "grupos")
_CAMPOS_EQUIPO = ("nombre", "dns", "habilitado", "so", "so_version", "ultimo_logon", "ip", "descripcion", "ou", "creado")
_CAMPOS_FILA = ("nombre", "usuario", "correo", "habilitada", "bloqueada", "ultimo_logon", "tipo", "ou", "cargo")


def _txt(v, n: int = 200):
    if isinstance(v, bool) or v is None or isinstance(v, int):
        return v
    return redact_secrets(str(v))[:n]


def _filtra(d: dict, campos) -> dict:
    out = {}
    for k in campos:
        if k not in d:
            continue
        v = d[k]
        out[k] = [_txt(x, 120) for x in v[:200]] if isinstance(v, list) else _txt(v)
    return out


def limpiar(datos: dict) -> dict:
    out: dict = {}
    if isinstance(datos.get("usuario"), dict):
        out["usuario"] = _filtra(datos["usuario"], _CAMPOS_USUARIO)
    if isinstance(datos.get("equipo"), dict):
        out["equipo"] = _filtra(datos["equipo"], _CAMPOS_EQUIPO)
    if isinstance(datos.get("lista"), list):
        out["lista"] = [_filtra(x, _CAMPOS_FILA) for x in datos["lista"][:MAX_LISTA] if isinstance(x, dict)]
        out["total"] = int(datos.get("total") or len(out["lista"]))
    if datos.get("grupo"):
        out["grupo"] = _txt(datos["grupo"], 120)
    return out


def responder(con, usuario: str, cid: str, datos: dict, error: str = "") -> bool:
    f = con.execute("SELECT usuario FROM consultas_ad WHERE id=?", (cid,)).fetchone()
    if not f or f["usuario"] != usuario:
        return False
    res = {"error": redact_secrets(error)[:300]} if error else limpiar(datos or {})
    con.execute("UPDATE consultas_ad SET estado='lista', resultado=? WHERE id=?", (json.dumps(res, ensure_ascii=False), cid))
    return True


def esperar(con, cid: str, segundos: float = ESPERA_SEG, paso: float = 0.4) -> dict | None:
    fin = time.monotonic() + segundos
    while time.monotonic() < fin:
        f = con.execute("SELECT estado, resultado FROM consultas_ad WHERE id=?", (cid,)).fetchone()
        if f and f["estado"] == "lista":
            con.execute("DELETE FROM consultas_ad WHERE id=?", (cid,))
            return json.loads(f["resultado"] or "{}")
        time.sleep(paso)
    con.execute("DELETE FROM consultas_ad WHERE id=?", (cid,))
    return None


def sin_respuesta(usuario: str) -> str:
    visto = _VISTO.get(usuario)
    if visto:
        return (f"El agente de Active Directory de tu PC no responde (última conexión hace {int((time.time() - visto) // 60)} min). "
                "Reinícialo: Start-ScheduledTask -TaskPath '\\IVO\\' -TaskName 'AD'. Registro: "
                "Get-Content \"$env:LOCALAPPDATA\\IVO\\agente-ad.log\" -Tail 20")
    return ("Tu PC no tiene el agente de Active Directory: IVO solo crea la tarea IVO\\AD si el PC está en el dominio y "
            "tiene RSAT (módulo ActiveDirectory). Compruébalo en PowerShell: (Get-CimInstance Win32_ComputerSystem).PartOfDomain; "
            "Get-Module -ListAvailable ActiveDirectory. Si falta RSAT (como administrador): "
            "Add-WindowsCapability -Online -Name Rsat.ActiveDirectory.DS-LDS.Tools~~~~0.0.1.0, y vuelve a abrir IVO.")


def consultar(con, usuario: str, tipo: str = "usuario", q: str = "", espera: float = ESPERA_SEG) -> dict:
    try:
        tipo, q = normalizar(tipo, q)
        cid = encolar(con, usuario, tipo, q)
    except ADError as e:
        return {"error": str(e)}
    r = esperar(con, cid, espera)
    if r is None:
        return {"error": sin_respuesta(usuario)}
    return {"tipo": tipo, "consulta": q, **r}


# --- Texto fijo para el chat (no depende del modelo) ----------------------------------
def _si(v) -> str:
    return "sí" if v else "no"


def texto(res: dict) -> str:
    if res.get("error"):
        return res["error"]
    if u := res.get("usuario"):
        estado = "habilitada" if u.get("habilitada") else "DESHABILITADA"
        if u.get("bloqueada"):
            estado += ", BLOQUEADA"
        lineas = [f"{u.get('nombre') or u.get('usuario')} ({u.get('usuario', '')}) · cuenta {estado}"]
        if u.get("correo"):
            lineas.append(f"• Correo: {u['correo']}")
        cargo = " · ".join(x for x in (u.get("cargo"), u.get("departamento"), u.get("oficina")) if x)
        if cargo:
            lineas.append(f"• {cargo}")
        if u.get("jefe"):
            lineas.append(f"• Jefatura: {u['jefe']}")
        lineas.append(f"• Último inicio de sesión: {u.get('ultimo_logon') or 'nunca / sin dato'}")
        if u.get("clave_no_vence"):
            vence = "no vence"
        elif u.get("clave_vencida"):
            vence = "VENCIDA"
        else:
            vence = f"vence {u.get('clave_vence') or 'sin dato'}"
        lineas.append(f"• Contraseña: cambiada {u.get('clave_cambiada') or 'sin dato'}, {vence}"
                      + (" · debe cambiarla al iniciar" if u.get("debe_cambiar_clave") else ""))
        if u.get("intentos_fallidos"):
            lineas.append(f"• Intentos fallidos: {u['intentos_fallidos']} (último {u.get('ultimo_intento_fallido') or '—'})")
        if u.get("cuenta_expira"):
            lineas.append(f"• La cuenta expira: {u['cuenta_expira']}")
        if u.get("ou"):
            lineas.append(f"• OU: {u['ou']}")
        if g := u.get("grupos"):
            lineas.append(f"• Grupos ({len(g)}): " + ", ".join(g[:12]) + (" …" if len(g) > 12 else ""))
        if u.get("bloqueada"):
            lineas.append("Desbloquear no lo hago yo (solo leo AD): hazlo en Usuarios y equipos de AD y deja el ticket de respaldo con /ticket.")
        return "\n".join(lineas)
    if e := res.get("equipo"):
        lineas = [f"Equipo {e.get('nombre')} · {'habilitado' if e.get('habilitado') else 'DESHABILITADO'}",
                  f"• {e.get('so') or 'SO sin dato'} {e.get('so_version') or ''}".rstrip(),
                  f"• Último inicio en el dominio: {e.get('ultimo_logon') or 'sin dato'}"]
        if e.get("ip"):
            lineas.append(f"• IP registrada: {e['ip']}")
        if e.get("descripcion"):
            lineas.append(f"• Descripción: {e['descripcion']}")
        if e.get("ou"):
            lineas.append(f"• OU: {e['ou']}")
        return "\n".join(lineas)
    if "lista" in res:
        lista = res["lista"]
        tipo = res.get("tipo")
        if not lista:
            if tipo == "bloqueados":
                return "No hay cuentas bloqueadas en AD ahora."
            return f"No encontré «{res.get('consulta', '')}» en AD."
        if tipo == "grupos":
            cab = f"{res.get('consulta')} pertenece a {res['total']} grupo(s):"
            return cab + "\n" + "\n".join(f"• {x.get('nombre')}" for x in lista)
        if tipo == "miembros":
            cab = f"Grupo {res.get('grupo') or res.get('consulta')}: {res['total']} miembro(s)"
        elif tipo == "bloqueados":
            cab = f"{res['total']} cuenta(s) bloqueada(s):"
        else:
            cab = f"{res['total']} resultado(s) en AD" + (" (muestro los primeros)" if res["total"] > len(lista) else "") + ":"
        filas = []
        for x in lista:
            marca = [] if x.get("habilitada", True) else ["deshabilitada"]
            if x.get("bloqueada"):
                marca.append("bloqueada")
            filas.append("• " + " · ".join(str(v) for v in (x.get("nombre"), x.get("usuario"), x.get("correo") or x.get("tipo"))
                                            if v) + (f" ({', '.join(marca)})" if marca else ""))
        extra = "\nPara ver la ficha: /ad <usuario>." if tipo in ("buscar", "usuario") else ""
        return cab + "\n" + "\n".join(filas) + extra
    return "AD no devolvió datos."
