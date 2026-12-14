"""Registro de casos: todo lo que llega (correo, Teams, chat) y lo que se hizo con ello.
Cambiar estado/nota/asignado es registro interno (sin compuerta). Lo que toca sistemas
externos (ticket de respaldo en Aranda, Excel) pasa por la compuerta de aprobación."""
from __future__ import annotations

import sqlite3
import uuid

from app import approvals, notify
from app.classifier import ETIQUETA, clasificar, correo_afectado
from app.schemas import Extraccion, Operacion, Propuesta
from app.security import redact_secrets

ESTADOS = ("nuevo", "en_curso", "esperando", "hecho", "descartado")
ABIERTOS = ("nuevo", "en_curso", "esperando")
PRIORIDADES = ("baja", "normal", "alta", "urgente")
CATEGORIA_ARANDA = {"cuenta": "Cuentas y accesos / Desbloqueo o restablecimiento",
                    "asignacion": "Administración / Guía de despacho", "devolucion": "Administración / Devolución",
                    "prestamo": "Administración / Préstamo de equipo", "cambio": "Administración / Cambio de equipo",
                    "baja": "Administración / Baja de activo", "ticket": "Soporte general", "otro": "Soporte general"}


class CasoError(ValueError):
    pass


def evento(con: sqlite3.Connection, caso_id: str, usuario: str | None, ev: str, detalle: str = "") -> None:
    con.execute("INSERT INTO caso_eventos(caso_id, usuario, evento, detalle) VALUES (?,?,?,?)",
                (caso_id, usuario, ev, redact_secrets(detalle)[:2000]))
    con.execute("UPDATE casos SET actualizado_en=datetime('now') WHERE id=?", (caso_id,))


def crear(con: sqlite3.Connection, *, tipo: str, titulo: str, detalle: str = "", solicitante: str = "",
          prioridad: str = "normal", origen: str = "manual", origen_ref: str | None = None,
          conversacion: str | None = None, ticket_ref: str | None = None, confianza: float | None = None,
          usuario: str | None = None, avisar: bool = True, naturaleza: str | None = None) -> str:
    if tipo not in ETIQUETA:
        raise CasoError(f"tipo inválido: {tipo}")
    if prioridad not in PRIORIDADES:
        raise CasoError(f"prioridad inválida: {prioridad}")
    cid = uuid.uuid4().hex[:10]
    con.execute("INSERT INTO casos(id, tipo, titulo, detalle, solicitante, prioridad, origen, origen_ref, conversacion,"
                " ticket_ref, confianza, asignado_a, naturaleza) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (cid, tipo, redact_secrets(titulo)[:300], redact_secrets(detalle)[:4000], solicitante, prioridad,
                 origen, origen_ref, conversacion, ticket_ref, confianza, None, naturaleza))
    clase = "Consulta · " if naturaleza == "consulta" else ("Seguimiento · " if naturaleza == "seguimiento" else "")
    evento(con, cid, usuario, "creado", f"{origen} · {clase}{ETIQUETA[tipo]}")
    if avisar:
        icono = "‼️ " if prioridad == "urgente" else ""
        notify.publicar(con, f"{icono}{clase}{ETIQUETA[tipo]}", titulo[:140], cid,
                        push_titulo=f"{icono}{'Nueva consulta' if clase else 'Nuevo caso'}: {ETIQUETA[tipo]}", tipo=tipo)
    return cid


