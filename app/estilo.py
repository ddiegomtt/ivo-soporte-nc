"""Cómo habla cada usuario, para que IVO le responda en el mismo tono (por usuario, local, sin el modelo).

Se aprende de cada mensaje con medias móviles: informalidad, humor, emojis, largo de frase y modismos.
Solo guarda contadores y una lista corta de modismos de una lista blanca (nunca el texto de los mensajes)."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime

ALFA = 0.15                                   # peso de cada mensaje nuevo en la media móvil
MIN_MUESTRAS = 3                              # antes de esto no se ajusta el tono

# Modismos chilenos/cotidianos que IVO puede devolver (lista blanca: nada ofensivo)
MODISMOS = ["po", "cachai", "bacán", "filete", "al tiro", "wena", "buena", "dale", "hermano", "compa", "socio",
            "pega", "cuático", "la raja", "fome", "igual", "obvio", "sipo", "nopo", "ya po", "ctm", "weón", "weon",
            "buenísimo", "genial", "de una", "tranqui", "suave", "crack", "máquina", "jefe", "jefazo"]
_NO_REPETIR = {"ctm", "weón", "weon"}         # se cuentan como informalidad pero IVO no los usa
_RISA = re.compile(r"(?i)\b(ja(ja)+|je(je)+|ji(ji)+|js(js)+|xd+|lol|jaj)\b|😂|🤣|😅|😆")
_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")
_INFORMAL = re.compile(r"(?i)\b(wena|weno|po|cachai|xq|q|k|pq|tb|tmb|bacán|bacan|filete|al tiro|sipo|nopo|ctm|"
                       r"we[oó]n|hermano|compa|socio|dale|oe|oye|ya po|igual|cuático|cuatico|la raja|fome|tranqui)\b")


def _tabla(con: sqlite3.Connection) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS estilo_usuario(
        usuario TEXT PRIMARY KEY, muestras INTEGER NOT NULL DEFAULT 0, informal REAL NOT NULL DEFAULT 0,
        humor REAL NOT NULL DEFAULT 0, emojis REAL NOT NULL DEFAULT 0, largo REAL NOT NULL DEFAULT 0,
        modismos TEXT NOT NULL DEFAULT '{}', actualizado TEXT)""")


def _rasgos(texto: str) -> dict:
    t = texto.strip()
    sin_mayus = t == t.lower() and any(c.isalpha() for c in t)
    sin_punto = not re.search(r"[.¿¡]", t)
    informal = min(1.0, len(_INFORMAL.findall(t)) * 0.5 + (0.25 if sin_mayus else 0) + (0.15 if sin_punto else 0))
    return {"informal": informal, "humor": 1.0 if _RISA.search(t) else 0.0,
            "emojis": 1.0 if _EMOJI.search(t) else 0.0, "largo": float(len(t.split()))}


def aprender(con: sqlite3.Connection, usuario: str, texto: str) -> None:
    """Actualiza el perfil con un mensaje del usuario (los comandos / no cuentan)."""
    texto = (texto or "").strip()
    if not texto or texto.startswith("/") or len(texto) > 2000:
        return
    _tabla(con)
    r = con.execute("SELECT * FROM estilo_usuario WHERE usuario=?", (usuario,)).fetchone()
    n = r["muestras"] if r else 0
    act = {k: (r[k] if r else 0.0) for k in ("informal", "humor", "emojis", "largo")}
    nuevo = _rasgos(texto)
    a = max(ALFA, 1 / (n + 1))                # los primeros mensajes pesan más
    for k in act:
        act[k] = act[k] * (1 - a) + nuevo[k] * a
    mods = json.loads(r["modismos"]) if r else {}
    bajo = texto.lower()
    for m in MODISMOS:
        if re.search(rf"(?<!\w){re.escape(m)}(?!\w)", bajo):
            mods[m] = mods.get(m, 0) + 1
    mods = dict(sorted(mods.items(), key=lambda x: -x[1])[:12])
    con.execute("""INSERT INTO estilo_usuario(usuario,muestras,informal,humor,emojis,largo,modismos,actualizado)
        VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(usuario) DO UPDATE SET muestras=excluded.muestras,informal=excluded.informal,
        humor=excluded.humor,emojis=excluded.emojis,largo=excluded.largo,modismos=excluded.modismos,actualizado=excluded.actualizado""",
                (usuario, n + 1, act["informal"], act["humor"], act["emojis"], act["largo"],
                 json.dumps(mods, ensure_ascii=False), datetime.now().isoformat(timespec="seconds")))


def perfil(con: sqlite3.Connection, usuario: str) -> dict | None:
    _tabla(con)
    r = con.execute("SELECT * FROM estilo_usuario WHERE usuario=?", (usuario,)).fetchone()
    if not r:
        return None
    return {"muestras": r["muestras"], "informal": round(r["informal"], 2), "humor": round(r["humor"], 2),
            "emojis": round(r["emojis"], 2), "largo": round(r["largo"], 1), "modismos": json.loads(r["modismos"])}


def instruccion(con: sqlite3.Connection, usuario: str) -> str:
    """Una o dos frases para el prompt del sistema con el tono que conviene a este usuario."""
    p = perfil(con, usuario)
    if not p or p["muestras"] < MIN_MUESTRAS:
        return "Tono: cercano y cálido, como un compañero del equipo; natural, sin formalidades de más."
    partes = []
    if p["informal"] >= 0.45:
        partes.append("te escribe relajado y cotidiano: háblale igual de suelto, como un amigo del equipo")
    elif p["informal"] >= 0.2:
        partes.append("te escribe cercano pero ordenado: responde cercano y claro")
    else:
        partes.append("te escribe más formal: responde amable y ordenado, sin modismos")
    if p["humor"] >= 0.25:
        partes.append("le gusta bromear: puedes soltar una broma corta o seguirle el juego, sin perder el hilo")
    if p["emojis"] >= 0.3:
        partes.append("usa emojis: puedes usar uno de vez en cuando")
    usar = [m for m in p["modismos"] if m not in _NO_REPETIR][:5]
    if usar and p["informal"] >= 0.2:
        partes.append("palabras suyas que puedes usar con naturalidad: " + ", ".join(usar))
    partes.append("frases cortas" if p["largo"] < 8 else "puedes extenderte un poco si hace falta")
    return "Tono con este usuario: " + "; ".join(partes) + "."
