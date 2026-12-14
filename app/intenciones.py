"""Enrutador de intenciones: lo frecuente se responde con código y datos, sin pasar por el modelo local.

El modelo de 2-4B en CPU falla en lo que más se pregunta (inventario, «qué tengo pendiente», «cómo hago una
devolución»): se queda llamando herramientas, se sale del contexto o inventa. Aquí esas preguntas se reconocen
con reglas (incluido el tema de la conversación: «¿puedo verlo?» después del inventario) y se contestan
al instante con cifras reales. Lo demás sigue al modelo, que recibe solo las herramientas que vienen al caso."""
from __future__ import annotations

import re
import unicodedata

from app import conocimiento, inventario


def _n(t: str) -> str:
    return unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()


INV = re.compile(r"\b(inventarios?|equipos?|notebooks?|computador\w*|laptops?|pcs?|base de equipos|activos?|"
                 r"maquinas?|portatiles?)\b")
ACCION = re.compile(r"\b((?<!sin )asigna(r|le|lo)?|devuelv\w*|devolver|presta(r|le)?|cambia(r|le)?|entrega(r|le)?|"
                    r"importa\w*|actualiza\w*|carga\w*)\b")
COM = re.compile(r"\b((?:com|ntc)\s*-?\s*\d{3,})\b")
SERIE = re.compile(r"\bserie\s*:?\s*([a-z0-9-]{5,})\b")
RESUMEN = re.compile(r"\b(cuant[oa]s|total|resumen|estadistic\w*|que inventarios?|como esta el inventario|"
                     r"inventarios? (tienes|hay|manejas)|que equipos (tienes|hay))\b")
VER = re.compile(r"\b(ver(lo|la|los)?|veo|vea|visualiz\w*|descarg\w*|export\w*|bajar(lo)?|abrir(lo)?|excel|planilla|"
                 r"listado completo|lista completa|todo el inventario|tabla|mostrar(lo)?|muestra\w*)\b")
VER_FUERTE = re.compile(r"\b(visualiz\w*|descarg\w*|export\w*|excel|planilla|completo|completa|todo el inventario)\b")
SIN_ASIGNAR = re.compile(r"\b(sin asignar|disponibles?|libres?|en bodega|en stock|sin usuario|sin colaborador)\b")
ASIGNADOS = re.compile(r"\b(asignados|en uso|con usuario|con colaborador)\b")
PENDIENTES = re.compile(r"\b(pendientes?|mis casos|casos abiertos|que tengo (que hacer|hoy|abierto)|mis tareas|"
                        r"que hay por hacer)\b")
CAPACIDADES = re.compile(r"(\bque (puedes|sabes) hacer\b|\ben que (me )?(puedes )?ayudar\b|\bpara que sirves\b|"
                         r"\bque haces\b|^\W*(ayuda|help)\W*$|\bque funciones tienes\b)")
# Pedidos que nombran un equipo pero piden otra cosa (correo, agenda, ticket, solicitud): van al modelo
OTRA_COSA = re.compile(r"\b(correos?|mails?|outlook|bandeja|recuerd\w*|recordatorio|agend\w*|tickets?|casos?|"
                       r"borrador|redact\w*|cambio|prestamo|devolucion|asignacion|aranda|ad|active directory)\b")
# «ticket de respaldo»: registrar en Aranda un soporte ya hecho. Se arma con el caso que ya está en la conversación
RESPALDO = re.compile(r"\btickets? (de )?respaldo\b|\brespald(a|ar|alo|emos)\b.{0,30}\b(caso|ticket|aranda|soporte)\b")
COMO = re.compile(r"^\W*(como|que es|para que|cuando|por que)\b")
NO_SOY = re.compile(r"\b(no soy|yo no soy|no es mi cuenta|no es para mi)\b")
SEGUIMIENTO = re.compile(r"^\W*(y|e|ok y|y que tal|y los|y las|y el|y la|solo|ahora)\b")

# Consultas de datos que las reglas responden seguro y sin costo aunque la IA externa esté activa
SOLO_DATOS = {"inventario_resumen", "listar_equipos", "buscar_equipo", "pendientes", "capacidades", "exportar_inventario"}

