"""IA externa complementaria (opcional): ChatGPT (OpenAI), Gemini (Google), Nemotron (NVIDIA) o cualquier API compatible con OpenAI.

Ivo sigue respondiendo con el modelo local. La IA externa solo entra si el administrador la activa en
Configuración › IA externa, y en el modo que elija:
  - apagado  (por defecto): nada sale del servidor.
  - manual:   solo cuando el usuario la pide con «/ia <pregunta>».
  - respaldo: además, cuando el modelo local falla, no responde o no logra cerrar la respuesta.
  - analisis: además, las preguntas que piden razonar (analiza, compara, por qué, qué conviene, prioriza…):
              lo rutinario sigue local y rápido; el razonamiento largo, que un modelo de 9B en CPU hace mal, sale.
  - siempre:  toda consulta de trabajo va a la externa (la charla, AD y el resumen de correos siguen locales).

Privacidad:
  - Con «anonimizar» (activo por defecto) los correos, RUT y teléfonos se cambian por marcadores
    ([CORREO_1], [RUT_1]…) antes de salir y se restauran al volver, también en los argumentos de herramientas.
  - Las herramientas se ejecutan aquí: la IA externa pide «buscar_equipo» y recibe solo ese resultado.
    Nada se aprueba ni se envía por ella: la compuerta humana es la misma.
  - La clave de API se guarda cifrada (Fernet, llave del pepper) y nunca vuelve al navegador.
  - La bitácora registra quién la usó, el proveedor y los tokens; nunca el contenido.
  - Tope diario de consultas para no sorprender con la factura.

Gemini se usa por su endpoint compatible con OpenAI, así que un solo cliente sirve para los tres.
Microsoft 365 Copilot no se incluye: su API (Copilot Chat API) exige registrar una app en Entra ID y
licencia Copilot, que en AIEP pasa por Plataforma (Blueprint).
"""
from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from app import db, dosfa

log = logging.getLogger("jarvis.ia_externa")

PROVEEDORES = {
    "openai": {"nombre": "ChatGPT (OpenAI)", "base": "https://api.openai.com/v1", "modelo": "gpt-5-mini",
               },
    "gemini": {"nombre": "Gemini (Google)", "base": "https://generativelanguage.googleapis.com/v1beta/openai",
               "modelo": "gemini-flash-latest"},
    "nvidia": {"nombre": "Nemotron (NVIDIA)", "base": "https://integrate.api.nvidia.com/v1",
               "modelo": "nvidia/nemotron-3-ultra-550b-a55b"},
    "compatible": {"nombre": "Otra (compatible con OpenAI)", "base": "", "modelo": ""},
}
MODOS = ("apagado", "manual", "respaldo", "analisis", "siempre")
MAX_ITER = 6
MAX_TOOL_CHARS = 12000          # la externa tiene contexto grande: puede ver más que el modelo local


class IaError(ValueError):
    pass


# --- Configuración ------------------------------------------------------------------
def _defecto() -> dict:
    return {"proveedor": "", "modo": "apagado", "modelo": "", "base_url": "", "anonimizar": True,
            "limite_diario": 200, "clave_cifrada": ""}


def leer(con) -> dict:
    r = con.execute("SELECT valor FROM ajustes WHERE clave='ia_externa'").fetchone()
    return {**_defecto(), **(json.loads(r["valor"]) if r else {})}


def publica(con) -> dict:
    c = leer(con)
    p = PROVEEDORES.get(c["proveedor"], {})
    return {"proveedor": c["proveedor"], "proveedor_nombre": p.get("nombre", ""), "modo": c["modo"],
            "modelo": c["modelo"] or p.get("modelo", ""), "base_url": c["base_url"] or p.get("base", ""),
            "anonimizar": c["anonimizar"], "limite_diario": c["limite_diario"], "con_clave": bool(c["clave_cifrada"]),
            "usadas_hoy": usadas_hoy(con), "activa": activa(c),
            "proveedores": [{"id": k, "nombre": v["nombre"], "modelo": v["modelo"]} for k, v in PROVEEDORES.items()]}


