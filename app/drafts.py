"""Borradores de correo: se renderizan en el servidor y el agente Outlook del usuario los
crea como BORRADOR en su buzón (COM). IVO nunca envía: el envío lo hace una persona."""
from __future__ import annotations

import json
import sqlite3
import uuid

from app import db
from app.mail_templates import TemplateError, render

__all__ = ["create", "record_error", "pending_for", "ack", "TemplateError", "ENVIABLES", "agente_activo"]

# Excepciones a «IVO nunca envía» (decisiones de Diego): el correo de acceso a IVO (12/12: destinatario fijo, sin CC,
# texto fijo) y el formulario de GD tras el «Autorizado» (14/12: en el hilo, interno, sin datos por completar).
# El agente Outlook valida lo mismo antes de enviar.
ENVIABLES = frozenset({"invitacion_ivo", "datos_gd"})
_ULTIMO_POLL: dict[str, float] = {}


def agente_activo(usuario: str, segundos: int = 120) -> bool:
    """¿El agente Outlook de este usuario pidió borradores hace poco?"""
    import time
    return time.monotonic() - _ULTIMO_POLL.get(usuario, -1e9) < segundos


def create(con: sqlite3.Connection, usuario: str, plantilla: str, datos: dict, solicitud_id: str | None = None,
           enviar: bool = False, revision: bool = False) -> str:
    """revision=True: el correo se muestra en el chat y espera que el usuario elija Enviar, Outlook o Descartar."""
    out = render(plantilla, datos)          # lanza TemplateError si faltan datos o hay RUT/clave
    if revision:
        out["revision"] = True
    if enviar:
        if plantilla == "datos_gd":             # Diego, 14/12: el formulario de GD tras el «Autorizado»
            if len(out["para"]) != 1 or not out["hilo_asunto"]:
                raise TemplateError("El formulario de GD se envía solo a un colaborador y en el hilo de la autorización")
        elif plantilla not in ENVIABLES or len(out["para"]) != 1 or out["cc"]:
            raise TemplateError("Solo el correo de acceso a IVO, a un único destinatario, se envía automáticamente")
        out["enviar"] = True
    bid = uuid.uuid4().hex[:12]
    con.execute("INSERT INTO borradores(id, usuario, solicitud_id, plantilla, payload_json) VALUES (?,?,?,?,?)",
                (bid, usuario, solicitud_id, plantilla, json.dumps(out, ensure_ascii=False)))
    db.audit(con, usuario, "borrador_creado", solicitud_id, f"{plantilla}:{bid}")
    return bid


def record_error(con: sqlite3.Connection, usuario: str, plantilla: str, detalle: str, solicitud_id: str | None = None):
    bid = uuid.uuid4().hex[:12]
    con.execute("INSERT INTO borradores(id, usuario, solicitud_id, plantilla, payload_json, estado, detalle) "
                "VALUES (?,?,?,?,?, 'error', ?)", (bid, usuario, solicitud_id, plantilla, "{}", detalle))
    db.audit(con, usuario, "borrador_error", solicitud_id, detalle)


def get(con: sqlite3.Connection, bid: str) -> dict | None:
    r = con.execute("SELECT * FROM borradores WHERE id=?", (bid,)).fetchone()
    return {**dict(r), "payload_json": json.loads(r["payload_json"])} if r else None


def pending_for(con: sqlite3.Connection, usuario: str) -> list[dict]:
    import time
    _ULTIMO_POLL[usuario] = time.monotonic()
    rows = con.execute("SELECT id, plantilla, payload_json FROM borradores WHERE usuario=? AND estado='pending' "
                       "AND coalesce(json_extract(payload_json, '$.revision'), 0) = 0 ORDER BY creado_en",
                       (usuario,)).fetchall()
    return [{"id": r["id"], "plantilla": r["plantilla"], **json.loads(r["payload_json"])} for r in rows]


def vista(con: sqlite3.Connection, usuario: str, bid: str) -> dict | None:
    """Lo que el chat muestra del correo: destinatarios, asunto y el texto (sin HTML)."""
    import html
    import re
    r = get(con, bid)
    if not r or r["usuario"] != usuario:
        return None
    p = r["payload_json"]
    texto = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"</(p|tr|div)>|<br\s*/?>", "\n", p.get("cuerpo_html", ""))))
    texto = "\n".join(" ".join(l.split()) for l in texto.splitlines() if l.strip())
    return {"id": bid, "para": p.get("para", []), "cc": p.get("cc", []), "asunto": p.get("asunto", ""),
            "texto": texto[:1500], "hilo": bool(p.get("responder_en_hilo") and p.get("hilo_asunto")),
            "estado": "revision" if p.get("revision") and r["estado"] == "pending" else r["estado"]}


