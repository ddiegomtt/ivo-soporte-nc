"""Agente de Aranda (PC Windows del usuario): sube al portal de clientes de mesadeayuda.aiep.cl los tickets
que el usuario ya aprobó en IVO (/aprobar), con Edge sin ventana y el perfil propio de IVO.

- Pide al servidor sus tickets (GET /agent/tickets, X-API-Key del usuario). El servidor ya quitó el RUT.
- Abre el formulario con Edge en segundo plano (Playwright, perfil persistente en %LOCALAPPDATA%\\IVO\\aranda\\perfil):
  la sesión de Aranda queda en ese perfil. IVO no guarda ni escribe la contraseña.
- Si Aranda pide iniciar sesión o MFA, no envía: el ticket queda pendiente y IVO avisa con la causa.
  Para iniciar sesión una vez:  ivo-agentes.exe aranda --login   (abre Edge con ventana; cierra al terminar).
- Solo recibe tickets cuya categoría está en el catálogo del servidor (/ticket categorias); el resto queda
  pendiente y IVO pregunta qué categoría usar. Llena los campos según %APPDATA%\\IVO\\aranda.json (selectores configurables; ver aranda.ejemplo.json).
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

SERVER = os.getenv("JARVIS_URL", "https://ivo.lan")
VERIFY = os.getenv("JARVIS_CA", True)
CONFIG = Path(os.getenv("APPDATA", ".")) / "IVO" / "aranda.json"
BASE = Path(os.getenv("LOCALAPPDATA", ".")) / "IVO" / "aranda"
NUMERO_RE = r"(?:N[°º]|n[uú]mero|caso|requerimiento|ticket)\D{0,15}(\d{4,})"
POR_DEFECTO = {"asunto": "{asunto}", "descripcion": "{descripcion}", "categoria": "{ruta}", "grupo": "{grupo}"}


class SinSesion(Exception):
    pass


class EnviadoSinNumero(Exception):
    pass


def cargar_config() -> dict:
    cfg = json.loads(CONFIG.read_text("utf-8"))
    for k in ("url_nuevo", "sesion_ok", "campos", "enviar"):
        if not cfg.get(k):
            raise ValueError(f"falta «{k}» en {CONFIG}")
    return cfg


def valores(cfg: dict, datos: dict, aranda: dict | None = None) -> dict[str, str]:
    """Texto de cada campo: plantilla del tipo de ticket (aranda.json → valores) con los datos de IVO y la
    categoría del catálogo del servidor (ruta «Nivel 1 > Nivel 2», grupo y campos fijos de esa categoría)."""
    aranda = aranda or {}
    d = defaultdict(str, {k: v for k, v in datos.items() if isinstance(v, str)})
    d["ruta"], d["grupo"] = " > ".join(aranda.get("ruta", [])), aranda.get("grupo", "")
    nombre = re.search(r"^Nombre y Apellido:\s*(.+)$", d["descripcion"], re.M)
    d["nombre"] = nombre.group(1).strip() if nombre else ""
    d["asunto"] = d["asunto"] or (f"Guía de despacho - {d['nombre']}" if d["tipo"] == "requerimiento" and d["nombre"]
                                  else d["categoria"] or "Soporte TI")
    plantillas = {**POR_DEFECTO, **cfg.get("valores", {}).get(d["tipo"] or "requerimiento", {}), **aranda.get("campos", {})}
    return {campo: str(t).format_map(d) for campo, t in plantillas.items() if campo in cfg["campos"]}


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
    elif tipo == "ruta":                    # categoría por niveles: abre el selector y elige cada nivel
        el.click()
        for nivel in valor.split(" > "):
            _loc(page, campo.get("opcion", "text={valor}").replace("{valor}", nivel)).click(timeout=10_000)
    elif tipo == "buscar":                  # autocompletar: escribe y elige la opción que coincide
        el.fill(valor)
        _loc(page, campo.get("opcion", "text={valor}").replace("{valor}", valor)).click(timeout=10_000)
    else:
        el.fill(valor)


def _captura(page, nombre: str) -> str:
    d = BASE / "capturas"
    d.mkdir(parents=True, exist_ok=True)
    for viejo in sorted(d.glob("*.png"))[:-40]:
        viejo.unlink(missing_ok=True)
    f = d / f"{datetime.now():%Y%m%d-%H%M%S}-{nombre}.png"
    try:
        page.screenshot(path=str(f), full_page=True)
    except Exception:  # noqa: BLE001
        pass
    return str(f)


def subir(ctx, cfg: dict, t: dict, prueba: bool) -> str | None:
    """Llena el formulario y, si no es prueba, envía. Devuelve el número de ticket (None en prueba)."""
    ref = f"{t['solicitud_id'][:8]}-{t['op_index']}"
    page = ctx.new_page()
    try:
        page.goto(cfg["url_nuevo"], wait_until="domcontentloaded", timeout=45_000)
        try:
            _loc(page, cfg["sesion_ok"]).wait_for(state="visible", timeout=20_000)
        except Exception as e:  # noqa: BLE001
            _captura(page, ref + "-sin-sesion")
            raise SinSesion("Aranda pide iniciar sesión o MFA. En el PC ejecuta: ivo-agentes.exe aranda --login") from e
        for campo, valor in valores(cfg, t["datos"], t.get("aranda")).items():
            _llenar(page, cfg["campos"][campo], valor)
        cap = _captura(page, ref + "-lleno")
        if prueba:
            print(f"[prueba] {ref}: formulario llenado, no se envía. Captura: {cap}")
            return None
        _loc(page, cfg["enviar"]).click()
        patron = re.compile(cfg.get("numero_regex") or NUMERO_RE, re.I)
        fin = time.time() + 40
        while time.time() < fin:
            m = patron.search(page.inner_text("body"))
            if m:
                _captura(page, ref + "-enviado")
                return m.group(1)
            page.wait_for_timeout(1000)
        _captura(page, ref + "-sin-numero")
        raise EnviadoSinNumero("Se envió el formulario pero no se leyó el número. Revisa Aranda antes de "
                               "reintentar (IVO no lo reintenta para no duplicarlo).")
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
        ctx.pages[0].goto(cfg["url_nuevo"]) if ctx.pages else ctx.new_page().goto(cfg["url_nuevo"])
        print("Inicia sesión en Aranda en la ventana de Edge y ciérrala al terminar.")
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
                    numero = subir(ctx, cfg, t, prueba)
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
            with httpx.Client(base_url=SERVER, headers={"X-API-Key": os.environ["JARVIS_KEY"]}, verify=VERIFY,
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
