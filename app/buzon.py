"""Búsqueda en el correo de Outlook del usuario, a pedido del chat.

El correo no se copia al servidor: el chat deja una búsqueda en cola, el agente Outlook del PC del usuario (COM,
su propia sesión M365) la ejecuta en Bandeja de entrada (con subcarpetas) y Enviados, y devuelve hasta 15
coincidencias con un extracto. El resultado se lee una vez y se borra. Todo queda en la red interna y el modelo
local; los extractos pasan por redact_secrets (sin contraseñas, tokens ni RUT).

También guarda el último informe de apps de Microsoft 365 instaladas en cada PC (lo envía la app de Windows)."""
from __future__ import annotations

import json
import re
import time
import uuid
from datetime import date, datetime, timedelta

from app import fechas
from app.security import redact_secrets

ESPERA_SEG = 60          # para que el agente tome la búsqueda (la revisa cada 2 s)
ESPERA_TRABAJO = 150     # si ya la tomó, cuánto más espera a que termine (500 correos por COM tardan; la app corta a los 4 min)
DIAG_PS = ("Get-ScheduledTask -TaskPath '\\IVO\\' | Get-ScheduledTaskInfo | Format-Table TaskName,LastRunTime,LastTaskResult; "
           "Get-Process ivo-agentes,OUTLOOK,olk -ErrorAction SilentlyContinue | Format-Table Name,Id,StartTime; "
           "Get-Content \"$env:LOCALAPPDATA\\IVO\\agente-outlook.log\" -Tail 25")
# shortcut: última conexión del agente en memoria (un solo proceso uvicorn); se pierde al reiniciar el servidor.
_VISTO: dict[str, float] = {}
MAX_RESULTADOS = 15
MAX_RESUMEN = 500
DIAS_DEFECTO = 120
_PALABRAS_VACIAS = set("""a al algo alguna algun algún ayer anteayer antes busca buscame búscame buscar busques correo correos
cual cuál cuales cuáles da dame de del desde dia día dias días dice dijo el ella en entre era es esa ese eso esta este
esto hay hoy info informacion información la las le lee leer lo los mail mails me mi mis mira mostrar muestra outlook
para pasada pasado por que qué quien quién revisa revisame revísame revisar se semana sobre su sus te tengo tiene
todo todos tu un una uno unos ver y ya bandeja llego llegó llegaron enviado enviados envie envié mande mandé mes
ultimo último ultimos últimos ultima última hasta hace con sin cuando cuándo correo electronico electrónico""".split())
_DIAS = fechas.DIAS
_VACIAS = {p.lower().translate(str.maketrans("áéíóúüñ", "aeiouun")) for p in _PALABRAS_VACIAS}


def _sin_tildes(s: str) -> str:
    return s.lower().translate(str.maketrans("áéíóúüñ", "aeiouun"))


def rango(texto: str, hoy: date | None = None) -> tuple[date | None, date | None]:
    """Rango de fechas en pasado: «ayer», «anteayer», «hoy», «esta semana», «la semana pasada», «este mes»,
    «últimos 5 días», «hace 3 días», «el lunes» (el último), «15/12», «3 de diciembre»."""
    hoy = hoy or fechas.ahora().date()
    t = " " + _sin_tildes(texto or "") + " "
    if re.search(r"\banteayer\b", t):
        d = hoy - timedelta(days=2); return d, d
    if re.search(r"\bayer\b", t):
        d = hoy - timedelta(days=1); return d, d
    if re.search(r"\bhoy\b", t):
        return hoy, hoy
    if m := re.search(r"\bhace\s+(\d+)\s+dias?\b", t):
        d = hoy - timedelta(days=int(m.group(1))); return d, d
    if m := re.search(r"\bultim[oa]s?\s+(\d+)\s+dias?\b", t):
        return hoy - timedelta(days=int(m.group(1))), hoy
    if re.search(r"\bsemana\s+pasada\b", t):
        ini = hoy - timedelta(days=hoy.weekday() + 7); return ini, ini + timedelta(days=6)
    if re.search(r"\b(esta|la)\s+semana\b", t):
        return hoy - timedelta(days=hoy.weekday()), hoy
    if re.search(r"\bmes\s+pasado\b", t):
        fin = hoy.replace(day=1) - timedelta(days=1); return fin.replace(day=1), fin
    if re.search(r"\beste\s+mes\b", t):
        return hoy.replace(day=1), hoy
    if m := re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", t):
        y = m.group(3)
        y = (int(y) + 2000 if len(y) == 2 else int(y)) if y else hoy.year
        try:
            d = date(y, int(m.group(2)), int(m.group(1)))
            if not m.group(3) and d > hoy:
                d = date(y - 1, d.month, d.day)
            return d, d
        except ValueError:
            pass
    if m := re.search(r"\b(\d{1,2})\s+de\s+(" + "|".join(fechas.MESES) + r")\b", t):
        try:
            d = date(hoy.year, fechas.MESES.index(m.group(2)) + 1, int(m.group(1)))
            if d > hoy:
                d = date(hoy.year - 1, d.month, d.day)
            return d, d
        except ValueError:
            pass
    if m := re.search(r"\b(?:el\s+|este\s+)?(" + "|".join(_DIAS) + r")(?:\s+pasado)?\b", t):
        dif = (hoy.weekday() - _DIAS.index(m.group(1))) % 7 or 7
        d = hoy - timedelta(days=dif); return d, d
    return None, None


