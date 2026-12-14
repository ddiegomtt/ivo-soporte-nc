"""Comandos rápidos del chat («/asignar COM1234 a ana@aiep.cl»). Se resuelven en el servidor sin pasar por el
modelo: responden al instante y siempre igual. Lo que toca inventario o Aranda sigue naciendo en pending_approval."""
from __future__ import annotations

import re
from datetime import datetime

from app import approvals, casos, executors, recordatorios as rec
from app.assistant import NAME, Ctx, run_tool
from app.fechas import TZ, ahora, interpretar, legible

# (comando, uso, descripción, ejemplo) — también lo usa la app para autocompletar y el primer uso
COMANDOS = [
    ("ayuda", "/ayuda", "Lista de comandos", "/ayuda"),
    ("asignar", "/asignar <COM o serie> a <correo o nombre>",
     "Asignación de punta a punta: borrador de autorización, formulario de GD al autorizarse, ticket e inventario "
     "al llegar los datos y cierre cuando AF atiende (puedes adjuntar foto de la etiqueta)",
     "/asignar COM12345 a ana.perez@aiep.cl"),
    ("devolucion", "/devolucion <COM o serie>", "Devolución de equipo a bodega", "/devolucion COM12345"),
    ("cambio", "/cambio <COM o serie> a <correo o nombre>", "Cambio de equipo", "/cambio COM12345 a ana.perez@aiep.cl"),
    ("prestamo", "/prestamo <COM o serie> a <correo> [hasta <fecha>]",
     "Préstamo; con «hasta» te recuerda la devolución", "/prestamo COM777 a jean.soto@aiep.cl hasta 20/12"),
    ("buscar", "/buscar <texto>", "Busca en el inventario (COM, serie, nombre, correo)", "/buscar 5CG1234"),
    ("pendientes", "/pendientes", "Tus casos abiertos y próximos recordatorios", "/pendientes"),
    ("ticket", "/ticket <caso> [descripción]", "Ticket de respaldo en Aranda (queda por aprobar); /ticket categorias lista las de Aranda",
     "/ticket 3f9a1c desbloqueo de cuenta"),
    ("cerrar", "/cerrar <caso> [nota]", "Marca un caso como hecho", "/cerrar 3f9a1c entregado"),
    ("recordar", "/recordar <cuándo> <qué>", "Recordatorio puntual", "/recordar mañana 9:00 llamar a Jean"),
    ("agendar", "/agendar <fecha> [hora] <qué> [#caso]",
     "Agenda un evento: aviso el día anterior (mañana y media tarde) y el mismo día",
     "/agendar 15/12 10:00 cambio de equipo sala 204"),
    ("recordatorios", "/recordatorios", "Próximos recordatorios (cancelar: /cancelar <id>)", "/recordatorios"),
    ("cancelar", "/cancelar <id>", "Cancela un recordatorio o evento", "/cancelar a1b2c3"),
    ("aprobar", "/aprobar <solicitud o importación> <hash8> [código 2FA]", "Aprueba repitiendo el hash",
     "/aprobar 9e1f2a 3c4d5e6f 123456"),
    ("importar", "/importar [hoja]", "Adjunta un Excel o CSV: compara con la base de equipos y deja la "
     "actualización lista para aprobar", "/importar NOTEBOOK NC"),
    ("ad", "/ad <usuario|correo|nombre> · /ad grupos <usuario> · /ad grupo <nombre> · /ad equipo <PC> · /ad bloqueados",
     "Consulta Active Directory (solo lectura, desde tu PC con RSAT): estado de la cuenta, bloqueo, contraseña, "
     "último inicio, grupos y equipos", "/ad juan.perez"),
    ("ia", "/ia <pregunta>", "Pregunta a la IA externa (ChatGPT, Gemini…) si el administrador la activó; usa las "
     "mismas herramientas y aprobaciones de Ivo", "/ia cómo reparo un perfil de Outlook dañado"),
    ("procedimientos", "/procedimientos [aprobar|descartar <id>]", "Procedimientos que Ivo aprendió y los que esperan "
     "tu aprobación", "/procedimientos aprobar a1b2c3"),
    ("inventario", "/inventario", "Resumen de la base de equipos (total, asignados, por estado y sede)", "/inventario"),
]
ALIAS = {"asigna": "asignar", "asignacion": "asignar", "asignación": "asignar", "externa": "ia", "gpt": "ia", "chatgpt": "ia", "gemini": "ia", "devolución": "devolucion", "préstamo": "prestamo", "help": "ayuda", "?": "ayuda", "pendiente": "pendientes",
         "recordatorio": "recordar", "agenda": "agendar", "buscar_equipo": "buscar"}