CAPACIDADES_TXT = (
    "Esto es lo que hago bien, escríbeme normal:\n"
    "- **Inventario**: «cuántos equipos hay», «equipos HP sin asignar», «quién tiene la COM 12345», "
    "«descarga el inventario en Excel».\n"
    "- **Solicitudes**: «asigna la COM 123 a ana.perez@aiep.cl», devoluciones, cambios y préstamos (con foto de la "
    "etiqueta). Quedan pendientes de aprobación.\n"
    "- **Procedimientos**: «cómo hago una devolución», «a quién va la guía de despacho».\n"
    "- **Casos y agenda**: «qué tengo pendiente», «recuérdame mañana 9:00…», «agenda el cambio del 15/12».\n"
    "- **Correo**: «revisa los correos de ayer», borradores con las plantillas de AF.\n"
    "- **Active Directory** (solo lectura): «¿está bloqueada juan.perez?», «cuentas bloqueadas».\n"
    "- **Archivos**: adjunta un Excel/CSV/PDF y pregúntame por él.\n"
    "Y dudas generales de soporte (Windows, Office, impresoras, red). Con /ayuda ves los comandos rápidos.")


def tema_previo(hist: list[dict]) -> str:
    """Tema de la última vuelta de la conversación (memoria corta para preguntas de seguimiento)."""
    for m in reversed((hist or [])[-4:]):
        c = _n(str(m.get("content", "")))
        if INV.search(c) or "sin asignar" in c:
            return "inventario"
        if "devolucion" in c or "procedimiento" in c:
            return "procedimiento"
    return ""


def _filtros(con, m: str) -> dict:
    """Marca, sede, estado o modelo que se nombran en la pregunta y existen en la base."""
    f: dict = {}
    for campo in ("marca", "sede", "estado", "modelo"):
        for v in inventario.valores(con, campo):
            nv = _n(v).strip()
            if len(nv) >= 2 and re.search(rf"\b{re.escape(nv)}s?\b", m):
                f[campo] = v
                break
    if "estado" in f:                  # «en uso», «disponible» ya vienen en el estado: no sumar otra condición
        return f
    if SIN_ASIGNAR.search(m):
        f["asignado"] = False
    elif ASIGNADOS.search(m):
        f["asignado"] = True
    return f


def _cuenta(lista: list[dict], n: int = 4) -> str:
    return ", ".join(f"{x['valor']} {x['n']}" for x in lista[:n] if x["valor"] != "(sin dato)") or ""


def texto_resumen(r: dict) -> str:
    lineas = [f"Hay **{r['total']} equipos** en la base: {r['asignados']} asignados y {r['sin_asignar']} sin asignar."]
    for nombre, clave in (("Por marca", "por_marca"), ("Por estado", "por_estado"), ("Por sede", "por_sede")):
        if t := _cuenta(r[clave]):
            lineas.append(f"{nombre}: {t}.")
    if r.get("ultima_importacion"):
        lineas.append(f"Última importación: {r['ultima_importacion'][:16]}.")
    lineas.append("Si quieres verlo completo, pídeme «descarga el inventario en Excel».")
    return "\n".join(lineas)


def texto_lista(r: dict) -> str:
    f = r["filtros"]
    desc = " ".join(str(v) for k, v in f.items() if k != "asignado")
    if "asignado" in f:
        desc += " asignados" if f["asignado"] else " sin asignar"
    if not r["total"]:
        return f"No hay equipos{(' ' + desc.strip()) if desc.strip() else ''} en la base."
    lineas = [f"Hay **{r['total']} equipos {desc.strip()}**."]
    if len(r["por_modelo"]) > 1:
        lineas.append("Por modelo: " + _cuenta(r["por_modelo"], 6) + ".")
    for e in r["equipos"][:8]:
        lineas.append(f"- {e['af'] or '—'} · {e['serie'] or '—'} · {(e['marca'] or '')} {(e['modelo'] or '')}".rstrip()
                      + (f" · {e['colaborador']}" if e.get("colaborador") else ""))
    if r["total"] > 8:
        lineas.append(f"…y {r['total'] - 8} más. El listado completo está en el Excel del inventario.")
    return "\n".join(lineas)