def terminos(texto: str) -> str:
    """Palabras útiles para buscar (sin muletillas ni fechas): «correos de ayer sobre la COM 1234» → «COM 1234»."""
    t = re.sub(r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b", " ", texto or "")
    fuera = _VACIAS | set(_DIAS) | set(fechas.MESES)
    out = [p.strip(".-") for p in re.findall(r"[\wáéíóúüñÁÉÍÓÚÑ@.\-]+", t)]
    out = [p for p in out if len(p) > 1 and _sin_tildes(p) not in fuera and not re.fullmatch(r"\d{1,2}", p)]
    return " ".join(out[:6])


def encolar(con, usuario: str, texto: str = "", desde: date | None = None, hasta: date | None = None,
            carpeta: str = "todos", maximo: int = MAX_RESULTADOS, clasificar: bool = False) -> str:
    bid = uuid.uuid4().hex[:12]
    if desde is None and hasta is None:
        desde = fechas.ahora().date() - timedelta(days=DIAS_DEFECTO)
    consulta = {"texto": (texto or "").strip()[:200], "desde": desde.isoformat() if desde else None,
                "hasta": hasta.isoformat() if hasta else None, "carpeta": carpeta if carpeta in ("entrada", "enviados", "todos") else "todos",
                "max": max(1, min(int(maximo), MAX_RESUMEN))}
    if clasificar:                       # el PC clasifica con el cuerpo completo y devuelve solo tipo + extracto corto
        from app.classifier import reglas_para_agente
        consulta["reglas"] = reglas_para_agente()
    con.execute("DELETE FROM busquedas_correo WHERE creado_en < datetime('now','-1 hour')")
    con.execute("INSERT INTO busquedas_correo(id, usuario, consulta, estado) VALUES (?,?,?, 'pendiente')",
                (bid, usuario, json.dumps(consulta)))
    return bid


def pendientes(con, usuario: str) -> list[dict]:
    """Para el agente Outlook del PC del usuario; las toma (pasan a «en_curso»)."""
    _VISTO[usuario] = time.time()
    filas = con.execute("SELECT id, consulta FROM busquedas_correo WHERE usuario=? AND estado='pendiente' "
                        "AND creado_en >= datetime('now','-2 minutes') ORDER BY creado_en", (usuario,)).fetchall()
    for f in filas:
        con.execute("UPDATE busquedas_correo SET estado='en_curso' WHERE id=?", (f["id"],))
    return [{"id": f["id"], **json.loads(f["consulta"])} for f in filas]


def _limpio(r: dict) -> dict:
    return {"fecha": str(r.get("fecha", ""))[:16], "carpeta": str(r.get("carpeta", ""))[:40],
            "de": str(r.get("de", ""))[:120], "para": str(r.get("para", ""))[:200],
            "asunto": redact_secrets(str(r.get("asunto", "")))[:200],
            "extracto": redact_secrets(re.sub(r"\s+", " ", str(r.get("extracto", ""))))[:600],
            "adjuntos": int(r.get("adjuntos") or 0), **_tipo(r)}


def _tipo(r: dict) -> dict:
    from app.classifier import TIPOS
    if r.get("tipo") not in TIPOS:
        return {}
    t = str(r.get("ticket") or "")
    return {"tipo": r["tipo"], "prioridad": r.get("prioridad") if r.get("prioridad") in ("baja", "normal", "alta", "urgente") else "normal",
            "ticket": t[:20] if t.isdigit() else None}


def responder(con, usuario: str, bid: str, resultados: list[dict], error: str = "") -> bool:
    f = con.execute("SELECT usuario FROM busquedas_correo WHERE id=?", (bid,)).fetchone()
    if not f or f["usuario"] != usuario:
        return False
    datos = {"error": error[:300]} if error else {"resultados": [_limpio(r) for r in resultados[:MAX_RESUMEN]]}
    con.execute("UPDATE busquedas_correo SET estado='lista', resultado=? WHERE id=?", (json.dumps(datos, ensure_ascii=False), bid))
    return True


def esperar(con, bid: str, segundos: float = ESPERA_SEG, paso: float = 0.5, trabajo: float = ESPERA_TRABAJO) -> dict:
    """Resultado del agente. Si el agente ya tomó la búsqueda («en_curso») se le da `trabajo` s más.
    Si no llegó: {"sin_respuesta": "pendiente"} (nunca la tomó) o {"sin_respuesta": "en_curso"} (no terminó)."""
    fin, extendido, estado = time.monotonic() + segundos, False, "pendiente"
    while time.monotonic() < fin:
        f = con.execute("SELECT estado, resultado FROM busquedas_correo WHERE id=?", (bid,)).fetchone()
        if f and f["estado"] == "lista":
            con.execute("DELETE FROM busquedas_correo WHERE id=?", (bid,))   # se lee una vez: el correo no queda guardado
            return json.loads(f["resultado"] or "{}")
        if f and f["estado"] == "en_curso" and not extendido:
            fin, extendido, estado = time.monotonic() + trabajo, True, "en_curso"
        time.sleep(paso)
    con.execute("DELETE FROM busquedas_correo WHERE id=?", (bid,))
    return {"sin_respuesta": estado}


def sin_respuesta(usuario: str, estado: str, trabajo: float = ESPERA_TRABAJO) -> str:
    """Causa concreta de que el agente no contestara, con el comando de diagnóstico para el PC."""
    if estado == "en_curso":
        return (f"El agente de Outlook recibió la búsqueda pero no terminó en {int(trabajo)} s (demasiados correos u "
                "Outlook ocupado). Prueba con un período más corto, p. ej. «correos de ayer».")
    visto = _VISTO.get(usuario)
    if visto and time.time() - visto < 30:
        causa = "El agente de Outlook está conectado pero no tomó la búsqueda (puede estar ocupado con Outlook)."
    elif visto:
        causa = (f"El agente de Outlook de tu PC no se conecta desde las {datetime.fromtimestamp(visto, fechas.TZ):%H:%M}: "
                 "el PC está apagado, sin sesión de Windows o el proceso ivo-agentes se detuvo.")
    else:
        causa = ("El agente de Outlook de tu PC no se ha conectado al servidor: la tarea IVO\\Outlook no está corriendo, "
                 "su clave no es válida o el PC no llega al servidor.")
    return (causa + " Para reiniciarlo: Start-ScheduledTask -TaskPath '\\IVO\\' -TaskName 'Outlook'. "
            "Diagnóstico en PowerShell: " + DIAG_PS)


def buscar(con, usuario: str, texto: str = "", cuando: str = "", carpeta: str = "todos", espera: float = ESPERA_SEG,
           maximo: int = MAX_RESULTADOS, clasificar: bool = False) -> dict:
    desde, hasta = rango(cuando) if cuando else (None, None)
    bid = encolar(con, usuario, texto, desde, hasta, carpeta, maximo, clasificar)
    r = esperar(con, bid, espera)
    periodo = (f"{desde:%d/%m}" + (f" al {hasta:%d/%m}" if hasta and hasta != desde else "")) if desde else f"últimos {DIAS_DEFECTO} días"
    if "sin_respuesta" in r:
        return {"error": sin_respuesta(usuario, r["sin_respuesta"]), "periodo": periodo}
    if r.get("error"):
        return {"error": "Outlook: " + r["error"], "periodo": periodo}
    res = r.get("resultados", [])
    return {"periodo": periodo, "busqueda": texto or "(todo)", "carpeta": carpeta, "total": len(res), "correos": res}


# --- Resumen de muchos correos: lo clasifica el código (reglas), no el modelo ----------
GRUPOS = [("asignacion", "Asignaciones"), ("devolucion", "Devoluciones"), ("cambio", "Cambios de equipo"),
          ("prestamo", "Préstamos"), ("cuenta", "Cuentas y contraseñas"), ("baja", "Bajas y daños"),
          ("ticket", "Tickets"), ("otro", "Otros")]


def resumen(con, usuario: str, texto: str = "", cuando: str = "", carpeta: str = "todos",
            espera: float = ESPERA_SEG, maximo: int = MAX_RESUMEN) -> dict:
    """Hasta 500 correos agrupados por tipo de solicitud con las mismas reglas que crean los casos. Los clasifica el
    agente del PC (cuerpo completo, la carga queda en el PC); si el agente es antiguo, el servidor con el extracto."""
    from app.classifier import por_reglas
    r = buscar(con, usuario, texto, cuando, carpeta, espera, maximo, clasificar=True)
    if r.get("error"):
        return r
    grupos: dict[str, list] = {k: [] for k, _ in GRUPOS}
    quien = "pc" if r["correos"] and all(c.get("tipo") for c in r["correos"]) else "servidor"
    for c in r["correos"]:
        if not c.get("tipo"):
            cl = por_reglas(c.get("asunto", ""), c.get("extracto", ""))
            c = {**c, "tipo": cl.tipo, "prioridad": cl.prioridad, "ticket": cl.ticket_ref}
        grupos[c["tipo"] if c["tipo"] in grupos else "otro"].append(c)
    return {**{k: v for k, v in r.items() if k != "correos"}, "clasifico": quien,
            "grupos": [{"tipo": k, "nombre": n, "total": len(grupos[k]), "correos": grupos[k]} for k, n in GRUPOS if grupos[k]],
            "urgentes": sum(1 for g in grupos.values() for c in g if c["prioridad"] == "urgente")}


def texto_resumen(res: dict, destacados: int = 3) -> str:
    """Resumen en texto (para el modelo o, si no responde, para el usuario)."""
    if res.get("error"):
        return res["error"]
    if not res.get("grupos"):
        return f"No encontré correos ({res.get('periodo', '')})."
    out = [f"{res['total']} correo(s) · {res.get('periodo')}" + (f" · {res['urgentes']} urgente(s)" if res.get("urgentes") else "")]
    for g in res["grupos"]:
        out.append(f"{g['nombre']}: {g['total']}")
        if g["tipo"] == "otro":
            continue
        for c in g["correos"][:destacados]:
            de = (c.get("de") or "").split("<")[0].strip()
            out.append(f"  • {c.get('fecha', '')[5:16]} · {de[:40]} · {c.get('asunto', '')[:80]}")
    return "\n".join(out)


# --- Apps de Microsoft 365 del PC -------------------------------------------------
def guardar_equipo(con, usuario: str, equipo: str, datos: dict) -> None:
    con.execute("INSERT INTO equipos_pc(usuario, equipo, datos, actualizado_en) VALUES (?,?,?, datetime('now')) "
                "ON CONFLICT(usuario, equipo) DO UPDATE SET datos=excluded.datos, actualizado_en=excluded.actualizado_en",
                (usuario, equipo[:80], json.dumps(datos, ensure_ascii=False)[:60000]))


def apps_equipo(con, usuario: str, equipo: str = "") -> dict:
    q = "SELECT equipo, datos, actualizado_en FROM equipos_pc WHERE usuario=?"
    args: list = [usuario]
    if equipo:
        q += " AND lower(equipo) LIKE ?"
        args.append(f"%{equipo.lower()}%")
    filas = con.execute(q + " ORDER BY actualizado_en DESC LIMIT 5", args).fetchall()
    if not filas:
        return {"error": "Aún no tengo el informe de apps de tu PC. Abre IVO en ese equipo (se envía solo al iniciar)."}
    return {"equipos": [{"equipo": f["equipo"], "revisado": f["actualizado_en"], **json.loads(f["datos"])} for f in filas]}
