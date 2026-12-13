"""Preferencias por usuario (en el servidor: iguales en el PC y en el celular).
Temas y caras del orbe según design/ivo-temas.css (clases th-* y fc-* sobre .vo)."""
from __future__ import annotations

import json
import re
import sqlite3

TEMAS = [("noche", "Noche"), ("oceano", "Océano"), ("boreal", "Boreal"), ("atardecer", "Atardecer"),
         ("grafito", "Grafito"), ("claro", "Claro")]
CARAS = [("pildora", "Píldora"), ("anime", "Anime"), ("puntos", "Puntos"), ("robot", "Robot"),
         ("luz", "Luz líquida"), ("ondas", "Ondas"), ("aura", "Aura")]   # las 3 últimas: sin ojos (solo cliente Windows por ahora)
MODOS = ("oscuro", "claro", "sistema")
TRATOS = ("completo", "nombre", "apodo")     # «Diego Morales» | «Diego» | apodo
POSICIONES = ("abajo-derecha", "abajo-izquierda", "arriba-derecha", "arriba-izquierda")
GLOBOS = ("s", "m", "l")                      # Compacto | Normal | Grande
DEFAULTS = {
    "trato": "nombre", "apodo": "", "nombre_cuenta": "",
    "tema": "grafito", "modo": "oscuro", "cara": "pildora",
    "orbe_tam": 72, "posicion": "abajo-derecha", "globo_tam": "m", "aviso_seg": 15,
    # Recordatorios: evento agendado -> día anterior en la mañana y a media tarde (+ el mismo día)
    "rec_manana": "09:00", "rec_tarde": "15:30", "rec_mismo_dia": True,
    "olvido_horas": 48,                       # 0 = no avisar pendientes olvidados
    "presentado": False,                      # ya vio la presentación del primer uso
    "sonidos": True,                          # tonos suaves al llegar un aviso, enviar y aprobar
    "vida": True,                             # el orbe flotante mira el cursor, bosteza y se duerme
    "auto_min": 15,                           # segundos sin uso para minimizar el chat (0 = nunca)
}
OLVIDO_HORAS = (0, 24, 48, 72)


def nombre_de_cuenta(con: sqlite3.Connection, usuario: str) -> str:
    r = con.execute("SELECT nombre FROM colaboradores WHERE lower(correo)=?", (usuario.lower(),)).fetchone()
    if r and r["nombre"]:
        p = r["nombre"].split()
        # Planillas AIEP: "Nombre [Segundo] ApellidoP ApellidoM" -> "Nombre ApellidoP"
        corto = [p[0], p[-2]] if len(p) >= 4 else p[:2]
        return " ".join(w.capitalize() for w in corto)
    local = usuario.split("@")[0]
    return " ".join(x.capitalize() for x in re.split(r"[._-]+", local) if x) or usuario


def obtener(con: sqlite3.Connection, usuario: str) -> dict:
    r = con.execute("SELECT datos FROM preferencias WHERE usuario=?", (usuario,)).fetchone()
    datos = {**DEFAULTS, **(json.loads(r["datos"]) if r else {})}
    if not datos["nombre_cuenta"]:
        datos["nombre_cuenta"] = nombre_de_cuenta(con, usuario)
    return {"datos": datos, "primera_vez": r is None,
            "temas": [{"id": i, "nombre": n} for i, n in TEMAS], "caras": [{"id": i, "nombre": n} for i, n in CARAS]}


def _limpio(s, n: int) -> str:
    return re.sub(r"[\x00-\x1f<>]", "", str(s)).strip()[:n]


_ENUMS = {"trato": TRATOS, "tema": [t for t, _ in TEMAS], "cara": [c for c, _ in CARAS], "modo": MODOS,
          "posicion": POSICIONES, "globo_tam": GLOBOS}


def guardar(con: sqlite3.Connection, usuario: str, cambios: dict) -> dict:
    actual = obtener(con, usuario)["datos"]
    for k, v in cambios.items():
        if k not in DEFAULTS:
            raise ValueError(f"Preferencia desconocida: {k}")
        if k in _ENUMS and v not in _ENUMS[k]:
            raise ValueError(f"Valor inválido para {k}: {v}")
        if k == "orbe_tam":
            v = max(48, min(112, int(v)))
        elif k == "aviso_seg":
            v = max(5, min(60, int(v)))
        elif k in ("rec_manana", "rec_tarde"):
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(v)):
                raise ValueError(f"Hora inválida para {k}: {v} (usa HH:MM)")
        elif k == "olvido_horas":
            if int(v) not in OLVIDO_HORAS:
                raise ValueError("olvido_horas debe ser 0, 24, 48 o 72")
            v = int(v)
        elif k == "auto_min":
            v = 0 if int(v) <= 0 else max(10, min(300, int(v)))
        elif k in ("rec_mismo_dia", "presentado", "sonidos", "vida"):
            v = bool(v)
        elif k in ("apodo", "nombre_cuenta"):
            v = _limpio(v, 40)
        actual[k] = v
    if actual["trato"] == "apodo" and not actual["apodo"]:
        raise ValueError("Escribe el apodo")
    con.execute("INSERT INTO preferencias(usuario, datos) VALUES (?,?) ON CONFLICT(usuario) DO UPDATE SET "
                "datos=excluded.datos, actualizado_en=datetime('now')", (usuario, json.dumps(actual, ensure_ascii=False)))
    return obtener(con, usuario)


def trato(con: sqlite3.Connection, usuario: str) -> str:
    d = obtener(con, usuario)["datos"]
    if d["trato"] == "apodo" and d["apodo"]:
        return d["apodo"]
    return d["nombre_cuenta"] if d["trato"] == "completo" else d["nombre_cuenta"].split(" ")[0]
