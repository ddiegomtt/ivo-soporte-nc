"""Avisos: tabla `notificaciones` (la burbuja de Windows la lee por stream) + push al celular
(Web Push para la PWA y push de Expo para la app nativa iPhone/Android)."""
from __future__ import annotations

import base64
import json
import logging
import re
import sqlite3
import threading

from app.config import settings

log = logging.getLogger("jarvis.notify")


def publicar(con: sqlite3.Connection, titulo: str, cuerpo: str = "", caso_id: str | None = None,
             usuario: str | None = None, push_titulo: str | None = None, tipo: str | None = None) -> int:
    cur = con.execute("INSERT INTO notificaciones(usuario, caso_id, tipo, titulo, cuerpo) VALUES (?,?,?,?,?)",
                      (usuario, caso_id, tipo, titulo, cuerpo))
    # Por defecto el push no lleva asunto ni nombres: pasa por servidores de Apple/Google (y de Expo).
    data = {"titulo": titulo if settings.push_detalle else (push_titulo or "Nuevo aviso de soporte"),
            "cuerpo": cuerpo if settings.push_detalle else "Abre la app para ver el detalle.",
            "caso_id": caso_id}
    tokens = [r["token"] for r in con.execute(
        "SELECT token FROM expo_tokens" + (" WHERE usuario=?" if usuario else ""), ((usuario,) if usuario else ()))]
    if tokens:
        threading.Thread(target=_send_expo, args=(settings.db_path, tokens, data), daemon=True).start()
    if push_enabled():
        subs = [dict(r) for r in con.execute(
            "SELECT * FROM push_subs" + (" WHERE usuario=?" if usuario else ""), ((usuario,) if usuario else ()))]
        if subs:
            threading.Thread(target=_send_push, args=(settings.db_path, subs, data), daemon=True).start()
    return cur.lastrowid


def pendientes(con: sqlite3.Connection, usuario: str, desde: int) -> list[dict]:
    rows = con.execute("SELECT id, ts, caso_id, tipo, titulo, cuerpo FROM notificaciones WHERE id>? AND "
                       "(usuario IS NULL OR usuario=?) ORDER BY id LIMIT 50", (desde, usuario)).fetchall()
    return [dict(r) for r in rows]


def ultimo_id(con: sqlite3.Connection) -> int:
    return con.execute("SELECT coalesce(max(id),0) FROM notificaciones").fetchone()[0]


# --- Web Push -------------------------------------------------------------------
def push_enabled() -> bool:
    return bool(settings.vapid_public and settings.vapid_private)


def suscribir(con: sqlite3.Connection, usuario: str, sub: dict) -> None:
    endpoint, keys = sub.get("endpoint", ""), sub.get("keys") or {}
    if not endpoint.startswith("https://") or not keys.get("p256dh") or not keys.get("auth"):
        raise ValueError("Suscripción push inválida")
    con.execute("INSERT OR REPLACE INTO push_subs(endpoint, usuario, p256dh, auth) VALUES (?,?,?,?)",
                (endpoint, usuario, keys["p256dh"], keys["auth"]))


EXPO_TOKEN = re.compile(r"^(ExponentPushToken|ExpoPushToken)\[[A-Za-z0-9_-]{10,}\]$")


def registrar_expo(con: sqlite3.Connection, usuario: str, token: str, plataforma: str = "") -> None:
    if not EXPO_TOKEN.match(token or ""):
        raise ValueError("Token de push inválido")
    con.execute("INSERT OR REPLACE INTO expo_tokens(token, usuario, plataforma) VALUES (?,?,?)",
                (token, usuario, (plataforma or "")[:10]))


def _send_expo(db_path, tokens: list[str], data: dict) -> None:
    import httpx

    from app import db

    msgs = [{"to": t, "title": data["titulo"], "body": data["cuerpo"], "data": {"caso_id": data["caso_id"]},
             "sound": "default", "channelId": "avisos"} for t in tokens]
    try:
        r = httpx.post("https://exp.host/--/api/v2/push/send", json=msgs, timeout=15)
        tickets = r.json().get("data", [])
    except (httpx.HTTPError, ValueError) as e:
        log.warning("push Expo falló (%s)", type(e).__name__)
        return
    caducados = [t for t, k in zip(tokens, tickets)
                 if isinstance(k, dict) and (k.get("details") or {}).get("error") == "DeviceNotRegistered"]
    if caducados:
        c = db.connect(db_path)
        c.executemany("DELETE FROM expo_tokens WHERE token=?", [(t,) for t in caducados])
        c.close()


def _send_push(db_path, subs: list[dict], data: dict) -> None:
    from pywebpush import WebPushException, webpush

    from app import db

    caducadas = []
    for s in subs:
        try:
            webpush({"endpoint": s["endpoint"], "keys": {"p256dh": s["p256dh"], "auth": s["auth"]}},
                    json.dumps(data, ensure_ascii=False), vapid_private_key=settings.vapid_private,
                    vapid_claims={"sub": settings.vapid_sub}, ttl=3600)
        except WebPushException as e:
            code = getattr(e.response, "status_code", None)
            if code in (404, 410):
                caducadas.append(s["endpoint"])
            log.warning("push falló (%s)", code)
    if caducadas:
        c = db.connect(db_path)
        c.executemany("DELETE FROM push_subs WHERE endpoint=?", [(e,) for e in caducadas])
        c.close()


def generar_vapid() -> tuple[str, str]:
    """Devuelve (pública, privada) en base64url para VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    k = ec.generate_private_key(ec.SECP256R1())
    priv = k.private_numbers().private_value.to_bytes(32, "big")
    pub = k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()  # noqa: E731
    return b64(pub), b64(priv)


if __name__ == "__main__":  # python -m app.notify
    pub, priv = generar_vapid()
    print(f"VAPID_PUBLIC_KEY={pub}\nVAPID_PRIVATE_KEY={priv}")
