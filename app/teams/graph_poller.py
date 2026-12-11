"""Conector Teams SIN endpoint público: polling saliente a Microsoft Graph con una cuenta de servicio.

Por qué así:
- Un bot "real" de Teams (Bot Framework) exige registro en Azure Bot Service y un endpoint HTTPS
  alcanzable desde Microsoft. Eso obliga a exponer el servidor o usar un túnel.
- Con polling, el servidor solo hace conexiones SALIENTES a graph.microsoft.com (el mismo tenant M365
  donde ya viven esos chats). Las imágenes se descargan y se procesan 100% en local.
- Enviar mensajes a chats con Graph requiere permiso DELEGADO (ChatMessage.Send / Chat.ReadWrite):
  por eso se usa una cuenta de servicio "Jarvis TI" (licencia M365) con token en caché local (MSAL).

Comandos en el chat (el bot solo responde a mensajes que lo mencionan o empiezan con "jarvis"):
  jarvis asignar a <correo|nombre>   (+ foto de etiqueta)  -> crea solicitud
  jarvis aprobar <id> <hash8>                               -> solo aprobadores
  jarvis rechazar <id> <hash8> <motivo>
  jarvis aclarar <id> <AF|serie|correo>                     -> crea nueva solicitud con el dato corregido
"""
from __future__ import annotations

import hashlib
import logging
import re
import time

import httpx

from app import approvals, db, executors
from app.config import settings
from app.matching import build_propuesta
from app.ocr.pipeline import extract
from app.schemas import Extraccion, IdLeido

log = logging.getLogger("jarvis.teams")
GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = ["Chat.ReadWrite", "ChatMessage.Send", "User.Read", "User.ReadBasic.All"]

CMD = re.compile(r"^\s*(?:@?jarvis\b[:,]?\s*)(?P<verbo>asignar|cambiar|prestar|devolver|aprobar|rechazar|aclarar)\b\s*(?P<resto>.*)$",
                 re.I | re.S)
ACCION = {"asignar": "asignacion", "cambiar": "cambio", "prestar": "prestamo", "devolver": "devolucion"}


def get_token() -> str:
    import msal

    cache = msal.SerializableTokenCache()
    if settings.graph_token_cache.exists():
        cache.deserialize(settings.graph_token_cache.read_text())
    app = msal.PublicClientApplication(settings.graph_client_id,
                                       authority=f"https://login.microsoftonline.com/{settings.graph_tenant_id}",
                                       token_cache=cache)
    accounts = app.get_accounts()
    res = app.acquire_token_silent(SCOPES, account=accounts[0]) if accounts else None
    if not res:
        flow = app.initiate_device_flow(scopes=SCOPES)        # primera vez: login interactivo de la cuenta de servicio
        print(flow["message"])
        res = app.acquire_token_by_device_flow(flow)
    if cache.has_state_changed:
        settings.graph_token_cache.parent.mkdir(parents=True, exist_ok=True)
        settings.graph_token_cache.write_text(cache.serialize())
    return res["access_token"]


_UPN: dict[str, str] = {}


def upn_of(c: httpx.Client, user_id: str) -> str:
    """chatMessage.from.user no trae UPN: se resuelve una vez por usuario y se cachea."""
    if user_id not in _UPN:
        r = c.get(f"{GRAPH}/users/{user_id}", params={"$select": "mail,userPrincipalName"})
        j = r.json() if r.status_code == 200 else {}
        _UPN[user_id] = (j.get("mail") or j.get("userPrincipalName") or user_id).lower()
    return _UPN[user_id]


def _plain(html: str) -> str:
    return re.sub(r"<[^>]+>", " ", html or "").replace("&nbsp;", " ").strip()


def _images(c: httpx.Client, chat_id: str, msg: dict) -> list[bytes]:
    out = []
    for m in re.finditer(r'src="[^"]*/hostedContents/([^/"]+)/\$value"', msg["body"].get("content", "")):
        r = c.get(f"{GRAPH}/chats/{chat_id}/messages/{msg['id']}/hostedContents/{m.group(1)}/$value")
        if r.status_code == 200:
            out.append(r.content)
    return out


def reply(c: httpx.Client, chat_id: str, text: str) -> None:
    c.post(f"{GRAPH}/chats/{chat_id}/messages", json={"body": {"contentType": "text", "content": text}})


def _fmt(s) -> str:
    if s.estado == "needs_clarification":
        qs = "\n".join(f"- {q}" for q in s.propuesta.preguntas) or "- Revisa los datos."
        return f"⚠️ Solicitud {s.id} necesita aclaración.\n{s.resumen}\n{qs}\nResponde: jarvis aclarar {s.id} <dato>"
    return (f"🟡 Solicitud {s.id} pendiente de aprobación.\n{s.resumen}\n"
            f"Para aprobar: jarvis aprobar {s.id} {s.payload_hash[:8]}")