_AD_SUB = {"buscar": "buscar", "grupos": "grupos", "grupo": "miembros", "miembros": "miembros", "equipo": "equipo",
           "pc": "equipo", "bloqueados": "bloqueados", "bloqueadas": "bloqueados", "usuario": "usuario"}


def catalogo() -> list[dict]:
    return [{"cmd": c, "uso": u, "desc": d, "ejemplo": e} for c, u, d, e in COMANDOS]


def es_comando(mensaje: str) -> bool:
    return mensaje.strip().startswith("/")


def _r(texto: str, acciones=None, cmd: str = "") -> dict:
    return {"respuesta": texto, "acciones": acciones or [], "comando": cmd}


def _ayuda(ctx, arg):
    lineas = [f"Comandos de {NAME} (también puedes escribirme normal):"]
    lineas += [f"• {u} — {d}" for _, u, d, _ in COMANDOS]
    return "\n".join(lineas)


_DEST = re.compile(r"^(.*?)\s+(?:a|para)\s+(.+)$", re.I)


def _solicitud(ctx, accion, arg, con_destino):
    texto, dest = arg, ""
    if con_destino:
        m = _DEST.match(arg)
        if not m:
            return f"Falta el destino. Uso: /{'cambio' if accion == 'cambio' else 'asignar'} <COM o serie> a <correo>"
        texto, dest = m.group(1), m.group(2)
    if not texto and not ctx.imagen:
        return "Indica el COM o la serie, o adjunta la foto de la etiqueta."
    res = run_tool(ctx, "crear_solicitud", {"accion": accion, "texto": texto, "destinatario": dest})
    return res


def _fmt_solicitud(res: dict) -> str:
    if "error" in res:
        return res["error"]
    if res["estado"] == "needs_clarification":
        return "Necesito aclarar antes de crear la solicitud:\n" + "\n".join(f"• {p}" for p in res["preguntas"])
    return (f"Solicitud {res['id'][:8]} creada y pendiente de aprobación.\n{res['resumen']}\n"
            f"Para aprobar: /aprobar {res['id'][:8]} {res['hash8']}")


def _cmd_solicitud(accion, con_destino):
    def f(ctx, arg):
        res = _solicitud(ctx, accion, arg, con_destino)
        return (res, [{"herramienta": "crear_solicitud", "resultado": res}]) if isinstance(res, dict) else res
    return f


def _asignar(ctx, arg):
    """Inicia el procedimiento de asignación (app/flujos.py); cada respuesta por correo lo avanza solo."""
    if not {"crear", "borradores"} <= ctx.scopes:
        return "Tu clave no tiene permiso para crear solicitudes y borradores."
    m = _DEST.match(arg)
    if not m:
        return "Uso: /asignar <COM o serie> a <correo o nombre>"
    from app import flujos
    from app.matching import build_propuesta
    from app.ocr.pipeline import extract
    from app.schemas import Extraccion, IdLeido
    texto, dest = m.group(1), m.group(2).strip()
    r = extract(data=ctx.imagen, text=texto)
    ext = Extraccion(ids=[IdLeido(**i) for i in r.ids], nombres=r.names, texto_usuario=texto, warnings=r.warnings)
    try:
        res = flujos.iniciar_asignacion(ctx.con, ctx.user, build_propuesta(ctx.con, ext, "asignacion", dest), dest)
    except (flujos.FlujoError, casos.CasoError) as e:
        return str(e)
    except flujos.drafts.TemplateError as e:
        return f"No pude armar el borrador: {e}"
    txt = (f"Caso {res['caso_id'][:6]} · asignación de {res['equipo']} a {res['colaborador']}.\n"
           "1/4 Abajo está el correo «Autorización entrega de equipo»: revísalo y envíalo desde aquí.")
    if res["faltan"]:
        txt += f"\nFalta: {', '.join(res['faltan'])} (va marcado en el borrador)."
    txt += "".join(f"\nOjo: {a}" for a in res["avisos"])
    txt += ("\nCuando respondan «Autorizado» preparo el formulario de datos para la GD; con los datos, el ticket "
            "y la asignación en el inventario (por aprobar); y cierro el caso cuando AF atienda el requerimiento.")
    return txt, [{"herramienta": "flujo_asignacion", "resultado": res}]


