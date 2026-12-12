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
    ("asignar", "/asignar <COM o serie> a <correo o nombre>", "Asignación de equipo (puedes adjuntar foto de la etiqueta)",
     "/asignar COM12345 a ana.perez@aiep.cl"),
    ("devolucion", "/devolucion <COM o serie>", "Devolución de equipo a bodega", "/devolucion COM12345"),
    ("cambio", "/cambio <COM o serie> a <correo o nombre>", "Cambio de equipo", "/cambio COM12345 a ana.perez@aiep.cl"),
    ("prestamo", "/prestamo <COM o serie> a <correo> [hasta <fecha>]",
     "Préstamo; con «hasta» te recuerda la devolución", "/prestamo COM777 a jean.soto@aiep.cl hasta 20/12"),
    ("buscar", "/buscar <texto>", "Busca en el inventario (COM, serie, nombre, correo)", "/buscar 5CG1234"),
    ("pendientes", "/pendientes", "Tus casos abiertos y próximos recordatorios", "/pendientes"),
    ("ticket", "/ticket <caso> [descripción]", "Ticket de respaldo en Aranda (queda por aprobar)",
     "/ticket 3f9a1c desbloqueo de cuenta"),
    ("cerrar", "/cerrar <caso> [nota]", "Marca un caso como hecho", "/cerrar 3f9a1c entregado"),
    ("recordar", "/recordar <cuándo> <qué>", "Recordatorio puntual", "/recordar mañana 9:00 llamar a Jean"),
    ("agendar", "/agendar <fecha> [hora] <qué> [#caso]",
     "Agenda un evento: aviso el día anterior (mañana y media tarde) y el mismo día",
     "/agendar 15/12 10:00 cambio de equipo sala 204"),
    ("recordatorios", "/recordatorios", "Próximos recordatorios (cancelar: /cancelar <id>)", "/recordatorios"),
    ("cancelar", "/cancelar <id>", "Cancela un recordatorio o evento", "/cancelar a1b2c3"),
    ("aprobar", "/aprobar <solicitud> <hash8> [código 2FA]", "Aprueba una solicitud repitiendo el hash",
     "/aprobar 9e1f2a 3c4d5e6f 123456"),
]
ALIAS = {"devolución": "devolucion", "préstamo": "prestamo", "help": "ayuda", "?": "ayuda", "pendiente": "pendientes",
         "recordatorio": "recordar", "agenda": "agendar", "buscar_equipo": "buscar"}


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
    out += [f"• {c['id'][:6]} · {casos.ETIQUETA[c['tipo']]} · {c['titulo'][:60]} ({c['estado']})" for c in mios]
    if libres:
        out.append(f"Sin asignar: {len(libres)}")
        out += [f"• {c['id'][:6]} · {casos.ETIQUETA[c['tipo']]} · {c['titulo'][:60]}" for c in libres[:5]]
    if sin:
        out.append(f"Solicitudes tuyas esperando aprobación: {sin}")
    if prox:
        out.append("Próximos recordatorios:")
        out += [f"• {p['legible']} · {p['texto'][:70]}" for p in prox]
    return "\n".join(out)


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
        return "Uso: /ticket <caso> [descripción]"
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


HANDLERS = {"ayuda": _ayuda, "asignar": _cmd_solicitud("asignacion", True), "cambio": _cmd_solicitud("cambio", True),
            "devolucion": _cmd_solicitud("devolucion", False), "prestamo": _prestamo, "buscar": _buscar,
            "pendientes": _pendientes, "ticket": _ticket, "cerrar": _cerrar, "recordar": _recordar,
            "agendar": _agendar, "recordatorios": _lista_rec, "cancelar": _cancelar, "aprobar": _aprobar}


def ejecutar(ctx: Ctx, mensaje: str) -> dict:
    if "chat" not in ctx.scopes:
        return _r("Tu clave no tiene permiso de chat.")
    cab, _, arg = mensaje.strip()[1:].partition(" ")
    cmd = ALIAS.get(cab.lower(), cab.lower())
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