def _out(texto: str, intencion: str, acciones: list | None = None) -> dict:
    return {"respuesta": texto, "acciones": acciones or [], "intencion": intencion}


def filas_pegadas(texto: str) -> list[dict]:
    """Filas «nombre | cargo | jefatura» pegadas en el chat (sin encabezado)."""
    out = []
    for linea in (texto or "").splitlines():
        p = [x.strip() for x in linea.split("|")]
        if len(p) >= 2 and p[0] and not re.match(r"(?i)nombre", p[0]):
            out.append({"nombre": p[0][:80], "cargo": p[1][:80], "jefatura": (p[2] if len(p) > 2 else "")[:80]})
    return out


def clasificar(con, mensaje: str, hist: list[dict] | None = None) -> tuple[str, dict]:
    """(intención, datos) o ("", {}) si la pregunta va al modelo. Sin efectos: sirve para la evaluación."""
    m = _n(mensaje).strip()
    if not m or m.startswith("/"):
        return "", {}
    if CAPACIDADES.search(m):
        return "capacidades", {}
    if RESPALDO.search(m) and not COMO.search(m):
        return "ticket_respaldo", {}
    # «yo no soy Kerry»: corrige a quién va el ticket que se venía pidiendo; se retoma el respaldo
    if NO_SOY.search(m) and any(RESPALDO.search(_n(str(h.get("content", "")))) for h in (hist or [])[-4:]
                                if h.get("role") == "user"):
        return "ticket_respaldo", {}
    if len(filas := filas_pegadas(mensaje)) and re.search(r"\basign", m):
        return "asignacion_lote", {"filas": filas}
    if (clave := conocimiento.buscar(mensaje)) and not COM.search(m):
        return "procedimiento", {"clave": clave}
    if PENDIENTES.search(m) and not INV.search(m) and not ACCION.search(m):
        return "pendientes", {}
    accion = ACCION.search(m) or OTRA_COSA.search(m)
    if (c := COM.search(m) or SERIE.search(m)) and not accion:
        return "buscar_equipo", {"q": re.sub(r"\s|-", "", c.group(1)).upper()}
    if accion:
        return "", {}
    tema = tema_previo(hist or [])
    if not (INV.search(m) or (tema == "inventario" and (SEGUIMIENTO.search(m) or len(m) <= 60))):
        return "", {}
    f = _filtros(con, m)
    if VER_FUERTE.search(m) or (VER.search(m) and not f):
        return "exportar_inventario", {}
    if f:
        return "listar_equipos", f
    if RESUMEN.search(m) or INV.search(m) and re.search(r"\b(inventario|base)\b", m):
        return "inventario_resumen", {}
    return "", {}


def resolver(ctx, mensaje: str, hist: list[dict] | None = None) -> dict | None:
    """Respuesta lista (sin modelo) o None si la pregunta debe ir al modelo."""
    intencion, d = clasificar(ctx.con, mensaje, hist)
    if not intencion:
        return None
    if intencion == "capacidades":
        return _out(CAPACIDADES_TXT, intencion)
    if intencion == "procedimiento":
        return _out(conocimiento.texto(d["clave"]), intencion)
    if intencion == "ticket_respaldo":
        return _respaldo(ctx, mensaje, hist or [])
    if intencion == "asignacion_lote":
        return _asignar_lote(ctx, d["filas"])
    if intencion == "pendientes":
        from app import comandos
        return _out(comandos._pendientes(ctx, ""), intencion)
    if intencion == "buscar_equipo":
        from app import comandos
        out = comandos._buscar(ctx, d["q"])
        txt, acc = out if isinstance(out, tuple) else (out, [])
        return _out(txt, intencion, acc)
    if intencion == "inventario_resumen":
        return _out(texto_resumen(inventario.estadisticas(ctx.con)), intencion)
    if intencion == "listar_equipos":
        r = inventario.listar(ctx.con, **d)
        return _out(texto_lista(r), intencion, [{"herramienta": "listar_equipos", "resultado": r}])
    if intencion == "exportar_inventario":
        total = ctx.con.execute("SELECT count(*) FROM equipos").fetchone()[0]
        if not total:
            return _out("La base de equipos está vacía. Adjunta el Excel del inventario y pídeme importarlo.", intencion)
        return _out(f"Te dejo el inventario completo (**{total} equipos**) en Excel, con filtros por columna. "
                    "Tócalo abajo para descargarlo y abrirlo.", intencion,
                    [{"herramienta": "exportar_inventario", "resultado": {"total": total, "ruta": "/v1/equipos/exportar"}}])
    return None


