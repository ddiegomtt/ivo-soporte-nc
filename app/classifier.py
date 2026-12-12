"""Clasifica correos entrantes en casos de soporte. Reglas deterministas primero; el LLM local
solo opina cuando las reglas no deciden. Nada sale del servidor."""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass

import httpx

from app.config import settings

log = logging.getLogger("jarvis.classifier")
TIPOS = ("cuenta", "ticket", "cambio", "asignacion", "devolucion", "prestamo", "baja", "otro")
ETIQUETA = {"cuenta": "Cuenta / acceso", "ticket": "Ticket", "cambio": "Solicitud de cambio",
            "asignacion": "Asignación de equipo", "devolucion": "Devolución", "prestamo": "Préstamo",
            "baja": "Baja / daño / robo", "otro": "Otro"}


def _n(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return " ".join(s.lower().split())


# (tipo, peso, regex sobre texto normalizado sin tildes)
REGLAS: list[tuple[str, int, re.Pattern]] = [(t, w, re.compile(r)) for t, w, r in [
    ("cuenta", 3, r"desbloque|cuenta bloquead|usuario bloquead|restablec\w* (la )?(clave|contrasena)|reset(eo)? de (clave|contrasena)"),
    ("cuenta", 2, r"contrasena|olvide (mi )?clave|no puedo (ingresar|entrar|acceder)|autenticador|\bmfa\b|doble factor"),
    ("cuenta", 2, r"(crear|creacion|habilitar|alta|deshabilitar) (de )?(una )?(cuenta|correo|usuario)"),
    ("ticket", 3, r"aranda|mesadeayuda|mesa de ayuda"),
    ("ticket", 2, r"(caso|ticket|requerimiento|incidente)\s*(n[o°ro.]*\s*|#\s*)?\d{4,}"),
    ("ticket", 1, r"se (le )?ha asignado|nuevo (caso|ticket|requerimiento)"),
    ("cambio", 3, r"solicitud de cambio|control de cambio|\brfc\b|cambio de equipo|reemplazo de equipo"),
    ("asignacion", 3, r"asignacion de equipo|entrega de equipo|nuevo ingreso|ingreso de colaborador|guia de despacho"),
    ("asignacion", 1, r"asignar (un )?(equipo|notebook|computador)|necesita (un )?(equipo|notebook)"),
    ("devolucion", 3, r"devolucion|desvinculacion|termino de contrato|finiquito"),
    ("prestamo", 3, r"prestamo|prestar (un )?(equipo|notebook)|equipo en prestamo"),
    ("baja", 3, r"dar de baja|informe (de )?baja|\brobo\b|hurto|siniestro|equipo danado|dano (del|en el) equipo"),
]]
_URGENTE = re.compile(r"urgente|lo antes posible|\basap\b|para hoy|inmediat")
_TICKET_N = re.compile(r"(?:caso|ticket|requerimiento|incidente)\s*(?:n[o°ro.]*\s*|#\s*)?(\d{4,})")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_NOISE = re.compile(r"newsletter|no-?reply.*(promo|marketing)|webinar|boletin|unsubscribe|desuscrib")


@dataclass
class Clasificacion:
    tipo: str
    prioridad: str
    confianza: float
    ticket_ref: str | None
    fuente: str              # reglas | llm | ninguna

    @property
    def relevante(self) -> bool:
        return self.tipo != "otro"


def por_reglas(asunto: str, cuerpo: str) -> Clasificacion:
    a, c = _n(asunto), _n(cuerpo)[:4000]
    texto = f"{a}\n{c}"
    if _NOISE.search(texto):
        return Clasificacion("otro", "baja", 0.9, None, "reglas")
    puntos: dict[str, int] = {}
    for tipo, peso, rx in REGLAS:
        if rx.search(a):
            puntos[tipo] = puntos.get(tipo, 0) + peso * 2      # el asunto pesa doble
        elif rx.search(c):
            puntos[tipo] = puntos.get(tipo, 0) + peso
    m = _TICKET_N.search(texto)
    ticket = m.group(1) if m else None
    if not puntos:
        return Clasificacion("otro", "normal", 0.0, ticket, "ninguna")
    orden = sorted(puntos.items(), key=lambda kv: kv[1], reverse=True)
    tipo, pts = orden[0]
    # Un aviso de Aranda sobre una cuenta bloqueada sigue siendo "cuenta": el ticket queda como referencia
    if tipo == "ticket" and len(orden) > 1 and orden[1][1] >= 3:
        tipo, pts = orden[1]
    segundo = orden[1][1] if len(orden) > 1 and orden[1][0] != tipo else 0
    conf = min(0.95, 0.45 + 0.1 * pts - 0.05 * segundo)
    prioridad = "urgente" if _URGENTE.search(texto) else ("alta" if tipo in ("cuenta", "baja") else "normal")
    return Clasificacion(tipo, prioridad, round(max(conf, 0.3), 2), ticket, "reglas")


PROMPT = """Clasifica este correo recibido por Soporte TI. Responde SOLO JSON:
{"tipo": uno de %s, "prioridad": "baja|normal|alta|urgente"}
"otro" si no es una tarea de soporte (difusión, informativo, personal).
Asunto: %s
Cuerpo: %s"""


def por_llm(asunto: str, cuerpo: str, client: httpx.Client | None = None) -> Clasificacion | None:
    own = client is None
    client = client or httpx.Client(timeout=90)
    try:
        r = client.post(f"{settings.ollama_url}/api/generate", json={
            "model": settings.llm_model, "prompt": PROMPT % (list(TIPOS), asunto[:300], cuerpo[:1500]),
            "format": "json", "stream": False, "think": False, "options": {"temperature": 0}})
        r.raise_for_status()
        j = json.loads(r.json().get("response", "{}"))
        tipo = j.get("tipo") if j.get("tipo") in TIPOS else "otro"
        pr = j.get("prioridad") if j.get("prioridad") in ("baja", "normal", "alta", "urgente") else "normal"
        return Clasificacion(tipo, pr, 0.6, None, "llm")
    except (httpx.HTTPError, ValueError) as e:
        log.warning("clasificador LLM no disponible: %s", e)
        return None
    finally:
        if own:
            client.close()


def clasificar(asunto: str, cuerpo: str, client: httpx.Client | None = None) -> Clasificacion:
    c = por_reglas(asunto, cuerpo)
    if c.fuente == "ninguna" and settings.classifier_llm:
        llm = por_llm(asunto, cuerpo, client)
        if llm:
            llm.ticket_ref = c.ticket_ref
            return llm
    return c


def correo_afectado(remitente: str, cuerpo: str) -> str:
    """El afectado suele ser el remitente; si el correo es de un sistema, el primer correo del cuerpo."""
    if remitente and not re.search(r"no-?reply|aranda|mesadeayuda|notific", remitente, re.I):
        return remitente.lower()
    m = _EMAIL.search(cuerpo or "")
    return m.group(0).lower() if m else (remitente or "").lower()


def reglas_para_agente() -> dict:
    """Las mismas reglas, en JSON, para que el agente Outlook del PC clasifique con el cuerpo completo
    y solo devuelva tipo y extracto corto (fuente única: este archivo)."""
    return {"v": 1, "reglas": [[t, w, rx.pattern] for t, w, rx in REGLAS], "urgente": _URGENTE.pattern,
            "ticket": _TICKET_N.pattern, "ruido": _NOISE.pattern, "max_cuerpo": 4000}