def _prestamo(ctx, arg):
    hasta = None
    if m := re.search(r"\s+hasta\s+(.+)$", arg, re.I):
        d, h, _ = interpretar(m.group(1))
        if not d:
            return f"No entendí la fecha «{m.group(1)}». Ej: hasta 20/12, hasta el viernes."
        hasta, arg = (d, h), arg[:m.start()]
    res = _solicitud(ctx, "prestamo", arg, True)
    if not isinstance(res, dict):
        return res
    txt = _fmt_solicitud(res)
    if hasta and "error" not in res:
        try:
            ev = rec.agendar(ctx.con, ctx.user, hasta[0], f"Devolución de préstamo ({arg.strip()[:60]})", hasta[1])
            txt += f"\nTe recuerdo la devolución: {', '.join(ev['recordatorios']) or 'el mismo día'}."
        except rec.RecError as e:
            txt += f"\nNo agendé la devolución: {e}."
    return txt, [{"herramienta": "crear_solicitud", "resultado": res}]


def _buscar(ctx, arg):
    if not arg:
        return "Uso: /buscar <COM, serie, nombre o correo>"
    res = run_tool(ctx, "buscar_equipo", {"q": arg})
    if "error" in res or not res["total"]:
        return res.get("error") or f"No encontré «{arg}» en el inventario."
    filas = [f"• {e['af'] or '—'} · {e['serie'] or '—'} · {e['marca'] or ''} {e['modelo'] or ''} · "
             f"{e['colaborador'] or e['estado'] or ''}".strip() for e in res["equipos"]]
    return f"{res['total']} resultado(s):\n" + "\n".join(filas), [{"herramienta": "buscar_equipo", "resultado": res}]


def _pendientes(ctx, arg):
    mios = casos.listar(ctx.con, "abiertos", asignado=ctx.user, limite=15)
    libres = [c for c in casos.listar(ctx.con, "abiertos", limite=50) if not c["asignado_a"]]
    prox = rec.proximos(ctx.con, ctx.user, 5)
    sin = ctx.con.execute("SELECT count(*) FROM solicitudes WHERE solicitante=? AND estado='pending_approval'",
                          (ctx.user,)).fetchone()[0]
    out = []
    out.append(f"Tus casos abiertos: {len(mios)}" + ("" if mios else " ✓"))
    out += [f"• {c['id'][:6]} · {casos.ETIQUETA[c['tipo']]} · {c['titulo'][:60]} "
            f"({_paso(c)})" for c in mios]
    if libres:
        out.append(f"Sin asignar: {len(libres)}")
        out += [f"• {c['id'][:6]} · {casos.ETIQUETA[c['tipo']]} · {c['titulo'][:60]}" for c in libres[:5]]
    if sin:
        out.append(f"Solicitudes tuyas esperando aprobación: {sin}")
    if prox:
        out.append("Próximos recordatorios:")
        out += [f"• {p['legible']} · {p['texto'][:70]}" for p in prox]
    return "\n".join(out)


def _paso(c: dict) -> str:
    from app.flujos import PASOS
    return PASOS.get(c.get("paso") or "", c["estado"])


