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
                         "ruido": re.compile(r["ruido"]), "max": int(r.get("max_cuerpo") or 4000)}
    return _CACHE[clave]


def clasificar(asunto: str, cuerpo: str, reglas: dict) -> dict:
    c = _compilar(reglas)
    a, b = _n(asunto), _n(cuerpo)[:c["max"]]
    texto = f"{a}\n{b}"
    if c["ruido"].search(texto):
        return {"tipo": "otro", "prioridad": "baja", "ticket": None}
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
