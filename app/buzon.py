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
ultimo último ultimos últimos ultima última hasta hace con sin cuando cuándo correo electronico electrónico
año años atras atrás aqui aquí meses dos tres seis doce capacidad""".split())
_DIAS = fechas.DIAS
_VACIAS = {p.lower().translate(str.maketrans("áéíóúüñ", "aeiouun")) for p in _PALABRAS_VACIAS}


def _sin_tildes(s: str) -> str:
    return s.lower().translate(str.maketrans("áéíóúüñ", "aeiouun"))


def rango(texto: str, hoy: date | None = None) -> tuple[date | None, date | None]:
    """Rango de fechas en pasado: «ayer», «anteayer», «hoy», «esta semana», «la semana pasada», «este mes»,
    «últimos 5 días», «hace 3 días», «el lunes» (el último), «15/12», «3 de diciembre»."""
    hoy = hoy or fechas.ahora().date()
    t = " " + _sin_tildes(texto or "") + " "
    # períodos largos (van a revisión en segundo plano): «último año», «un año atrás», «últimos 6 meses», «este año»
    if re.search(r"\b(el\s+)?ano\s+pasado\b", t):
        return date(hoy.year - 1, 1, 1), date(hoy.year - 1, 12, 31)
    if re.search(r"\beste\s+ano\b", t):
        return date(hoy.year, 1, 1), hoy
    if m := re.search(r"\b(?:ultim[oa]s?|hace|desde\s+hace)\s+(\d+|un|una|dos|tres|seis|doce)?\s*(mes|meses|ano|anos)\b"
                      r"|\b(\d+|un|una|dos|tres|seis|doce)\s+(mes|meses|ano|anos)\s+atras\b", t):
        n, unidad = (m.group(1), m.group(2)) if m.group(2) else (m.group(3), m.group(4))
        n = {"un": 1, "una": 1, "dos": 2, "tres": 3, "seis": 6, "doce": 12, None: 1}.get(n) or int(n)
        dias = n * (365 if unidad.startswith("ano") else 30)
        return hoy - timedelta(days=min(dias, 3 * 365)), hoy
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
    _limpiar(con)
    con.execute("INSERT INTO busquedas_correo(id, usuario, consulta, estado) VALUES (?,?,?, 'pendiente')",
                (bid, usuario, json.dumps(consulta)))
    return bid


def _limpiar(con) -> None:
    con.execute("DELETE FROM busquedas_correo WHERE creado_en < datetime('now','-1 day') OR "
                "(creado_en < datetime('now','-1 hour') AND consulta NOT LIKE '%\"modo\": \"barrido\"%')")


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
    from app.classifier import NATURALEZAS, TIPOS
    if r.get("tipo") not in TIPOS:
        return {}
    t = str(r.get("ticket") or "")
    return {"tipo": r["tipo"], "prioridad": r.get("prioridad") if r.get("prioridad") in ("baja", "normal", "alta", "urgente") else "normal",
            "ticket": t[:20] if t.isdigit() else None,
            **({"naturaleza": r["naturaleza"]} if r.get("naturaleza") in NATURALEZAS else {})}


def responder(con, usuario: str, bid: str, resultados: list[dict], error: str = "", resumen: dict | None = None) -> bool:
    f = con.execute("SELECT usuario, consulta FROM busquedas_correo WHERE id=?", (bid,)).fetchone()
    if not f or f["usuario"] != usuario:
        return False
    if json.loads(f["consulta"]).get("modo") == "barrido":
        return _terminar_revision(con, usuario, bid, error, resumen)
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
    from app.classifier import NATURALEZAS, naturaleza, por_reglas
    r = buscar(con, usuario, texto, cuando, carpeta, espera, maximo, clasificar=True)
    if r.get("error"):
        return r
    grupos: dict[str, list] = {k: [] for k, _ in GRUPOS}
    quien = "pc" if r["correos"] and all(c.get("tipo") for c in r["correos"]) else "servidor"
    for c in r["correos"]:
        if not c.get("tipo"):
            cl = por_reglas(c.get("asunto", ""), c.get("extracto", ""))
            c = {**c, "tipo": cl.tipo, "prioridad": cl.prioridad, "ticket": cl.ticket_ref, "naturaleza": cl.naturaleza}
        elif not c.get("naturaleza"):                    # agente anterior a v0.24: con el extracto
            c = {**c, "naturaleza": naturaleza(c.get("asunto", ""), c.get("extracto", ""), c["tipo"])}
        grupos[c["tipo"] if c["tipo"] in grupos else "otro"].append(c)
    # Lo que pide acción primero dentro de cada grupo: requerimiento, seguimiento, consulta…
    orden = {"requerimiento": 0, "seguimiento": 1, "consulta": 2, "resuelto": 3, "informativo": 4}
    for g in grupos.values():
        g.sort(key=lambda c: orden[c["naturaleza"]])
    todos = [c for g in grupos.values() for c in g]
    return {**{k: v for k, v in r.items() if k != "correos"}, "clasifico": quien,
            "grupos": [{"tipo": k, "nombre": n, "total": len(grupos[k]), "correos": grupos[k]} for k, n in GRUPOS if grupos[k]],
            "urgentes": sum(1 for c in todos if c["prioridad"] == "urgente"),
            "naturalezas": {n: k for n in NATURALEZAS if (k := sum(1 for c in todos if c["naturaleza"] == n))}}


NOMBRE_NAT = {"requerimiento": "requerimientos reales", "consulta": "consultas", "seguimiento": "seguimientos",
              "resuelto": "ya resueltos", "informativo": "informativos"}


def texto_resumen(res: dict, destacados: int = 3) -> str:
    """Resumen en texto (para el modelo o, si no responde, para el usuario)."""
    if res.get("error"):
        return res["error"]
    if not res.get("grupos"):
        return f"No encontré correos ({res.get('periodo', '')})."
    out = [f"{res['total']} correo(s) · {res.get('periodo')}" + (f" · {res['urgentes']} urgente(s)" if res.get("urgentes") else "")]
    if nat := res.get("naturalezas"):
        out.append("Qué piden: " + " · ".join(f"{NOMBRE_NAT[n]}: {k}" for n, k in nat.items()))
    for g in res["grupos"]:
        out.append(f"{g['nombre']}: {g['total']}")
        if g["tipo"] == "otro":
            continue
        for c in g["correos"][:destacados]:
            de = (c.get("de") or "").split("<")[0].strip()
            marca = f" [{c['naturaleza']}]" if c.get("naturaleza") not in (None, "requerimiento") else ""
            out.append(f"  • {c.get('fecha', '')[5:16]} · {de[:40]} · {c.get('asunto', '')[:80]}{marca}")
    return "\n".join(out)


# --- Revisión de períodos largos (meses o un año) en segundo plano --------------------
# El PC recorre mes a mes y clasifica con reglas; al servidor llegan solo conteos y hasta 15 destacados (asunto,
# remitente, fecha). El resumen queda 24 h para «¿cómo va la revisión?» y luego se borra. Ningún cuerpo de correo.
LARGO_DIAS = 45               # más que esto no cabe en la búsqueda que el chat espera (500 correos, ~2 min)
REVISION_SIN_AVANCE = 600     # s sin avance del PC → se da por detenida (PC apagado, agente reiniciado)
_MES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def es_largo(desde: date | None, hasta: date | None) -> bool:
    return bool(desde) and ((hasta or fechas.ahora().date()) - desde).days > LARGO_DIAS


def _periodo(c: dict) -> str:
    d, h = date.fromisoformat(c["desde"]), date.fromisoformat(c["hasta"])
    return f"{d:%d/%m/%Y} al {h:%d/%m/%Y}"


def estado_revision(con, usuario: str) -> dict:
    """Última revisión larga del usuario: pendiente, en_curso (con avance), lista, detenida o ninguna."""
    f = con.execute("SELECT id, consulta, estado, resultado FROM busquedas_correo WHERE usuario=? AND consulta LIKE "
                    "'%\"modo\": \"barrido\"%' ORDER BY creado_en DESC, rowid DESC LIMIT 1", (usuario,)).fetchone()
    if not f:
        return {"estado": "ninguna"}
    c, r = json.loads(f["consulta"]), json.loads(f["resultado"] or "{}")
    out = {"id": f["id"], "estado": f["estado"], "periodo": _periodo(c), "avance": r.get("avance")}
    if f["estado"] == "lista":
        return out | {k: r[k] for k in ("revision", "error") if k in r}
    if time.time() - r.get("ts", 0) > (120 if f["estado"] == "pendiente" else REVISION_SIN_AVANCE):
        out["estado"] = "detenida"
        out["causa"] = sin_respuesta(usuario, "pendiente") if f["estado"] == "pendiente" else (
            "El PC dejó de informar avance hace más de 10 minutos (se apagó, se cerró la sesión o se reinició el agente).")
    return out


def iniciar_revision(con, usuario: str, texto: str, desde: date, hasta: date | None, carpeta: str = "todos") -> dict:
    """Deja la revisión en cola para el agente del PC y vuelve al instante; si ya hay una corriendo, informa esa."""
    actual = estado_revision(con, usuario)
    if actual["estado"] in ("pendiente", "en_curso"):
        return actual | {"ya_en_curso": True}
    _limpiar(con)
    con.execute("DELETE FROM busquedas_correo WHERE usuario=? AND estado != 'lista' AND consulta LIKE '%\"modo\": \"barrido\"%'",
                (usuario,))
    from app.classifier import reglas_para_agente
    hasta = hasta or fechas.ahora().date()
    consulta = {"modo": "barrido", "texto": (texto or "").strip()[:200], "desde": desde.isoformat(),
                "hasta": hasta.isoformat(), "carpeta": carpeta if carpeta in ("entrada", "enviados", "todos") else "todos",
                "reglas": reglas_para_agente()}
    bid = uuid.uuid4().hex[:12]
    con.execute("INSERT INTO busquedas_correo(id, usuario, consulta, estado, resultado) VALUES (?,?,?, 'pendiente', ?)",
                (bid, usuario, json.dumps(consulta), json.dumps({"ts": time.time()})))
    return {"id": bid, "estado": "pendiente", "periodo": _periodo(consulta)}


def progreso(con, usuario: str, bid: str, avance: dict) -> bool:
    f = con.execute("SELECT usuario FROM busquedas_correo WHERE id=? AND estado='en_curso'", (bid,)).fetchone()
    if not f or f["usuario"] != usuario:
        return False
    a = {k: int(avance.get(k) or 0) for k in ("meses_listos", "meses", "correos")} | {"mes": str(avance.get("mes", ""))[:7]}
    con.execute("UPDATE busquedas_correo SET resultado=? WHERE id=?", (json.dumps({"ts": time.time(), "avance": a}), bid))
    return True


def _limpiar_revision(r: dict) -> dict:
    from app.classifier import TIPOS
    meses = {}
    for k, v in list((r.get("meses") or {}).items())[:40]:
        if re.fullmatch(r"\d{4}-\d{2}", str(k)) and isinstance(v, dict):
            meses[k] = {"total": int(v.get("total") or 0), "urgentes": int(v.get("urgentes") or 0),
                        "tipos": {t: int(n) for t, n in (v.get("tipos") or {}).items() if t in TIPOS}}
    return {"meses": meses, "total": int(r.get("total") or 0), "omitidos": int(r.get("omitidos") or 0),
            "segundos": int(r.get("segundos") or 0),
            "remitentes": [[str(d)[:120], int(n)] for d, n in (r.get("remitentes") or [])[:8]],
            "destacados": [{"fecha": str(d.get("fecha", ""))[:16], "de": str(d.get("de", ""))[:120],
                            "asunto": redact_secrets(str(d.get("asunto", "")))[:150], **_tipo(d)}
                           for d in (r.get("destacados") or [])[:15] if isinstance(d, dict)]}


def _terminar_revision(con, usuario: str, bid: str, error: str, resumen: dict | None) -> bool:
    from app import notify
    if not error and not resumen:
        error = "el agente de Outlook de tu PC es una versión antigua: actualiza IVO en ese PC (botón Actualizar)"
    datos = {"error": error[:300]} if error else {"revision": _limpiar_revision(resumen)}
    con.execute("UPDATE busquedas_correo SET estado='lista', resultado=? WHERE id=?",
                (json.dumps(datos | {"ts": time.time()}, ensure_ascii=False), bid))
    est = estado_revision(con, usuario)
    notify.publicar(con, "Revisión de correos lista" if not error else "La revisión de correos falló",
                    texto_revision(est)[:1500], usuario=usuario, push_titulo="Revisión de correos", tipo="revision_correos")
    return True


def texto_revision(est: dict) -> str:
    """Texto para el chat y el aviso: avance, o resumen global y por mes (lo arma el código, no el modelo)."""
    e = est.get("estado")
    if e == "ninguna":
        return "No hay ninguna revisión de correos en curso. Pídeme, por ejemplo, «revisa mis correos del último año»."
    if e == "detenida":
        return f"La revisión de correos del {est['periodo']} se detuvo. {est.get('causa', '')} Pídemela de nuevo y la retomo."
    if e == "pendiente":
        return (f"Revisión de correos del {est['periodo']} en cola: tu PC la empieza en segundos "
                "(necesita Outlook clásico abierto).")
    if e == "en_curso":
        a = est.get("avance") or {}
        if not a:
            return f"Tu PC está empezando a revisar los correos del {est['periodo']}."
        return (f"Voy en {a['meses_listos']} de {a['meses']} meses del {est['periodo']} "
                f"({a['correos']:,} correos revisados, último mes listo: {a['mes']}).".replace(",", "."))
    if est.get("error"):
        return f"La revisión de correos del {est['periodo']} no se pudo hacer: {est['error']}"
    r = est["revision"]
    nombres = dict(GRUPOS)
    tot: dict[str, int] = {}
    for m in r["meses"].values():
        for t, n in m["tipos"].items():
            tot[t] = tot.get(t, 0) + n
    urg = sum(m["urgentes"] for m in r["meses"].values())
    mins = max(1, round(r["segundos"] / 60))
    out = [f"Revisé {r['total']:,} correos del {est['periodo']} (~{mins} min en tu PC)".replace(",", ".")
           + (f" · {urg} urgente(s)" if urg else "") + (f" · {r['omitidos']} no se pudieron leer" if r["omitidos"] else "") + "."]
    if tot:
        out.append("Por tipo: " + " · ".join(f"{nombres.get(t, t)} {tot[t]}" for t, _ in GRUPOS if tot.get(t)))
    out.append("Por mes:")
    for k in sorted(r["meses"]):
        m = r["meses"][k]
        detalle = ", ".join(f"{nombres.get(t, t).split()[0].lower()} {n}" for t, n in
                            sorted(m["tipos"].items(), key=lambda kv: -kv[1]) if t != "otro" and n)[:120]
        out.append(f"  {_MES[int(k[5:]) - 1]} {k[:4]}: {m['total']}" + (f" ({detalle})" if detalle else ""))
    if r["remitentes"]:
        out.append("Quién más escribe: " + ", ".join(f"{d} ({n})" for d, n in r["remitentes"][:5]))
    if r["destacados"]:
        out.append("Destacados:")
        for c in r["destacados"][:8]:
            de = (c.get("de") or "").split("<")[0].strip()
            out.append(f"  • {c['fecha'][:10]} · {nombres.get(c.get('tipo'), '')} · {de[:30]} · {c['asunto'][:80]}"
                       + (" (urgente)" if c.get("prioridad") == "urgente" else ""))
    return "\n".join(out)


def texto_inicio(est: dict) -> str:
    if est.get("ya_en_curso"):
        return "Ya tengo una revisión de correos corriendo. " + texto_revision(est)
    return (f"Listo, empecé a revisar tus correos del {est['periodo']}. Lo hace tu PC mes a mes, sin copiar correos al "
            "servidor; según el tamaño del buzón tarda de 5 a 30 minutos por año. Te aviso al terminar. Mientras tanto "
            "deja el PC encendido con Outlook clásico abierto, y pregúntame «¿cómo va la revisión?» cuando quieras.")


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