def _tokens_persona(correo: str) -> list[str]:
    """kerry.carrillo2@aiep.cl → ["kerry", "carrillo"]."""
    return [t for t in re.split(r"[._\-]+", re.sub(r"\d", "", _n(correo).split("@")[0])) if len(t) >= 3]


def casos_mencionados(con, textos: list[str]) -> list[dict]:
    """Casos que nombra el texto (id corto o nombre/correo del colaborador), del texto más reciente al más antiguo."""
    cands = [dict(r) for r in con.execute("SELECT id, tipo, titulo, solicitante, estado, solicitud_id FROM casos "
                                          "WHERE estado != 'descartado' ORDER BY actualizado_en DESC LIMIT 300")]
    for texto in textos:
        t = _n(texto)
        palabras = set(re.findall(r"[a-z0-9]+", t))
        hits = [c for c in cands if any(c["id"].startswith(i) for i in re.findall(r"\b[0-9a-f]{6,10}\b", t))]
        if not hits:
            for c in cands:
                tk = _tokens_persona(c["solicitante"] or "")
                if (c["solicitante"] and _n(c["solicitante"]) in t) or (len(tk) >= 2 and set(tk) <= palabras) or \
                        (len(tk) == 1 and len(tk[0]) >= 5 and tk[0] in palabras):
                    hits.append(c)
        if hits:
            return hits
    return []


def _nombre(con, correo: str) -> str:
    r = con.execute("SELECT nombre FROM colaboradores WHERE lower(correo)=?", (correo.lower(),)).fetchone()
    return r[0] if r else " ".join(t.title() for t in _tokens_persona(correo)) or correo


def _respaldo(ctx, mensaje: str, hist: list[dict]) -> dict:
    """Ticket de respaldo del caso de la conversación: queda por aprobar con /aprobar. Nunca pregunta el estado del
    caso (el respaldo es justamente de un soporte ya hecho) y nunca confunde al colaborador con quien escribe."""
    from app import casos
    from app.assistant import run_tool
    textos = [mensaje] + [str(h.get("content", "")) for h in reversed(hist[-6:])]
    hits = casos_mencionados(ctx.con, textos)
    sin_ticket = [c for c in hits if not c["solicitud_id"]]
    if len(sin_ticket) > 1 or (not sin_ticket and len(hits) > 1):
        hits = sin_ticket or hits
        return _out("¿De cuál caso hago el ticket de respaldo?\n" + "\n".join(
            f"• /ticket {c['id'][:6]} · {casos.ETIQUETA[c['tipo']]} · {c['titulo'][:50]} · {c['solicitante'] or '—'}"
            for c in hits[:6]), "ticket_respaldo")
    if not hits:
        recientes = ctx.con.execute("SELECT id, tipo, titulo, solicitante FROM casos WHERE solicitud_id IS NULL "
                                    "AND estado != 'descartado' ORDER BY actualizado_en DESC LIMIT 5").fetchall()
        lineas = [f"• /ticket {c['id'][:6]} · {casos.ETIQUETA[c['tipo']]} · {c['titulo'][:50]} · {c['solicitante'] or '—'}"
                  for c in recientes]
        return _out("¿De qué caso es el ticket de respaldo? Dime el nombre o correo del colaborador, o usa:\n"
                    + "\n".join(lineas) if lineas else
                    "No encontré el caso para el ticket de respaldo. Dime el correo del colaborador atendido "
                    "o el id del caso (/pendientes los muestra).", "ticket_respaldo")
    c = sin_ticket[0] if sin_ticket else hits[0]
    if c["solicitud_id"]:
        s = ctx.con.execute("SELECT id, estado, payload_hash FROM solicitudes WHERE id=?", (c["solicitud_id"],)).fetchone()
        if s and s["estado"] == "pending_approval":
            return _out(f"El ticket de respaldo del caso {c['id'][:6]} ya está listo y espera aprobación.\n"
                        f"Para subirlo: /aprobar {s['id'][:8]} {s['payload_hash'][:8]}", "ticket_respaldo")
    res = run_tool(ctx, "ticket_respaldo", {"caso_id": c["id"]})
    if "error" in res:
        return _out(res["error"], "ticket_respaldo")
    if res["estado"] == "needs_clarification":
        return _out(f"Para el ticket de respaldo del caso {c['id'][:6]} ({c['titulo'][:50]}) me falta:\n"
                    + "\n".join(f"• {p}" for p in res["preguntas"]), "ticket_respaldo",
                    [{"herramienta": "ticket_respaldo", "resultado": res}])
    afectado = (c["solicitante"] or "").lower()
    eq = ctx.con.execute("SELECT af, serie FROM equipos WHERE lower(correo)=? ORDER BY af LIMIT 1", (afectado,)).fetchone()
    af = f"AF/serie {eq[0] or eq[1]}" if eq and (eq[0] or eq[1]) else "sin equipo asignado en la base (AF queda en blanco)"
    return _out(f"Listo, ticket de respaldo a nombre de **{_nombre(ctx.con, afectado)}** ({afectado}), atendido por ti.\n"
                f"Caso {c['id'][:6]} · {casos.ETIQUETA[c['tipo']]} · {c['titulo'][:60]} · {af}.\n"
                f"Para subirlo a Aranda: /aprobar {res['id'][:8]} {res['hash8']}", "ticket_respaldo",
                [{"herramienta": "ticket_respaldo", "resultado": res}])


