"""Compuerta humana: toda escritura nace en pending_approval (o needs_clarification) con payload_hash SHA-256."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone

from app import db
from app.schemas import Propuesta, SolicitudOut
from app.security import is_approver


class GateError(Exception):
    pass


def canonical(obj: dict) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def payload_hash(payload: dict) -> str:
    return hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()


def resumen(p: Propuesta) -> str:
    e, c = p.equipo, p.colaborador
    partes = [p.accion.upper()]
    if e:
        partes.append(f"{e.marca or ''} {e.modelo or ''} AF {e.af or '?'} / S/N {e.serie or '?'}".strip())
    if c:
        partes.append(f"-> {c.nombre} <{c.correo}>")
    if p.problemas:
        partes.append("| Problemas: " + " ".join(p.problemas))
    return " ".join(partes)


def create(con: sqlite3.Connection, p: Propuesta, canal: str, solicitante: str, origen_ref: str = "") -> SolicitudOut:
    payload = {"v": 1, "propuesta": p.model_dump(mode="json"), "canal": canal, "solicitante": solicitante,
               "generado_en": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    h = payload_hash(payload)
    estado = "needs_clarification" if p.problemas or not p.operaciones else "pending_approval"
    sid = uuid.uuid4().hex[:12]
    with db.tx(con):
        con.execute("INSERT INTO solicitudes(id, canal, origen_ref, solicitante, accion, payload_json, payload_hash, estado)"
                    " VALUES (?,?,?,?,?,?,?,?)", (sid, canal, origen_ref, solicitante, p.accion, canonical(payload), h, estado))
        db.audit(con, solicitante, "creada", sid, f"{estado} {h[:12]}")
    return SolicitudOut(id=sid, estado=estado, payload_hash=h, propuesta=p, resumen=resumen(p))


def _load(con: sqlite3.Connection, sid: str) -> sqlite3.Row:
    row = con.execute("SELECT * FROM solicitudes WHERE id=?", (sid,)).fetchone()
    if not row:
        raise GateError("Solicitud no existe")
    return row


def decide(con: sqlite3.Connection, sid: str, user: str, approve: bool, hash_prefix: str, motivo: str = "") -> sqlite3.Row:
    """El aprobador debe repetir los primeros 8 caracteres del hash: confirma que aprueba ESTE payload."""
    if not is_approver(user):
        raise GateError("Usuario sin permiso de aprobación")
    with db.tx(con):
        row = _load(con, sid)
        if row["estado"] != "pending_approval":
            raise GateError(f"Estado actual {row['estado']}: no se puede decidir")
        if payload_hash(json.loads(row["payload_json"])) != row["payload_hash"]:
            db.audit(con, user, "integridad_fallida", sid)
            raise GateError("El payload fue modificado después de crearse (hash no coincide)")
        if len(hash_prefix) < 8 or not row["payload_hash"].startswith(hash_prefix.lower()):
            raise GateError("Prefijo de hash incorrecto")
        nuevo = "approved" if approve else "rejected"
        con.execute("UPDATE solicitudes SET estado=?, resuelto_por=?, resuelto_en=datetime('now'), motivo=? WHERE id=?",
                    (nuevo, user, motivo, sid))
        db.audit(con, user, nuevo, sid, motivo)
    return _load(con, sid)


def clarify(con: sqlite3.Connection, sid: str, user: str, nueva: Propuesta, canal: str) -> SolicitudOut:
    """Una aclaración no edita la solicitud: la reemplaza por una nueva (nuevo hash)."""
    with db.tx(con):
        row = _load(con, sid)
        if row["estado"] not in ("needs_clarification", "pending_approval"):
            raise GateError("Solo se aclaran solicitudes abiertas")
        con.execute("UPDATE solicitudes SET estado='rejected', motivo='reemplazada por aclaración', "
                    "resuelto_por=?, resuelto_en=datetime('now') WHERE id=?", (user, sid))
        db.audit(con, user, "reemplazada", sid)
    return create(con, nueva, canal, user, origen_ref=f"aclara:{sid}")