def ingerir_correo(con: sqlite3.Connection, *, message_id: str, asunto: str, remitente: str, cuerpo: str,
                   conversacion: str = "", recibido: str = "", buzon: str = "", client=None) -> dict:
    """Llamado por el agente Outlook en cuanto llega un correo. Idempotente por Internet-Message-ID."""
    if not message_id:
        raise CasoError("message_id requerido")
    visto = con.execute("SELECT caso_id FROM correos_vistos WHERE message_id=?", (message_id,)).fetchone()
    if visto:
        return {"accion": "duplicado", "caso_id": visto["caso_id"]}
    from app import flujos                       # ¿responde a un procedimiento en curso (/asignar)?
    if cid := flujos.avanzar_por_correo(con, asunto, remitente, cuerpo):
        con.execute("INSERT INTO correos_vistos(message_id, caso_id) VALUES (?,?)", (message_id, cid))
        return {"accion": "flujo", "caso_id": cid}
    cl = clasificar(asunto, cuerpo, client)
    caso_id, accion = None, "ignorado"
    # ¿Pertenece a un caso abierto? (mismo hilo de Outlook o mismo n° de ticket)
    previo = None
    if conversacion:
        previo = con.execute(f"SELECT * FROM casos WHERE conversacion=? AND estado IN {ABIERTOS} "
                             "ORDER BY creado_en DESC LIMIT 1", (conversacion,)).fetchone()
    if not previo and cl.ticket_ref:
        previo = con.execute(f"SELECT * FROM casos WHERE ticket_ref=? AND estado IN {ABIERTOS} "
                             "ORDER BY creado_en DESC LIMIT 1", (cl.ticket_ref,)).fetchone()
    if previo and cl.naturaleza == "resuelto":       # «ya quedó»: no se reabre; se ofrece cerrarlo
        caso_id, accion = previo["id"], "resuelto"
        evento(con, caso_id, None, "correo", f"{remitente} indica que quedó resuelto: {asunto}")
        notify.publicar(con, "Dicen que ya quedó resuelto", f"{asunto[:110]} · ¿lo cierro?", caso_id,
                        push_titulo="Un caso abierto quedó resuelto", tipo="respuesta")
    elif previo:
        caso_id, accion = previo["id"], "actualizado"
        evento(con, caso_id, None, "correo", f"{remitente}: {asunto}")
        if previo["estado"] == "esperando":
            con.execute("UPDATE casos SET estado='en_curso' WHERE id=?", (caso_id,))
            evento(con, caso_id, None, "estado", "esperando → en_curso (llegó respuesta)")
        notify.publicar(con, "Respuesta en caso abierto", asunto[:140], caso_id, push_titulo="Novedad en un caso abierto",
                        tipo="respuesta")
    elif cl.relevante:
        caso_id = crear(con, tipo=cl.tipo, titulo=asunto or "(sin asunto)", detalle=cuerpo,
                        solicitante=correo_afectado(remitente, cuerpo), prioridad=cl.prioridad, origen="correo",
                        origen_ref=message_id, conversacion=conversacion or None, ticket_ref=cl.ticket_ref,
                        confianza=cl.confianza, naturaleza=cl.naturaleza)
        accion = "creado"
    con.execute("INSERT INTO correos_vistos(message_id, caso_id) VALUES (?,?)", (message_id, caso_id))
    return {"accion": accion, "caso_id": caso_id, "tipo": cl.tipo, "prioridad": cl.prioridad,
            "confianza": cl.confianza, "fuente": cl.fuente, "naturaleza": cl.naturaleza}


def obtener(con: sqlite3.Connection, cid: str) -> dict:
    r = con.execute("SELECT * FROM casos WHERE id=?", (cid,)).fetchone()
    if not r:
        raise CasoError("caso no existe")
    evs = con.execute("SELECT ts, usuario, evento, detalle FROM caso_eventos WHERE caso_id=? ORDER BY id", (cid,))
    return {**dict(r), "eventos": [dict(e) for e in evs]}


def listar(con: sqlite3.Connection, estado: str = "abiertos", tipo: str = "", asignado: str = "",
           limite: int = 50) -> list[dict]:
    q, args = "SELECT id, tipo, naturaleza, titulo, solicitante, estado, prioridad, asignado_a, ticket_ref, solicitud_id, paso, " \
              "creado_en, actualizado_en FROM casos WHERE 1=1", []
    if estado == "abiertos":
        q += f" AND estado IN {ABIERTOS}"
    elif estado == "hoy":
        q += " AND estado='hecho' AND date(cerrado_en)=date('now')"
    elif estado:
        q += " AND estado=?"
        args.append(estado)
    if tipo:
        q += " AND tipo=?"
        args.append(tipo)
    if asignado:
        q += " AND asignado_a=?"
        args.append(asignado)
    q += " ORDER BY CASE prioridad WHEN 'urgente' THEN 0 WHEN 'alta' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END, creado_en"
    return [dict(r) for r in con.execute(q + f" LIMIT {int(min(limite, 200))}", args)]