def handle(c: httpx.Client, con, chat_id: str, msg: dict, user_upn: str) -> None:
    text = _plain(msg["body"].get("content", ""))
    m = CMD.match(text)
    if not m:
        return
    verbo, resto = m["verbo"].lower(), m["resto"].strip()
    try:
        if verbo in ("aprobar", "rechazar"):
            sid, h, *mot = resto.split(maxsplit=2)
            row = approvals.decide(con, sid, user_upn, verbo == "aprobar", h, " ".join(mot))
            if row["estado"] == "approved":
                r = executors.execute(con, sid, user_upn)
                reply(c, chat_id, f"✅ {sid} aprobada por {user_upn}. Encolado: {', '.join(r['encoladas'])}.")
            else:
                reply(c, chat_id, f"❌ {sid} rechazada.")
            return
        if verbo == "aclarar":
            sid, dato = resto.split(maxsplit=1)
            row = con.execute("SELECT payload_json FROM solicitudes WHERE id=?", (sid,)).fetchone()
            import json
            prev = json.loads(row["payload_json"])["propuesta"]
            ext = Extraccion(**prev["evidencia"])
            res = extract(text=dato)
            ext.ids = [IdLeido(**i) for i in res.ids] + [i for i in ext.ids if i.kind not in {x["kind"] for x in res.ids}]
            destino = dato if "@" in dato or not res.ids else ""
            s = approvals.clarify(con, sid, user_upn, build_propuesta(con, ext, prev["accion"], destino), "teams")
            reply(c, chat_id, _fmt(s))
            return
        # asignar/cambiar/prestar/devolver
        imgs = _images(c, chat_id, msg)
        destino = re.sub(r"^(?:a|para)\s+", "", resto, flags=re.I)
        res = extract(data=imgs[0] if imgs else None, text=resto)
        ext = Extraccion(image_sha256=hashlib.sha256(imgs[0]).hexdigest() if imgs else None,
                         ids=[IdLeido(**i) for i in res.ids], nombres=res.names, texto_usuario=resto,
                         warnings=res.warnings)
        s = approvals.create(con, build_propuesta(con, ext, ACCION[verbo], destino), "teams", user_upn,
                             f"{chat_id}/{msg['id']}")
        reply(c, chat_id, _fmt(s))
    except (approvals.GateError, ValueError) as e:
        reply(c, chat_id, f"No pude procesarlo: {e}")


def run_forever() -> None:
    con = db.connect()
    while True:
        try:
            with httpx.Client(headers={"Authorization": f"Bearer {get_token()}"}, timeout=30) as c:
                me = c.get(f"{GRAPH}/me").json()["id"]
                for chat_id in settings.teams_chat_ids:
                    cur = con.execute("SELECT last_modified FROM teams_cursor WHERE chat_id=?", (chat_id,)).fetchone()
                    since = cur["last_modified"] if cur else None
                    params = {"$top": 50, "$orderby": "lastModifiedDateTime desc"}
                    if since:
                        params["$filter"] = f"lastModifiedDateTime gt {since}"
                    msgs = c.get(f"{GRAPH}/chats/{chat_id}/messages", params=params).json().get("value", [])
                    for msg in sorted(msgs, key=lambda x: x["lastModifiedDateTime"]):
                        frm = (msg.get("from") or {}).get("user") or {}
                        if msg.get("messageType") != "message" or frm.get("id") == me:
                            continue
                        upn = upn_of(c, frm["id"])
                        handle(c, con, chat_id, msg, upn)
                    if msgs:
                        newest = max(x["lastModifiedDateTime"] for x in msgs)
                        con.execute("INSERT INTO teams_cursor VALUES (?,?) ON CONFLICT(chat_id) DO UPDATE "
                                    "SET last_modified=excluded.last_modified", (chat_id, newest))
        except Exception as e:  # noqa: BLE001
            log.error("Ciclo Teams falló: %s", type(e).__name__)
        time.sleep(settings.teams_poll_seconds)


if __name__ == "__main__":
    from app.security import setup_logging

    setup_logging()
    import sys

    list_chats() if "--list-chats" in sys.argv else run_forever()


def list_chats() -> None:
    """Primer uso: lista los chats de la cuenta de servicio para copiar TEAMS_CHAT_IDS."""
    with httpx.Client(headers={"Authorization": f"Bearer {get_token()}"}, timeout=30) as c:
        for ch in c.get(f"{GRAPH}/me/chats", params={"$expand": "members", "$top": 50}).json().get("value", []):
            names = ", ".join(m.get("displayName") or "?" for m in ch.get("members", []))
            print(ch["id"], "|", ch.get("chatType"), "|", ch.get("topic") or "-", "|", names)