def _caso_id(ctx, pref: str) -> str:
    """Acepta el id corto que muestra la app (6+ caracteres)."""
    pref = pref.strip().lstrip("#").lower()
    if len(pref) < 4:
        raise casos.CasoError("Indica el caso (al menos 4 caracteres del id)")
    rows = ctx.con.execute("SELECT id FROM casos WHERE id LIKE ?", (pref + "%",)).fetchall()
    if len(rows) != 1:
        raise casos.CasoError("El caso no existe" if not rows else "Hay varios casos con ese inicio; escribe más")
    return rows[0]["id"]


def _ticket(ctx, arg):
    partes = arg.split(maxsplit=1)
    if not partes:
        return "Uso: /ticket <caso> [descripción] · /ticket categorias"
    if partes[0].lower() in ("categorias", "categorías"):
        from app import aranda
        return aranda.listar_categorias()
    try:
        cid = _caso_id(ctx, partes[0])
    except casos.CasoError as e:
        return str(e)
    res = run_tool(ctx, "ticket_respaldo", {"caso_id": cid, "descripcion": partes[1] if len(partes) > 1 else ""})
    if "error" in res:
        return res["error"]
    if res["estado"] == "needs_clarification":
        return "Falta un dato para el ticket:\n" + "\n".join(f"• {p}" for p in res["preguntas"])
    return (f"Ticket de respaldo listo, pendiente de aprobación.\nPara aprobar: /aprobar {res['id'][:8]} {res['hash8']}",
            [{"herramienta": "ticket_respaldo", "resultado": res}])


def _cerrar(ctx, arg):
    partes = arg.split(maxsplit=1)
    if not partes:
        return "Uso: /cerrar <caso> [nota]"
    try:
        cid = _caso_id(ctx, partes[0])
    except casos.CasoError as e:
        return str(e)
    res = run_tool(ctx, "gestionar_caso", {"caso_id": cid, "estado": "hecho",
                                           "nota": partes[1] if len(partes) > 1 else ""})
    if "error" in res:
        return res["error"]
    c = casos.obtener(ctx.con, cid)
    extra = "" if c["solicitud_id"] else f"\n¿Va con ticket de respaldo? /ticket {cid[:6]}"
    return f"Caso {cid[:6]} cerrado ✓{extra}", [{"herramienta": "gestionar_caso", "resultado": res}]


def _caso_en(ctx, texto):
    if m := re.search(r"(?:^|\s)#([0-9a-f]{4,10})\b", texto, re.I):
        return _caso_id(ctx, m.group(1)), (texto[:m.start()] + texto[m.end():]).strip()
    return None, texto


def _recordar(ctx, arg):
    try:
        cid, arg = _caso_en(ctx, arg)
    except casos.CasoError as e:
        return str(e)
    d, h, resto = interpretar(arg)
    if not d or not resto:
        return "Dime cuándo y qué. Ej: /recordar mañana 9:00 llamar a Jean · /recordar en 2 horas subir ticket"
    if h is None:
        h = datetime.strptime(_pref(ctx, "rec_manana"), "%H:%M").time()
    try:
        r = rec.recordar(ctx.con, ctx.user, datetime.combine(d, h, TZ), resto, cid)
    except rec.RecError as e:
        return str(e)
    return f"Listo, te aviso {r['legible']}: {resto}", [{"herramienta": "recordar", "resultado": r}]


def _pref(ctx, k):
    from app import prefs
    return prefs.obtener(ctx.con, ctx.user)["datos"][k]


def _agendar(ctx, arg):
    try:
        cid, arg = _caso_en(ctx, arg)
    except casos.CasoError as e:
        return str(e)
    d, h, resto = interpretar(arg)
    if not d or not resto:
        return "Dime la fecha y qué es. Ej: /agendar 15/12 10:00 cambio de equipo sala 204"
    try:
        ev = rec.agendar(ctx.con, ctx.user, d, resto, h, cid)
    except (rec.RecError, casos.CasoError) as e:
        return str(e)
    cuando = f"{d:%d/%m}" + (f" {h:%H:%M}" if h else "")
    avisos = ", ".join(ev["recordatorios"]) or "ninguno (es muy pronto)"
    return f"Agendado {cuando}: {resto}\nTe aviso: {avisos}.", [{"herramienta": "agendar", "resultado": ev}]


