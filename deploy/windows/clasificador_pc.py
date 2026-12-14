"""Clasificación de correos en el PC del usuario (agente Outlook) con las reglas que manda el servidor.

Copia exacta de la lógica de app/classifier.por_reglas: el servidor envía los patrones en cada búsqueda de
resumen, así que no hay que reinstalar el agente cuando cambian. Lee el cuerpo completo (hasta 4000 caracteres)
en el PC y al servidor solo viaja el tipo, la prioridad y un extracto corto."""
from __future__ import annotations

import re
import unicodedata

_CACHE: dict = {}


def _n(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return " ".join(s.lower().split())


def _compilar(r: dict) -> dict:
    clave = repr(r)
    if clave not in _CACHE:
        _CACHE.clear()
        _CACHE[clave] = {"reglas": [(t, int(w), re.compile(p)) for t, w, p in r["reglas"]],
                         "urgente": re.compile(r["urgente"]), "ticket": re.compile(r["ticket"]),
                         "ruido": re.compile(r["ruido"]), "max": int(r.get("max_cuerpo") or 4000),
                         # servidores anteriores a v0.24 no mandan "naturaleza": entonces no se calcula
                         "nat": {k: re.compile(p, re.M | re.I if k == "cita" else 0)
                                 for k, p in (r.get("naturaleza") or {}).items()}}
    return _CACHE[clave]


def _naturaleza(asunto: str, cuerpo: str, tipo: str, x: dict) -> str:
    """Copia de app/classifier.naturaleza."""
    m = x["cita"].search(cuerpo or "")
    a, b = _n(asunto), _n((cuerpo or "")[:m.start()] if m else (cuerpo or ""))[:1500]
    t = f"{a}\n{b}"
    req, con = len(x["req"].findall(t)), len(x["consulta"].findall(t))
    if x["informativo"].search(t) and not req and not con:
        return "informativo"
    if (m := x["resuelto"].search(b)) and not x["req"].search(b[m.end():]):
        return "resuelto"
    if x["seguimiento"].search(t):
        return "seguimiento"
    if con > req:
        return "consulta"
    if req or tipo != "otro":
        return "requerimiento"
    return "informativo"


def clasificar(asunto: str, cuerpo: str, reglas: dict) -> dict:
    d = _clasificar(asunto, cuerpo, reglas)
    x = _compilar(reglas)["nat"]
    if x:
        d["naturaleza"] = "informativo" if d.pop("_ruido", False) else _naturaleza(asunto, cuerpo, d["tipo"], x)
        if d["naturaleza"] == "consulta" and d["prioridad"] == "normal":
            d["prioridad"] = "baja"
    d.pop("_ruido", None)
    return d


def _clasificar(asunto: str, cuerpo: str, reglas: dict) -> dict:
    c = _compilar(reglas)
    a, b = _n(asunto), _n(cuerpo)[:c["max"]]
    texto = f"{a}\n{b}"
    if c["ruido"].search(texto):
        return {"tipo": "otro", "prioridad": "baja", "ticket": None, "_ruido": True}
    puntos: dict[str, int] = {}
    for tipo, peso, rx in c["reglas"]:
        if rx.search(a):
            puntos[tipo] = puntos.get(tipo, 0) + peso * 2
        elif rx.search(b):
            puntos[tipo] = puntos.get(tipo, 0) + peso
    m = c["ticket"].search(texto)
    ticket = m.group(1) if m else None
    if not puntos:
        return {"tipo": "otro", "prioridad": "normal", "ticket": ticket}
    orden = sorted(puntos.items(), key=lambda kv: kv[1], reverse=True)
    tipo = orden[0][0]
    if tipo == "ticket" and len(orden) > 1 and orden[1][1] >= 3:
        tipo = orden[1][0]
    prioridad = "urgente" if c["urgente"].search(texto) else ("alta" if tipo in ("cuenta", "baja") else "normal")
    return {"tipo": tipo, "prioridad": prioridad, "ticket": ticket}
