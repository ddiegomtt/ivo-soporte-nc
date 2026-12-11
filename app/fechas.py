"""Fechas en español para comandos y recordatorios ("mañana 9:00", "15/12", "el lunes", "en 2 horas")."""
from __future__ import annotations

import os
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo(os.getenv("TZ_IVO", "America/Santiago"))
DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]


def ahora() -> datetime:
    return datetime.now(TZ)


def _sin_tildes(s: str) -> str:
    return s.lower().translate(str.maketrans("áéíóúüñ", "aeiouun"))


_HORA = re.compile(r"(?:a\s+las\s+|a\s+la\s+)?\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|hrs?|h)?\b")


_PARTE = re.compile(r"\b(?:en\s+la\s+|por\s+la\s+|a\s+la\s+)?(ma[nñ]ana|tarde|noche)\b|\b(?:al|a)\s+mediod[ií]a\b")
PARTES = {"manana": time(9, 0), "mañana": time(9, 0), "tarde": time(15, 30), "noche": time(20, 0), None: time(12, 0)}


def _hora(t: str) -> tuple[time | None, tuple[int, int] | None]:
    for m in _HORA.finditer(t):
        h, mi, suf = int(m.group(1)), int(m.group(2) or 0), m.group(3)
        if not (m.group(2) or suf or "a las" in m.group(0) or "a la" in m.group(0)):
            continue                                   # un número suelto no es una hora
        if suf == "pm" and h < 12:
            h += 12
        if suf == "am" and h == 12:
            h = 0
        if 0 <= h < 24 and 0 <= mi < 60:
            return time(h, mi), m.span()
    for m in _PARTE.finditer(t):                       # "en la tarde", "al mediodía"
        if m.group(1) and m.group(1) != "tarde" and not m.group(0).split()[0] in ("en", "por", "a"):
            continue                                   # "mañana" suelto es el día, no la mañana
        if m.group(1) == "tarde" or m.group(1) is None or m.group(0) != m.group(1):
            return PARTES[m.group(1)], m.span()
    return None, None


def interpretar(texto: str, base: datetime | None = None) -> tuple[date | None, time | None, str]:
    """Devuelve (fecha, hora, resto_del_texto). fecha None si no se reconoce ninguna."""
    base = base or ahora()
    t = " " + _sin_tildes(texto) + " "
    orig = " " + texto + " "
    d: date | None = None

    def quitar(m):
        nonlocal t, orig
        t = t[:m.start()] + " " + t[m.end():]
        orig = orig[:m.start()] + " " + orig[m.end():]

    if m := re.search(r"\ben\s+(\d+)\s+(minutos?|min|horas?|h|dias?)\b", t):
        n, u = int(m.group(1)), m.group(2)
        delta = timedelta(minutes=n) if u.startswith("min") else timedelta(hours=n) if u.startswith("h") else timedelta(days=n)
        quitar(m)
        dt = base + delta
        return dt.date(), (dt.time().replace(second=0, microsecond=0) if not u.startswith("d") else None), " ".join(orig.split())
    if m := re.search(r"\bpasado\s+manana\b(?!\s+en\s+la)|\bpasado\s+manana\b", t):
        d = base.date() + timedelta(days=2); quitar(m)
    elif m := re.search(r"(?<!la\s)\bmanana\b", t):
        d = base.date() + timedelta(days=1); quitar(m)
    elif m := re.search(r"\bhoy\b", t):
        d = base.date(); quitar(m)
    elif m := re.search(r"\b(?:el\s+)?(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", t):
        dd, mm, yy = int(m.group(1)), int(m.group(2)), m.group(3)
        y = (int(yy) + 2000 if yy and len(yy) == 2 else int(yy)) if yy else base.year
        try:
            d = date(y, mm, dd)
            if not yy and d < base.date():
                d = date(y + 1, mm, dd)
            quitar(m)
        except ValueError:
            d = None
    elif m := re.search(r"\b(?:el\s+)?(\d{1,2})\s+de\s+(" + "|".join(MESES) + r")(?:\s+(?:de\s+)?(\d{4}))?\b", t):
        dd, mm = int(m.group(1)), MESES.index(m.group(2)) + 1
        y = int(m.group(3)) if m.group(3) else base.year
        try:
            d = date(y, mm, dd)
            if not m.group(3) and d < base.date():
                d = date(y + 1, mm, dd)
            quitar(m)
        except ValueError:
            d = None
    elif m := re.search(r"\b(?:el\s+|este\s+|proximo\s+)?(" + "|".join(DIAS) + r")\b", t):
        dif = (DIAS.index(m.group(1)) - base.weekday()) % 7 or 7
        d = base.date() + timedelta(days=dif); quitar(m)
    h, span = _hora(t)
    if h:
        orig = orig[:span[0]] + " " + orig[span[1]:]   # t y orig tienen el mismo largo (tildes 1:1)
        if d is None:
            d = base.date() if datetime.combine(base.date(), h, TZ) > base else base.date() + timedelta(days=1)
    return d, h, " ".join(orig.split())


def iso(d: date, h: time) -> str:
    return datetime.combine(d, h, TZ).isoformat(timespec="minutes")


def legible(dt_iso: str) -> str:
    dt = datetime.fromisoformat(dt_iso).astimezone(TZ)
    hoy = ahora().date()
    dia = "hoy" if dt.date() == hoy else "mañana" if dt.date() == hoy + timedelta(days=1) else \
        f"{['lun', 'mar', 'mié', 'jue', 'vie', 'sáb', 'dom'][dt.weekday()]} {dt:%d/%m}"
    return f"{dia} {dt:%H:%M}"