def activa(c: dict) -> bool:
    return c["modo"] != "apagado" and c["proveedor"] in PROVEEDORES and bool(c["clave_cifrada"])


def guardar(con, fernet, quien: str, proveedor: str, modo: str, clave: str | None = None, modelo: str = "",
            base_url: str = "", anonimizar: bool = True, limite_diario: int = 200) -> dict:
    if proveedor not in PROVEEDORES:
        raise IaError("Proveedor desconocido")
    if modo not in MODOS:
        raise IaError("Modo desconocido")
    previa = leer(con)
    base_url = (base_url or "").strip().rstrip("/")
    if proveedor == "compatible":
        if not re.fullmatch(r"https://[A-Za-z0-9.\-]+(:\d+)?(/[\w.\-/]*)?", base_url):
            raise IaError("La URL base debe ser https:// (ej. https://mi-recurso.openai.azure.com/openai/v1)")
        if not (modelo or "").strip():
            raise IaError("Indica el modelo")
    else:
        base_url = ""
    if not re.fullmatch(r"[\w.:\-/]{0,80}", (modelo or "").strip()):
        raise IaError("Nombre de modelo inválido")
    clave = (clave or "").strip()
    if clave:
        cifrada = dosfa.cifrar(fernet, clave)
    elif previa["proveedor"] == proveedor and previa["clave_cifrada"]:
        cifrada = previa["clave_cifrada"]           # vacío = conservar la guardada (mismo proveedor)
    else:
        cifrada = ""
    if modo != "apagado" and not cifrada:
        raise IaError("Falta la clave de API")
    valor = {"proveedor": proveedor, "modo": modo, "modelo": (modelo or "").strip(), "base_url": base_url,
             "anonimizar": bool(anonimizar), "limite_diario": max(1, min(int(limite_diario or 200), 5000)),
             "clave_cifrada": cifrada}
    with db.tx(con):
        con.execute("INSERT INTO ajustes(clave, valor) VALUES ('ia_externa', ?) ON CONFLICT(clave) DO UPDATE SET "
                    "valor=excluded.valor, actualizado_en=datetime('now')", (json.dumps(valor),))
        db.audit(con, quien, "admin:ia_externa", detalle=f"{proveedor} · {modo} · anonimizar={valor['anonimizar']}")
    return publica(con)


def borrar(con, quien: str) -> None:
    with db.tx(con):
        con.execute("DELETE FROM ajustes WHERE clave='ia_externa'")
        db.audit(con, quien, "admin:ia_externa_borrada")


def _conexion(con, fernet) -> dict:
    c = leer(con)
    if c["proveedor"] not in PROVEEDORES or not c["clave_cifrada"]:
        raise IaError("La IA externa no está configurada (Configuración › IA externa)")
    p = PROVEEDORES[c["proveedor"]]
    return {**c, "clave": dosfa.descifrar(fernet, c["clave_cifrada"]), "base": c["base_url"] or p["base"],
            "modelo": c["modelo"] or p["modelo"], "nombre": p["nombre"]}


# --- Uso diario -----------------------------------------------------------------------
def _clave_uso() -> str:
    return "ia_externa_uso_" + datetime.now(ZoneInfo("America/Santiago")).date().isoformat()


def usadas_hoy(con) -> int:
    r = con.execute("SELECT valor FROM ajustes WHERE clave=?", (_clave_uso(),)).fetchone()
    return int(r["valor"]) if r else 0


def _contar(con) -> None:
    with db.tx(con):
        con.execute("INSERT INTO ajustes(clave, valor) VALUES (?, '1') ON CONFLICT(clave) DO UPDATE SET "
                    "valor=CAST(valor AS INTEGER)+1, actualizado_en=datetime('now')", (_clave_uso(),))
        con.execute("DELETE FROM ajustes WHERE clave LIKE 'ia_externa_uso_%' AND clave<>?", (_clave_uso(),))