def _lista_rec(ctx, arg):
    prox = rec.proximos(ctx.con, ctx.user)
    if not prox:
        return "No tienes recordatorios pendientes."
    return "Próximos:\n" + "\n".join(f"• {p['legible']} · {p['texto'][:70]} (/cancelar {p['id'][:6]})" for p in prox)


def _cancelar(ctx, arg):
    pref = arg.strip().lower()
    if len(pref) < 4:
        return "Uso: /cancelar <id> (lo ves en /recordatorios)"
    rows = ctx.con.execute("SELECT id FROM recordatorios WHERE usuario=? AND estado='pendiente' AND id LIKE ? "
                           "UNION SELECT id FROM eventos WHERE usuario=? AND estado='agendado' AND id LIKE ?",
                           (ctx.user, pref + "%", ctx.user, pref + "%")).fetchall()
    if len(rows) != 1:
        return "No encontré ese recordatorio." if not rows else "Hay varios con ese inicio; escribe más."
    rec.cancelar(ctx.con, ctx.user, rows[0]["id"])
    return "Cancelado ✓"


def _aprobar(ctx, arg):
    if "aprobar" not in ctx.scopes:
        return "Tu clave no tiene permiso para aprobar."
    partes = arg.split()
    if len(partes) not in (2, 3):
        return "Uso: /aprobar <solicitud> <hash8> [6 dígitos de tu app]"
    from app import security, usuarios
    if security._STORE is not None and security._STORE.activo():
        try:
            security._STORE.exigir_2fa(ctx.user, getattr(ctx, "clave", ""),
                                       partes[2] if len(partes) == 3 else getattr(ctx, "otp", ""))
        except usuarios.Requiere2FA:
            return (f"Tienes activada la verificación en dos pasos. Escribe: /aprobar {partes[0]} {partes[1]} "
                    "<6 dígitos de tu app>")
        except usuarios.UsuarioError as e:
            return str(e)
    if partes[0].lower().startswith("imp"):
        from app import inventario
        try:
            imp = inventario.obtener(ctx.con, partes[0].lower())
            if not imp["payload_hash"].startswith(partes[1].lower()) or len(partes[1]) < 8:
                return "El hash no coincide con la vista previa de esa importación."
            r = inventario.aplicar(ctx.con, imp["id"], ctx.user)
        except inventario.InventarioError as e:
            return f"No se aplicó: {e}"
        return (f"Base de equipos actualizada: {r['insertados']} nuevos y {r['actualizados']} actualizados.",
                [{"herramienta": "importacion_aplicada", "resultado": r}])
    rows = ctx.con.execute("SELECT id FROM solicitudes WHERE id LIKE ?", (partes[0].lower() + "%",)).fetchall()
    if len(partes[0]) < 6 or len(rows) != 1:
        return "No encontré esa solicitud (escribe al menos 6 caracteres del id)."
    sid = rows[0]["id"]
    try:
        row = approvals.decide(ctx.con, sid, ctx.user, True, partes[1])
        res = executors.execute(ctx.con, sid, ctx.user) if row["estado"] == "approved" else {"estado": row["estado"]}
    except approvals.GateError as e:
        return f"No se aprobó: {e}"
    return f"Solicitud {sid[:8]} aprobada ✓ ({res.get('estado', '')})", [{"herramienta": "aprobar", "resultado": res}]


def _ad(ctx, arg):
    if not arg:
        return "Uso: /ad <usuario, correo o nombre> · /ad grupos <usuario> · /ad grupo <grupo> · /ad equipo <PC> · /ad bloqueados"
    sub, _, resto = arg.partition(" ")
    tipo = _AD_SUB.get(sub.lower())
    q = resto.strip() if tipo else arg
    tipo = tipo or ("buscar" if " " in arg.strip() else "usuario")
    res = run_tool(ctx, "consultar_ad", {"tipo": tipo, "q": q})
    from app import ad
    return ad.texto(res), [{"herramienta": "consultar_ad", "resultado": res}]


