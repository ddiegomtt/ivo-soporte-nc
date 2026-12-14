"""Tickets de Aranda (mesadeayuda.aiep.cl) que sube el agente del PC con un navegador en segundo plano.

El servidor solo entrega lo que ya pasó por /aprobar (tickets_outbox, escrito por executors) y recibe el
resultado: número de ticket o la causa por la que quedó pendiente. Ivo nunca guarda la clave de Aranda."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path

from app import casos, db, notify
from app.config import settings
from app.security import _RUT

_CLAVE_VALOR = re.compile(r"^([^:\n]{2,60}):[ \t]*(.+)$", re.M)
_LINEA_RUT = re.compile(r"^\s*ru[tn]\b.*$\n?", re.I | re.M)


def sin_rut(texto: str) -> str:
    """Quita la línea «Rut: …» del formulario y cualquier RUT suelto: nunca llega a Aranda."""
    return _RUT.sub("", _LINEA_RUT.sub("", texto or "")).strip()


def catalogo() -> dict:
    """Categorías de Aranda que atiende el equipo: {categoría de Ivo: {ruta, grupo, obligatorios, campos}}.
    Archivo JSON en el servidor (ARANDA_CATEGORIAS, por defecto data/aranda_categorias.json)."""
    f = Path(os.getenv("ARANDA_CATEGORIAS", settings.data_dir / "aranda_categorias.json"))
    try:
        return json.loads(f.read_text("utf-8")).get("categorias", {})
    except (OSError, ValueError):
        return {}


def listar_categorias() -> str:
    cat = catalogo()
    if not cat:
        return ("Aún no hay catálogo de categorías de Aranda. Copia deploy/aranda_categorias.ejemplo.json a "
                "data/aranda_categorias.json en el servidor y deja solo las que atienden.")
    return "Categorías de Aranda que maneja Ivo:\n" + "\n".join(
        f"• {k} → {' > '.join(v.get('ruta', []))}" + (f" (grupo {v['grupo']})" if v.get("grupo") else "")
        for k, v in cat.items())


def _sin_encaje(t: dict, cat: dict) -> str:
    """Causa por la que el ticket no se sube, o "" si encaja en el catálogo. Ivo no adivina categorías."""
    c = t["datos"].get("categoria", "")
    if c not in cat:
        return (f"La categoría «{c}» no está en el catálogo de Aranda que atienden. "
                "Dime qué categoría usar o agrégala al catálogo.")
    d = {**{k.strip(): v.strip() for k, v in _CLAVE_VALOR.findall(t["datos"].get("descripcion", ""))}, **t["datos"]}
    for k, patron in cat[c].get("excluir", {}).items():      # p. ej. equipos de Sercotec (CDN): externos, a mano
        if re.search(patron, str(d.get(k) or ""), re.I):
            return f"{k} «{d[k]}» es un caso especial (externo): no se sube solo a Aranda; revísalo a mano."
    faltan = [k for k in cat[c].get("obligatorios", []) if not str(d.get(k) or "").strip()]
    return f"Al ticket le falta {', '.join(faltan)} (obligatorio en «{c}»)." if faltan else ""


def pendientes(con: sqlite3.Connection, usuario: str) -> list[dict]:
    """Tickets aprobados de las solicitudes de este usuario que aún no tienen número en Aranda.
    Los que no encajan en el catálogo quedan pendientes con aviso y no se entregan al agente."""
    if not settings.tickets_outbox.exists():
        return []
    hechos = {(r[0], r[1]) for r in con.execute("SELECT solicitud_id, op_index FROM ticket_envios WHERE ok IN (1, 2)")}
    suyas = {r[0] for r in con.execute("SELECT id FROM solicitudes WHERE lower(solicitante)=?", (usuario.lower(),))}
    out, cat = [], catalogo()
    for linea in settings.tickets_outbox.read_text(encoding="utf-8").splitlines():
        if not linea.strip():
            continue
        t = json.loads(linea)
        if t.get("destino") == "aranda" and t["solicitud_id"] in suyas and (t["solicitud_id"], t["op_index"]) not in hechos:
            t["datos"] = {**t["datos"], "descripcion": sin_rut(t["datos"].get("descripcion", ""))}
            if (afectado := (t["datos"].get("afectado") or "").lower()) and t["datos"].get("tipo") == "respaldo":
                # nombre y AF/serie del colaborador para los campos del especialista (el AF puede quedar en blanco)
                col = con.execute("SELECT nombre FROM colaboradores WHERE lower(correo)=?", (afectado,)).fetchone()
                eq = con.execute("SELECT af, serie, colaborador FROM equipos WHERE lower(correo)=? ORDER BY af LIMIT 1",
                                 (afectado,)).fetchone()
                t["datos"].setdefault("nombre", (col and col[0]) or (eq and (eq[2] or "").title()) or "")
                t["datos"].setdefault("af", (eq and (eq[0] or eq[1])) or "")
            if causa := _sin_encaje(t, cat):
                registrar(con, usuario, t["solicitud_id"], t["op_index"], t["payload_hash"], False, detalle=causa)
                continue
            out.append({**t, "aranda": cat[t["datos"]["categoria"]]})
    return out


def registrar(con: sqlite3.Connection, usuario: str, sid: str, op_index: int, payload_hash: str,
              ok: bool, numero: str = "", detalle: str = "", reintentar: bool = True) -> bool:
    """Guarda el resultado del agente. ok=2 en la tabla: falló sin reintento (pudo quedar enviado), se revisa a mano. Devuelve False si la solicitud no existe o el hash no coincide."""
    row = con.execute("SELECT payload_hash, payload_json FROM solicitudes WHERE id=?", (sid,)).fetchone()
    if not row or row["payload_hash"] != payload_hash:
        return False
    m = re.search(r"(?:RF|IM)-[\d-]+\d|\d{3,}", numero or "")      # RF-…/IM-… del portal de especialista o N°
    numero = m.group(0) if m else ""
    if ok and not numero:
        ok, detalle = False, detalle or "Aranda no mostró el número del ticket"
    op = json.loads(row["payload_json"])["propuesta"]["operaciones"][op_index]
    cid = op.get("datos", {}).get("caso_id")
    with db.tx(con):
        antes = con.execute("SELECT ok, detalle FROM ticket_envios WHERE solicitud_id=? AND op_index=?",
                            (sid, op_index)).fetchone()
        if antes and antes["ok"] == 1:
            return True                                 # ya tenía número: un reintento no duplica avisos
        con.execute("INSERT OR REPLACE INTO ticket_envios(solicitud_id, op_index, ok, numero, detalle) VALUES (?,?,?,?,?)",
                    (sid, op_index, 1 if ok else (0 if reintentar else 2), numero or None, detalle))
        db.audit(con, usuario, "aranda_ok" if ok else "aranda_pendiente", sid, numero or detalle)
        if ok:
            if cid:
                con.execute("UPDATE casos SET ticket_ref=COALESCE(ticket_ref, ?) WHERE id=?", (numero, cid))
                con.execute("UPDATE casos SET paso='af' WHERE id=? AND flujo='asignacion' AND paso='ticket'", (cid,))
                casos.evento(con, cid, usuario, "ticket", f"Aranda N° {numero}")
            notify.publicar(con, "Ticket subido a Aranda", f"Requerimiento N° {numero} creado.", cid,
                            usuario=usuario, tipo="flujo")
        elif not antes or antes["detalle"] != detalle:  # avisa una vez por causa, no en cada reintento
            if cid:
                casos.evento(con, cid, usuario, "ticket", f"pendiente en Aranda: {detalle}")
            notify.publicar(con, "Ticket pendiente en Aranda", detalle, cid, usuario=usuario,
                            push_titulo="Ticket pendiente en Aranda", tipo="flujo")
    return True
