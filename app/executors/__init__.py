"""Ejecutores post-aprobación. El servidor Proxmox NO escribe Excel: encola operaciones
que el agente del nodo Windows aplica (con .bak) sobre la copia sincronizada de OneDrive."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app import db, drafts
from app.approvals import GateError, payload_hash
from app.config import settings


def _append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def execute(con: sqlite3.Connection, sid: str, user: str) -> dict:
    with db.tx(con):
        row = con.execute("SELECT * FROM solicitudes WHERE id=?", (sid,)).fetchone()
        if not row or row["estado"] != "approved":
            raise GateError("Solo se ejecutan solicitudes aprobadas")
        payload = json.loads(row["payload_json"])
        if payload_hash(payload) != row["payload_hash"]:
            raise GateError("Hash no coincide; ejecución bloqueada")
        ops = payload["propuesta"]["operaciones"]
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        done = []
        for i, op in enumerate(ops):
            envelope = {"solicitud_id": sid, "op_index": i, "payload_hash": row["payload_hash"],
                        "aprobado_por": row["resuelto_por"], "ts": now, **op}
            if op["tipo"] == "excel_update":
                _append_jsonl(settings.excel_queue, envelope)
            elif op["tipo"] == "ticket_handoff":
                _append_jsonl(settings.tickets_outbox, envelope)
            elif op["tipo"] == "borrador_correo":
                # Se renderiza aquí (hash ya verificado) y queda para el agente Outlook del solicitante.
                plantilla = op["destino"].removeprefix("plantilla:")
                try:
                    bid = drafts.create(con, row["solicitante"], plantilla, op["datos"], solicitud_id=sid)
                    done.append(f"borrador_correo:{bid}")
                except drafts.TemplateError as e:
                    drafts.record_error(con, row["solicitante"], plantilla, str(e), solicitud_id=sid)
                    done.append("borrador_correo:error")
                continue
            done.append(op["tipo"])
        con.execute("UPDATE solicitudes SET estado='executed', ejecutado_en=datetime('now'), resultado=? WHERE id=?",
                    (json.dumps(done), sid))
        db.audit(con, user, "ejecutada", sid, ",".join(done))
        from app.casos import on_solicitud_ejecutada
        on_solicitud_ejecutada(con, sid, user)
    return {"id": sid, "encoladas": done}