# --- Anonimizar ------------------------------------------------------------------------
_PATRONES = [
    ("CORREO", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("RUT", re.compile(r"\b\d{1,2}\.?\d{3}\.?\d{3}-[\dkK]\b")),
    ("FONO", re.compile(r"(?<![\w])\+?56\s?9\s?\d{4}\s?\d{4}\b|\b9\s?\d{4}\s?\d{4}\b")),
]
_MARCA = re.compile(r"\[(CORREO|RUT|FONO)_\d+\]")


class Mascara:
    """Cambia datos personales por marcadores estables durante una conversación y los restaura al volver."""

    def __init__(self, activa: bool = True):
        self.activa, self.ida, self.vuelta = activa, {}, {}

    def ocultar(self, texto: str) -> str:
        if not self.activa or not texto:
            return texto
        for tipo, rx in _PATRONES:
            def _sub(m, tipo=tipo):
                v = m.group(0)
                if v not in self.ida:
                    marca = f"[{tipo}_{sum(1 for k in self.vuelta if k.startswith('[' + tipo)) + 1}]"
                    self.ida[v], self.vuelta[marca] = marca, v
                return self.ida[v]
            texto = rx.sub(_sub, texto)
        return texto

    def mostrar(self, texto: str) -> str:
        if not self.activa or not texto:
            return texto
        return _MARCA.sub(lambda m: self.vuelta.get(m.group(0), m.group(0)), texto)

    def mostrar_args(self, args):
        if isinstance(args, str):
            return self.mostrar(args)
        if isinstance(args, dict):
            return {k: self.mostrar_args(v) for k, v in args.items()}
        if isinstance(args, list):
            return [self.mostrar_args(v) for v in args]
        return args


# --- Llamadas --------------------------------------------------------------------------
def debe_usar(con, motivo: str) -> bool:
    """motivo: manual | respaldo | analisis | siempre. Cada modo incluye a los anteriores."""
    c = leer(con)
    if not activa(c) or motivo not in MODOS[1:]:
        return False
    return MODOS.index(c["modo"]) >= MODOS.index(motivo)


# Preguntas que piden razonar, no solo traer un dato. Sin modelo: es la decisión de a quién preguntarle.
_RAZONAR = re.compile(r"\b(anali[sz]a\w*|compar\w+|por ?que\b|conviene|recomiend\w+|que (harias|hago|me sugieres)|evalua\w*"
                      r"|prioriz\w+|explica\w*|patron\w*|tendencia\w*|diferencia\w*|razona\w*|deduc\w+|concluy\w+"
                      r"|estrategia|plan de|que falta|cual(es)? (es|son) (mas|el mejor|la mejor)|resume y|interpreta\w*)", re.I)


def pide_razonar(mensaje: str) -> bool:
    """¿La pregunta pide análisis o razonamiento de varios pasos? (o es un pedido largo con varias partes)."""
    m = unicodedata.normalize("NFKD", (mensaje or "").lower()).encode("ascii", "ignore").decode()
    return bool(_RAZONAR.search(m)) or (len(m) > 350 and m.count("?") + m.count("\n") >= 2)


def _post(cx: dict, payload: dict, client: httpx.Client) -> dict:
    try:
        r = client.post(cx["base"] + "/chat/completions", json=payload,
                        headers={"Authorization": f"Bearer {cx['clave']}"})
    except httpx.TimeoutException:
        raise IaError(f"{cx['nombre']} no respondió a tiempo") from None
    except httpx.HTTPError as e:
        raise IaError(f"No se pudo conectar con {cx['nombre']} ({type(e).__name__}); ¿la red deja salir por HTTPS?") from None
    if r.status_code in (401, 403):
        raise IaError(f"{cx['nombre']} rechazó la clave de API")
    if r.status_code == 429:
        raise IaError(f"{cx['nombre']}: límite de uso o saldo agotado")
    if r.status_code >= 400:
        try:
            msg = (r.json().get("error") or {}).get("message", "") if isinstance(r.json(), dict) else ""
        except ValueError:
            msg = ""
        raise IaError(f"{cx['nombre']} respondió {r.status_code}: {str(msg)[:160]}")
    return r.json()


def probar(con, fernet) -> dict:
    """Una consulta mínima sin datos del equipo, para validar clave, modelo y salida a Internet."""
    cx = _conexion(con, fernet)
    with httpx.Client(timeout=30) as client:
        t0 = time.monotonic()
        j = _post(cx, {"model": cx["modelo"], "messages": [{"role": "user", "content": "Responde solo: ok"}]},
                  client)
    return {"ok": True, "proveedor": cx["nombre"], "modelo": j.get("model") or cx["modelo"],
            "segundos": round(time.monotonic() - t0, 1)}


def conversar(con, fernet, usuario: str, sistema: str, historial: list[dict], mensaje: str, tools: list[dict],
              run_tool, para_modelo=None, client: httpx.Client | None = None) -> dict:
    """Bucle de tool calling en formato OpenAI. run_tool(nombre, args) ejecuta aquí, con la misma compuerta.
    Devuelve {"respuesta", "acciones", "motor"}; lanza IaError con un motivo legible."""
    cx = _conexion(con, fernet)
    mk = Mascara(cx["anonimizar"])
    nota = ("\nRespondes a través de una IA externa conectada a Ivo. " +
            ("Los correos, RUT y teléfonos llegan como marcadores ([CORREO_1]…): úsalos tal cual, también en "
             "argumentos de herramientas; se restauran solos. " if mk.activa else ""))
    messages = [{"role": "system", "content": sistema + nota},
                *({"role": m["role"], "content": mk.ocultar(str(m.get("content", "")))} for m in historial),
                {"role": "user", "content": mk.ocultar(mensaje)}]
    acciones, tokens = [], 0
    own = client is None
    client = client or httpx.Client(timeout=120)
    try:
        for _ in range(MAX_ITER):
            if usadas_hoy(con) >= cx["limite_diario"]:
                raise IaError(f"Se alcanzó el tope diario de {cx['limite_diario']} consultas a la IA externa")
            _contar(con)
            t0 = time.monotonic()
            j = _post(cx, {"model": cx["modelo"], "messages": messages, "tools": tools}, client)
            tokens += int((j.get("usage") or {}).get("total_tokens") or 0)
            msg = (j.get("choices") or [{}])[0].get("message") or {}
            calls = msg.get("tool_calls") or []
            if not calls:
                texto = mk.mostrar((msg.get("content") or "").strip())
                db.audit(con, usuario, "ia_externa:consulta",
                         detalle=f"{cx['proveedor']} · {cx['modelo']} · {tokens} tokens · "
                                 f"{len(acciones)} herramienta(s) · {time.monotonic() - t0:.1f}s")
                return {"respuesta": texto or "La IA externa no devolvió texto.", "acciones": acciones,
                        "motor": cx["nombre"]}
            messages.append({"role": "assistant", "content": msg.get("content"), "tool_calls": calls})
            for c in calls:
                fn = c.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                nombre = fn.get("name", "")
                res = run_tool(nombre, mk.mostrar_args(args))
                acciones.append({"herramienta": nombre, "resultado": res})
                vista = para_modelo(nombre, res) if para_modelo else json.dumps(res, ensure_ascii=False, default=str)
                messages.append({"role": "tool", "tool_call_id": c.get("id", ""),
                                 "content": mk.ocultar(vista)[:MAX_TOOL_CHARS]})
        raise IaError("La IA externa no cerró la respuesta en pocos pasos")
    finally:
        if own:
            client.close()
