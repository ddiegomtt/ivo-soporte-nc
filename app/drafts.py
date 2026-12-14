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
           enviar: bool = False) -> str:
    out = render(plantilla, datos)          # lanza TemplateError si faltan datos o hay RUT/clave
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
                       "ORDER BY creado_en", (usuario,)).fetchall()
    return [{"id": r["id"], "plantilla": r["plantilla"], **json.loads(r["payload_json"])} for r in rows]


def ack(con: sqlite3.Connection, usuario: str, bid: str, ok: bool, detalle: str = "") -> bool:
    r = con.execute("SELECT plantilla, payload_json FROM borradores WHERE id=? AND usuario=? AND estado='pending'",
                    (bid, usuario)).fetchone()
    if not r:
        return False
    p = json.loads(r["payload_json"] or "{}")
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
