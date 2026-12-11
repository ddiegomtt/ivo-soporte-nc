"""Borradores de correo: se renderizan en el servidor y el agente Outlook del usuario los
crea como BORRADOR en su buzón (COM). IVO nunca envía: el envío lo hace una persona."""
from __future__ import annotations

import json
import sqlite3
import uuid

from app import db
from app.mail_templates import TemplateError, render

__all__ = ["create", "record_error", "pending_for", "ack", "TemplateError"]


def create(con: sqlite3.Connection, usuario: str, plantilla: str, datos: dict, solicitud_id: str | None = None) -> str:
    out = render(plantilla, datos)          # lanza TemplateError si faltan datos o hay RUT/clave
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
    rows = con.execute("SELECT id, plantilla, payload_json FROM borradores WHERE usuario=? AND estado='pending' "
                       "ORDER BY creado_en", (usuario,)).fetchall()
    return [{"id": r["id"], "plantilla": r["plantilla"], **json.loads(r["payload_json"])} for r in rows]


def ack(con: sqlite3.Connection, usuario: str, bid: str, ok: bool, detalle: str = "") -> bool:
    cur = con.execute("UPDATE borradores SET estado=?, detalle=?, actualizado_en=datetime('now') "
                      "WHERE id=? AND usuario=? AND estado='pending'",
                      ("created" if ok else "error", detalle[:500], bid, usuario))
    if cur.rowcount:
        db.audit(con, usuario, "borrador_outlook_ok" if ok else "borrador_outlook_error", None, f"{bid} {detalle}")
    return bool(cur.rowcount)