def nombre_corto(nombre: str) -> str:
    """«Nombre Apellido»: primer nombre y primer apellido (con 4+ palabras, el penúltimo)."""
    w = nombre.split()
    return " ".join(w[:1] + w[-2:-1]) if len(w) >= 4 else " ".join(w[:2])


def _asignar_lote(ctx, filas: list[dict]) -> dict:
    """Paso 1 de la asignación para varios. Regla de Diego (14/12): un correo por colaborador; solo los de la misma
    jefatura van juntos, con el asunto «Nombre Apellido/Nombre Apellido»."""
    from app import casos, drafts
    if not {"crear", "borradores"} <= ctx.scopes:
        return _out("Tu clave no tiene permiso para crear casos y borradores.", "asignacion_lote")
    nombres = ", ".join(f["nombre"] for f in filas)
    cid = casos.crear(ctx.con, tipo="asignacion", titulo=f"Asignación de equipo a {len(filas)} colaborador(es)",
                      detalle=nombres, origen="chat", usuario=ctx.user, avisar=False)
    grupos: dict[str, list[dict]] = {}
    for i, f in enumerate(filas):                  # sin jefatura: correo propio
        grupos.setdefault(_n(f["jefatura"]).strip() or f"#{i}", []).append(f)
    acciones = []
    for g in grupos.values():
        bid = drafts.create(ctx.con, ctx.user, "autorizacion_lote",
                            {"filas": g, "nombres": "/".join(nombre_corto(f["nombre"]) for f in g), "nota_revision": ""},
                            revision=True)
        acciones.append({"herramienta": "asignacion_lote", "resultado": {"caso_id": cid, "borrador_id": bid}})
    n = len(acciones)
    txt = (f"Listo, partí la asignación de **{len(filas)} colaborador(es)** (caso {cid[:6]}).\n"
           f"1/4 Abajo {'está el correo' if n == 1 else f'están los {n} correos'} de autorización a Michael Arce: "
           "uno por colaborador, juntando solo a los de la misma jefatura. Revísalos y envíalos desde aquí.\n"
           "Cuando responda «Autorizado», dime el COM de cada uno («/asignar COM123 a <nombre>») y sigo con la GD.")
    return _out(txt, "asignacion_lote", acciones)