HANDLERS = {"ayuda": _ayuda, "ad": _ad, "asignar": _asignar, "cambio": _cmd_solicitud("cambio", True),
            "devolucion": _cmd_solicitud("devolucion", False), "prestamo": _prestamo, "buscar": _buscar,
            "pendientes": _pendientes, "ticket": _ticket, "cerrar": _cerrar, "recordar": _recordar,
            "agendar": _agendar, "recordatorios": _lista_rec, "cancelar": _cancelar, "aprobar": _aprobar,
            "importar": lambda ctx, arg: _importar(ctx, arg), "inventario": lambda ctx, arg: _inventario(ctx)}


def _importar(ctx, arg):
    r = run_tool(ctx, "importar_inventario", {"hoja": arg.strip()})
    if r.get("error"):
        return r["error"]
    from app.assistant import texto_importacion
    return texto_importacion(r), [{"herramienta": "importar_inventario", "resultado": r}]


def _inventario(ctx):
    r = run_tool(ctx, "estadisticas_inventario", {})
    estados = ", ".join(f"{x['valor']}: {x['n']}" for x in r["por_estado"][:5]) or "sin datos"
    sedes = ", ".join(f"{x['valor']}: {x['n']}" for x in r["por_sede"][:5]) or "sin datos"
    return (f"Base de equipos: {r['total']} equipos ({r['asignados']} asignados, {r['sin_asignar']} sin asignar).\n"
            f"Por estado: {estados}.\nPor sede: {sedes}.")


def _procedimientos(ctx, arg):
    from app import conocimiento
    acc, _, pid = arg.partition(" ")
    if acc in ("aprobar", "descartar"):
        if not conocimiento.decidir(ctx.con, pid.strip(), ctx.user, acc == "aprobar"):
            return f"No hay un procedimiento propuesto con id {pid.strip() or '?'}."
        return f"Procedimiento {pid.strip()} {'aprobado: Ivo ya lo usa' if acc == 'aprobar' else 'descartado'}."
    out = []
    for p in conocimiento.aprendidos(ctx.con, "propuesto"):
        out.append(f"**Por aprobar {p['id']}: {p['titulo']}**\n- Cuándo: {p['cuando']}\n{p['pasos']}")
    ok = conocimiento.aprendidos(ctx.con)
    if ok:
        out.append("Aprendidos: " + ", ".join(p["titulo"] for p in ok))
    return "\n\n".join(out) or "No hay procedimientos aprendidos ni por aprobar."


HANDLERS["procedimientos"] = _procedimientos


def ejecutar(ctx: Ctx, mensaje: str) -> dict:
    if "chat" not in ctx.scopes:
        return _r("Tu clave no tiene permiso de chat.")
    cab, _, arg = mensaje.strip()[1:].partition(" ")
    cmd = ALIAS.get(cab.lower(), cab.lower())
    if cmd == "ia":                                 # IA externa: la responde el proveedor que configuró el admin
        from app.assistant import chat_externa
        return {**chat_externa(ctx, arg.strip(), getattr(ctx, "historial", None)), "comando": "ia"}
    fn = HANDLERS.get(cmd)
    if not fn:
        return _r(f"No conozco /{cab}. Escribe /ayuda para ver los comandos.", cmd="desconocido")
    out = fn(ctx, arg.strip())
    if isinstance(out, dict):                       # crear_solicitud directo
        return _r(_fmt_solicitud(out), [{"herramienta": "crear_solicitud", "resultado": out}], cmd)
    if isinstance(out, tuple):
        txt, acc = out
        if isinstance(txt, dict):
            txt = _fmt_solicitud(txt)
        return _r(txt, acc, cmd)
    return _r(out, cmd=cmd)