def decidir(con: sqlite3.Connection, usuario: str, bid: str, accion: str) -> bool:
    """Enviar (el usuario lo aprobó en el chat), dejar en Outlook como borrador o descartar."""
    r = con.execute("SELECT payload_json FROM borradores WHERE id=? AND usuario=? AND estado='pending'",
                    (bid, usuario)).fetchone()
    p = json.loads(r["payload_json"]) if r else {}
    if not p.get("revision") or accion not in ("enviar", "outlook", "descartar"):
        return False
    p.pop("revision")
    if accion == "descartar":
        con.execute("UPDATE borradores SET estado='error', detalle='descartado en el chat', "
                    "actualizado_en=datetime('now') WHERE id=?", (bid,))
    else:
        if accion == "enviar":
            p["enviar"] = p["aprobado"] = True
        con.execute("UPDATE borradores SET payload_json=? WHERE id=?", (json.dumps(p, ensure_ascii=False), bid))
    db.audit(con, usuario, f"borrador_{accion}", None, bid)
    return True


def ack(con: sqlite3.Connection, usuario: str, bid: str, ok: bool, detalle: str = "") -> bool:
    r = con.execute("SELECT plantilla, payload_json FROM borradores WHERE id=? AND usuario=? AND estado='pending'",
                    (bid, usuario)).fetchone()
    if not r:
        return False
    p = json.loads(r["payload_json"] or "{}")
    if p.get("aprobado"):                        # enviado con el botón del chat
        from app import notify
        if ok:
            con.execute("UPDATE borradores SET estado='created', detalle=?, actualizado_en=datetime('now') WHERE id=?",
                        (detalle[:500], bid))
        else:                                    # no salió (agente antiguo, hilo no encontrado…): queda en Outlook
            p.pop("enviar"), p.pop("aprobado")
            con.execute("UPDATE borradores SET payload_json=?, detalle=? WHERE id=?",
                        (json.dumps(p, ensure_ascii=False), detalle[:500], bid))
        db.audit(con, usuario, "correo_enviado_chat" if ok else "correo_chat_a_borrador", None, bid)
        notify.publicar(con, "Correo enviado" if ok else "El correo quedó como borrador",
                        p.get("asunto", "")[:120] if ok else f"No lo envié: {detalle[:120]}. Queda en Outlook.",
                        usuario=usuario, push_titulo="Aviso de IVO", tipo="flujo")
        return True
    if p.get("enviar") and r["plantilla"] == "datos_gd":
        if ok:
            con.execute("UPDATE borradores SET estado='created', detalle=?, actualizado_en=datetime('now') WHERE id=?",
                        (detalle[:500], bid))
        else:                                   # no se pudo enviar (falta un dato, agente antiguo…): queda como borrador
            p.pop("enviar")
            con.execute("UPDATE borradores SET payload_json=?, detalle=? WHERE id=?",
                        (json.dumps(p, ensure_ascii=False), detalle[:500], bid))
        db.audit(con, usuario, "formulario_gd_enviado" if ok else "formulario_gd_a_borrador", None, bid)
        from app import notify
        notify.publicar(con, "Formulario de GD enviado" if ok else "Formulario de GD quedó como borrador",
                        ", ".join(p.get("para", [])) if ok else f"No lo envié: {detalle[:120]}. Revísalo en Outlook.",
                        usuario=usuario, push_titulo="Aviso de IVO", tipo="flujo")
        return True
    if p.get("enviar"):
        # Correo de acceso: se marca enviado y se borra el enlace de la base (es de un solo uso)
        con.execute("UPDATE borradores SET estado=?, detalle=?, payload_json=?, actualizado_en=datetime('now') "
                    "WHERE id=?", ("created" if ok else "error", detalle[:500],
                                   json.dumps({"para": p.get("para", []), "asunto": p.get("asunto", "")}), bid))
        para = ", ".join(p.get("para", []))
        db.audit(con, usuario, "admin:invitacion_enviada" if ok else "admin:invitacion_error", None,
                 f"{para} · {detalle}" if not ok else para)
        from app import notify
        notify.publicar(con, "Correo de acceso enviado" if ok else "No se pudo enviar el correo de acceso",
                        para if ok else f"{para}: {detalle[:120]}", usuario=usuario, push_titulo="Aviso de IVO")
        return True
    con.execute("UPDATE borradores SET estado=?, detalle=?, actualizado_en=datetime('now') WHERE id=?",
                ("created" if ok else "error", detalle[:500], bid))
    db.audit(con, usuario, "borrador_outlook_ok" if ok else "borrador_outlook_error", None, f"{bid} {detalle}")
    return True