def actualizar(con: sqlite3.Connection, cid: str, usuario: str, *, estado: str | None = None,
               asignado_a: str | None = None, prioridad: str | None = None, ticket_ref: str | None = None,
               nota: str = "") -> dict:
    c = obtener(con, cid)
    if estado:
        if estado not in ESTADOS:
            raise CasoError(f"estado inválido: {estado}")
        if estado != c["estado"]:
            con.execute("UPDATE casos SET estado=?, cerrado_en=CASE WHEN ? IN ('hecho','descartado') "
                        "THEN datetime('now') ELSE NULL END WHERE id=?", (estado, estado, cid))
            evento(con, cid, usuario, "estado", f"{c['estado']} → {estado}")
    if asignado_a is not None and asignado_a != c["asignado_a"]:
        con.execute("UPDATE casos SET asignado_a=? WHERE id=?", (asignado_a or None, cid))
        evento(con, cid, usuario, "asignado", asignado_a or "(nadie)")
        if asignado_a and asignado_a != usuario:
            notify.publicar(con, "Te asignaron un caso", c["titulo"][:140], cid, usuario=asignado_a,
                            push_titulo="Te asignaron un caso", tipo="asignado")
    if prioridad:
        if prioridad not in PRIORIDADES:
            raise CasoError(f"prioridad inválida: {prioridad}")
        con.execute("UPDATE casos SET prioridad=? WHERE id=?", (prioridad, cid))
        evento(con, cid, usuario, "prioridad", prioridad)
    if ticket_ref:
        con.execute("UPDATE casos SET ticket_ref=? WHERE id=?", (ticket_ref, cid))
        evento(con, cid, usuario, "ticket", ticket_ref)
    if nota:
        evento(con, cid, usuario, "nota", nota)
    return obtener(con, cid)


def ticket_respaldo(con: sqlite3.Connection, cid: str, usuario: str, descripcion: str = "",
                    categoria: str = "", afectado: str = "", canal: str = "api"):
    """Prepara el ticket de respaldo (registro de un soporte ya hecho). Nace en pending_approval:
    nadie lo sube a Aranda sin que un aprobador confirme el hash."""
    c = obtener(con, cid)
    afectado = (afectado or c["solicitante"] or "").strip().lower()
    desc = redact_secrets(descripcion or f"{ETIQUETA[c['tipo']]}: {c['titulo']}. Soporte realizado por {usuario}.")
    p = Propuesta(accion="ticket_respaldo", evidencia=Extraccion(texto_usuario=desc))
    if not afectado or "@" not in afectado:
        p.problemas.append("Falta el correo del usuario afectado.")
        p.preguntas.append("¿A nombre de quién se registra el ticket? Indica su correo institucional.")
    else:
        p.operaciones.append(Operacion(tipo="ticket_handoff", destino="aranda", datos={
            "tipo": "respaldo", "categoria": categoria or CATEGORIA_ARANDA.get(c["tipo"], "Soporte general"),
            "afectado": afectado, "descripcion": desc, "estado_final": "Cerrado", "caso_id": cid,
            "resolutor": usuario}))
    out = approvals.create(con, p, canal, usuario, origen_ref=f"caso:{cid}")
    con.execute("UPDATE casos SET solicitud_id=? WHERE id=?", (out.id, cid))
    evento(con, cid, usuario, "ticket_respaldo", f"solicitud {out.id} · {out.estado} · hash {out.payload_hash[:8]}")
    return out


def on_solicitud_ejecutada(con: sqlite3.Connection, sid: str, usuario: str) -> None:
    for r in con.execute("SELECT id FROM casos WHERE solicitud_id=?", (sid,)).fetchall():
        evento(con, r["id"], usuario, "ejecutada", f"solicitud {sid} aprobada y encolada")


def resumen(con: sqlite3.Connection) -> dict:
    por_estado = dict(con.execute("SELECT estado, count(*) FROM casos GROUP BY estado").fetchall())
    por_tipo = dict(con.execute(f"SELECT tipo, count(*) FROM casos WHERE estado IN {ABIERTOS} GROUP BY tipo").fetchall())
    hoy = con.execute("SELECT count(*) FROM casos WHERE estado='hecho' AND date(cerrado_en)=date('now')").fetchone()[0]
    urg = con.execute(f"SELECT count(*) FROM casos WHERE estado IN {ABIERTOS} AND prioridad IN ('urgente','alta')"
                      ).fetchone()[0]
    return {"por_estado": por_estado, "abiertos_por_tipo": por_tipo, "hechos_hoy": hoy, "urgentes_abiertos": urg}
