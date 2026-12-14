"""Agente de Aranda (PC Windows del usuario): sube a mesadeayuda.aiep.cl los tickets que el usuario ya aprobó
en IVO (/aprobar), con Edge sin ventana y el perfil propio de IVO. GD en el portal de clientes (USDKV8);
respaldo, cambio y préstamo en el portal de especialista (ASDKV8). Cada categoría dice su formulario.

- Pide al servidor sus tickets (GET /agent/tickets, X-API-Key del usuario). El servidor nunca tiene el RUT:
  si el formulario lo exige (GD), se lee del correo del colaborador en el Outlook de este PC, solo en memoria,
  y se tapa en las capturas.
- Abre el formulario con Edge en segundo plano (Playwright, perfil persistente en %LOCALAPPDATA%\\IVO\\aranda\\perfil):
  la sesión de Aranda queda en ese perfil. IVO no guarda ni escribe la contraseña.
- Si Aranda pide iniciar sesión o MFA, no envía: el ticket queda pendiente y IVO avisa con la causa.
  Para iniciar sesión una vez:  ivo-agentes.exe aranda --login   (abre Edge con ventana; cierra al terminar).
- Solo recibe tickets cuya categoría está en el catálogo del servidor (/ticket categorias); el resto queda
  pendiente y IVO pregunta qué categoría usar. Llena los campos según %APPDATA%\\IVO\\aranda.json
  (selectores configurables; ver aranda.ejemplo.json).
  Con "modo": "prueba" llena y saca capturas, pero NO envía (prueba en seco). Solo "modo": "real" envía.
- Captura de cada intento en %LOCALAPPDATA%\\IVO\\aranda\\capturas (solo local, para depurar).
- Devuelve el número de ticket (POST /agent/tickets/ack). Si ya hizo clic en Enviar y no leyó el número,
  no reintenta (evita tickets duplicados): avisa para revisar Aranda.

Uso:  ivo-agentes.exe aranda            (siempre vivo, revisa cada minuto)
      ivo-agentes.exe aranda --prueba   (una pasada en seco, aunque el modo sea real)
      ivo-agentes.exe aranda --login    (iniciar sesión en Aranda en el perfil de IVO)
Requisitos (sin el .exe): pip install playwright httpx   · usa el Edge instalado, no descarga navegadores.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import httpx
from acceso import cabeceras

SERVER = os.getenv("JARVIS_URL", "https://ivo.lan")
VERIFY = os.getenv("JARVIS_CA", True)
CONFIG = Path(os.getenv("APPDATA", ".")) / "IVO" / "aranda.json"
BASE = Path(os.getenv("LOCALAPPDATA", ".")) / "IVO" / "aranda"
NUMERO_RE = r"\b((?:RF|IM)-\d+-\d+-\d+)\b|(?:N[°º]|n[uú]mero|caso|requerimiento|ticket)\D{0,15}(\d{4,})"
_ES_RUT = re.compile(r"\brut\b", re.I)
_CLAVE_VALOR = re.compile(r"^([^:\n]{2,60}):[ \t]*(.+)$", re.M)


class SinSesion(Exception):
    pass


class EnviadoSinNumero(Exception):
    pass


def cargar_config() -> dict:
    cfg = json.loads(CONFIG.read_text("utf-8"))
    for nombre, f in cfg.get("formularios", {}).items():
        for k in ("url", "sesion_ok", "campos", "enviar"):
            if not f.get(k):
                raise ValueError(f"falta «{k}» en el formulario «{nombre}» de {CONFIG}")
    if not cfg.get("formularios"):
        raise ValueError(f"falta «formularios» en {CONFIG}")
    return cfg


def rut_valido(rut: str) -> bool:
    cuerpo, _, dv = re.sub(r"[.\s]", "", rut).upper().partition("-")
    if not cuerpo.isdigit() or len(dv) != 1:
        return False
    s = sum(int(c) * (2 + i % 6) for i, c in enumerate(reversed(cuerpo)))
    return {11: "0", 10: "K"}.get(11 - s % 11, str(11 - s % 11)) == dv


def rut_en_texto(texto: str) -> str | None:
    """RUT del formulario respondido («Rut» y el valor en la misma línea o en la siguiente)."""
    for m in re.finditer(r"\bRut\b[\s:]*([\d.]{7,12}-[\dkK])\b", texto or "", re.I):
        if rut_valido(m.group(1)):
            return m.group(1)
    return None


def rut_desde_outlook(datos: dict) -> str:
    """Decisión de Diego (14/12): el RUT sale del correo del colaborador en el Outlook de este PC, solo en
    memoria para llenar la GD. No va al servidor, ni al log, ni a las capturas."""
    import win32com.client  # noqa: PLC0415
    hilo, de = datos.get("hilo_asunto", ""), (datos.get("correo_colaborador") or "").lower()
    if not hilo or not de:
        raise ValueError("El ticket no trae el hilo del correo del colaborador para leer el RUT")
    ns = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
    base = re.sub(r"^\s*((RE|RV|FW|FWD)\s*:\s*)+", "", hilo, flags=re.I).replace("'", "''")
    items = ns.GetDefaultFolder(6).Items.Restrict(f"@SQL=\"urn:schemas:httpmail:subject\" like '%{base}%'")
    items.Sort("[ReceivedTime]", True)
    for item in items:
        try:
            u = item.Sender.GetExchangeUser() if item.SenderEmailType == "EX" else None
            remitente = (u.PrimarySmtpAddress if u else item.SenderEmailAddress or "").lower()
        except Exception:  # noqa: BLE001
            continue
        if remitente == de and (rut := rut_en_texto(item.Body)):
            return rut
    raise ValueError(f"No encontré un RUT válido en la respuesta de {de} en Outlook; complétalo y vuelve a aprobar")


def plantilla(datos: dict, aranda: dict) -> defaultdict:
    """Datos para las plantillas: los del ticket, cada «Clave: valor» de la descripción (formulario de GD),
    {nombre}, {ruta}, {grupo} y {asunto} por defecto."""
    d = defaultdict(str, {k: v for k, v in datos.items() if isinstance(v, str)})
    for k, v in _CLAVE_VALOR.findall(d["descripcion"]):
        d.setdefault(k.strip(), v.strip())
    d["ruta"], d["grupo"] = " > ".join(aranda.get("ruta", [])), aranda.get("grupo", "")
    d["nombre"] = d["Nombre y Apellido"] or d["nombre"]      # GD: el colaborador; respaldo: el afectado
    d["asunto"] = d["asunto"] or " - ".join(filter(None, (aranda.get("ruta", [""])[-1] or d["categoria"], d["nombre"])))
    return d


def definiciones(form: dict, aranda: dict) -> dict[str, dict]:
    """Campos del formulario (aranda.json) más los propios de la categoría (catálogo del servidor;
    un texto suelto cambia solo el valor)."""
    defs = dict(form["campos"])
    for k, v in aranda.get("campos", {}).items():
        defs[k] = {**defs.get(k, {}), **(v if isinstance(v, dict) else {"valor": v})}
    return defs


def valores(form: dict, datos: dict, aranda: dict | None = None) -> dict[str, tuple[dict, str]]:
    """{campo: (definición, texto)}. Omite los vacíos y los de RUT (esos se llenan aparte, desde Outlook)."""
    aranda = aranda or {}
    d = plantilla(datos, aranda)
    out = {}
    for k, c in definiciones(form, aranda).items():
        if _ES_RUT.search(k) or _ES_RUT.search(c.get("selector", "")):
            continue
        v = str(c.get("valor", "{%s}" % k)).format_map(d).strip()
        if v and c.get("selector"):
            out[k] = (c, v)
    return out


def _loc(page, sel: str):
    """«etiqueta:Asunto» → por la etiqueta visible, «boton:Enviar» → botón por nombre; lo demás es selector CSS/Playwright."""
    if sel.startswith("etiqueta:"):
        return page.get_by_label(sel[9:], exact=False).first
    if sel.startswith("boton:"):
        return page.get_by_role("button", name=sel[6:]).first
    return page.locator(sel).first


def _llenar(page, campo: dict, valor: str) -> None:
    el, tipo = _loc(page, campo["selector"]), campo.get("tipo", "texto")
    if tipo == "lista":
        el.select_option(label=valor)
    elif tipo == "kendo":                   # desplegable Kendo de Aranda: abre y elige la opción visible
        el.click()
        _loc(page, campo.get("opcion", "ul[aria-hidden='false'] li:has-text('{valor}')").replace("{valor}", valor)).click(
            timeout=10_000)
    elif tipo == "iframe":                  # editor HTML (Descripción): escribe en el cuerpo del iframe
        page.frame_locator(campo["selector"]).locator("body").fill(valor)
    elif tipo == "casilla":
        el.set_checked(valor.lower() in ("1", "si", "sí", "true"))
    elif tipo == "buscar":                  # autocompletar: escribe y elige la opción que coincide
        el.fill(valor)
        _loc(page, campo.get("opcion", "text={valor}").replace("{valor}", valor)).click(timeout=10_000)
    else:
        el.fill(valor)


def _captura(page, nombre: str, ocultar=()) -> str:
    d = BASE / "capturas"
    d.mkdir(parents=True, exist_ok=True)
    for viejo in sorted(d.glob("*.png"))[:-40]:
        viejo.unlink(missing_ok=True)
    f = d / f"{datetime.now():%Y%m%d-%H%M%S}-{nombre}.png"
    try:
        page.screenshot(path=str(f), full_page=True, mask=list(ocultar))
    except Exception:  # noqa: BLE001
        pass
    return str(f)


def _numero(page, form: dict, segundos: int) -> str | None:
    patron = re.compile(form.get("numero_regex") or NUMERO_RE, re.I)
    fin = time.time() + segundos
    while time.time() < fin:
        try:
            m = patron.search(page.inner_text("body"))
        except Exception:  # noqa: BLE001  (navegando)
            m = None
        if m:
            return next(g for g in m.groups() if g)
        page.wait_for_timeout(1000)
    return None


def subir(ctx, form: dict, t: dict, prueba: bool) -> str | None:
    """Abre el formulario, elige la categoría por niveles y llena los campos. En prueba no envía (None)."""
    ref = f"{t['solicitud_id'][:8]}-{t['op_index']}"
    aranda = t.get("aranda", {})
    page, ocultar = ctx.new_page(), []              # ocultar: campos tapados en las capturas (RUT)
    try:
        page.goto(form["url"], wait_until="domcontentloaded", timeout=45_000)
        try:
            _loc(page, form["sesion_ok"]).wait_for(state="visible", timeout=20_000)
        except Exception as e:  # noqa: BLE001
            _captura(page, ref + "-sin-sesion")
            raise SinSesion("Aranda pide iniciar sesión o MFA. En el PC ejecuta: ivo-agentes.exe aranda --login") from e
        for sel in form.get("antes", []):
            _loc(page, sel).click(timeout=15_000)
        cat = form.get("categoria", {})
        if cat.get("abrir"):
            _loc(page, cat["abrir"]).click(timeout=15_000)
        for nivel in aranda.get("ruta", []):
            _loc(page, cat.get("opcion", "text={valor}").replace("{valor}", nivel)).click(timeout=15_000)
        for campo, (c, valor) in valores(form, t["datos"], aranda).items():
            _llenar(page, c, valor)
        rut = [c for k, c in definiciones(form, aranda).items() if _ES_RUT.search(k) and c.get("selector")]
        if rut:
            _llenar(page, rut[0], rut_desde_outlook(t["datos"]))
            ocultar.append(_loc(page, rut[0]["selector"]))
        cap = _captura(page, ref + "-lleno", ocultar)
        if prueba:
            print(f"[prueba] {ref}: formulario llenado, no se envía. Captura: {cap}")
            return None
        _loc(page, form["enviar"]).click()
        numero = _numero(page, form, 40)
        if not numero:
            _captura(page, ref + "-sin-numero", ocultar)
            raise EnviadoSinNumero("Se envió el formulario pero no se leyó el número. Revisa Aranda antes de "
                                   "reintentar (IVO no lo reintenta para no duplicarlo).")
        _captura(page, ref + "-enviado", ocultar)
        return numero
    finally:
        page.close()


def _perfil(pw, visible: bool):
    return pw.chromium.launch_persistent_context(str(BASE / "perfil"), channel="msedge", headless=not visible,
                                                 viewport={"width": 1366, "height": 900})


def login() -> int:
    from playwright.sync_api import sync_playwright
    cfg = cargar_config()
    with sync_playwright() as pw:
        ctx = _perfil(pw, visible=True)
        for f in cfg["formularios"].values():      # un pestaña por portal (clientes y especialista)
            ctx.new_page().goto(f["url"])
        print("Inicia sesión en Aranda («Correo AIEP») en cada pestaña de Edge y cierra la ventana al terminar.")
        ctx.wait_for_event("close", timeout=0)
    return 0


def pasada(client: httpx.Client, prueba: bool, vistos: set) -> bool:
    """Una vuelta. Devuelve True si algo quedó pendiente por una falla (para esperar más antes de reintentar)."""
    tickets = [t for t in client.get("/agent/tickets").raise_for_status().json()
               if (t["solicitud_id"], t["op_index"]) not in vistos]
    if not tickets:
        return False
    from playwright.sync_api import sync_playwright
    cfg = cargar_config()
    prueba = prueba or cfg.get("modo") != "real"
    fallo = False
    with sync_playwright() as pw:
        ctx = _perfil(pw, visible=False)
        try:
            for t in tickets:
                ack = {k: t[k] for k in ("solicitud_id", "op_index", "payload_hash")}
                try:
                    form = cfg["formularios"].get(t.get("aranda", {}).get("formulario", ""))
                    if not form:
                        raise ValueError(f"aranda.json no tiene el formulario «{t.get('aranda', {}).get('formulario')}»")
                    numero = subir(ctx, form, t, prueba)
                    if prueba:
                        vistos.add((t["solicitud_id"], t["op_index"]))   # en seco: una vez por ejecución
                        continue
                    ack |= {"ok": True, "numero": numero}
                except SinSesion as e:
                    ack |= {"ok": False, "detalle": str(e)}
                except EnviadoSinNumero as e:
                    ack |= {"ok": False, "detalle": str(e), "reintentar": False}
                except Exception as e:  # noqa: BLE001
                    ack |= {"ok": False, "detalle": f"Falló el formulario de Aranda ({type(e).__name__}: {str(e)[:160]})"}
                fallo |= not ack["ok"]
                client.post("/agent/tickets/ack", json=ack).raise_for_status()
                print(f"ticket {ack['solicitud_id'][:8]}-{ack['op_index']}: {ack.get('numero') or ack.get('detalle')}")
                if isinstance(ack.get("detalle"), str) and ack["detalle"].startswith("Aranda pide"):
                    break                                           # sin sesión: los demás fallarían igual
        finally:
            ctx.close()
    return fallo


def main() -> int:
    if "--login" in sys.argv:
        return login()
    prueba, una = "--prueba" in sys.argv, "--once" in sys.argv or "--prueba" in sys.argv
    vistos: set = set()
    while True:
        try:
            with httpx.Client(base_url=SERVER, headers=cabeceras(os.environ["JARVIS_KEY"]), verify=VERIFY,
                              timeout=30) as client:
                fallo = pasada(client, prueba, vistos)
        except KeyboardInterrupt:
            return 0
        except (httpx.HTTPError, OSError, ValueError) as e:
            print(f"aranda: {type(e).__name__}: {e}")
            fallo = True
        if una:
            return 1 if fallo else 0
        time.sleep(600 if fallo else 60)


if __name__ == "__main__":
    sys.exit(main())
