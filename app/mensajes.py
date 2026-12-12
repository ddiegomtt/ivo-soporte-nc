"""Enlace de acceso a IVO por SMS o WhatsApp (además del correo), con la misma clave de API de Brevo.

- SMS: POST https://api.brevo.com/v3/transactionalSMS/send {sender, recipient, content, type}.
- WhatsApp por Brevo: POST https://api.brevo.com/v3/whatsapp/sendMessage {senderNumber, contactNumbers, templateId,
  params}. Requiere cuenta de WhatsApp activada en Brevo y una plantilla aprobada por Meta con la variable {{ENLACE}}.
- WhatsApp sin Brevo: enlace wa.me que abre WhatsApp en el PC del admin con el mensaje listo (lo envía él).
El texto lleva solo el enlace de un solo uso: sin nombres, contraseñas ni RUT."""
from __future__ import annotations

import json
import re
from urllib.parse import quote

import httpx

from app import correo_smtp, db

_REMITENTE = re.compile(r"^(?=.*[A-Za-z])[A-Za-z0-9 ]{3,11}$|^\d{3,15}$")


class MensajeError(ValueError):
    pass


def normalizar(tel: str) -> str:
    """«+56 9 1234 5678», «912345678», «56912345678» → «56912345678». Lanza si no parece un celular."""
    d = re.sub(r"\D", "", tel or "")
    if len(d) == 9 and d.startswith("9"):
        d = "56" + d
    if not (10 <= len(d) <= 15) or d.startswith("0"):
        raise MensajeError("Teléfono inválido: usa el formato +56 9 1234 5678")
    return d


def texto(url: str, tipo: str) -> str:
    que = "cambiar tu contraseña" if tipo == "restablecer" else "crear tu contraseña"
    return f"IVO Soporte TI: entra aquí para {que} (vence en 72 h, un solo uso): {url}"


def leer_canales(con) -> dict:
    r = con.execute("SELECT valor FROM ajustes WHERE clave='canales'").fetchone()
    c = json.loads(r["valor"]) if r else {}
    return {"sms_remitente": c.get("sms_remitente", "IVOSoporte"), "wa_numero": c.get("wa_numero", ""),
            "wa_plantilla": c.get("wa_plantilla")}


def guardar_canales(con, quien: str, sms_remitente: str, wa_numero: str, wa_plantilla: int | None) -> dict:
    sms_remitente = (sms_remitente or "").strip()
    if not _REMITENTE.match(sms_remitente):
        raise MensajeError("Remitente SMS: hasta 11 letras/números (o un número de hasta 15 dígitos)")
    wa = normalizar(wa_numero) if wa_numero.strip() else ""
    valor = {"sms_remitente": sms_remitente, "wa_numero": wa, "wa_plantilla": int(wa_plantilla) if wa_plantilla else None}
    con.execute("INSERT INTO ajustes(clave, valor) VALUES ('canales', ?) ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor, "
                "actualizado_en=datetime('now')", (json.dumps(valor),))
    db.audit(con, quien, "admin:canales", detalle=f"SMS {sms_remitente} · WhatsApp {'Brevo' if wa and wa_plantilla else 'wa.me'}")
    return valor


def _clave(con, fernet) -> str:
    cfg = correo_smtp.leer(con, fernet)
    if not cfg or cfg.get("tipo") != "brevo_api" or not cfg.get("password"):
        raise MensajeError("Para SMS o WhatsApp configura primero Brevo por API en «Correo de acceso» (clave xkeysib-).")
    return cfg["password"]


def _post(url: str, clave: str, cuerpo: dict, client: httpx.Client | None) -> dict:
    try:
        r = (client or httpx).post(url, json=cuerpo, timeout=15, headers={"api-key": clave, "accept": "application/json"})
    except httpx.HTTPError as e:
        raise MensajeError(f"No se pudo conectar con api.brevo.com ({type(e).__name__})") from None
    if r.status_code in (401, 403):
        raise MensajeError("Brevo rechazó la clave de API (o la IP no está autorizada en Brevo › Seguridad)")
    if r.status_code >= 400:
        try:
            msg = r.json().get("message", "")
        except ValueError:
            msg = ""
        if "credit" in msg.lower():
            msg = "sin créditos de SMS/WhatsApp en Brevo"
        raise MensajeError(f"Brevo respondió {r.status_code}: {msg[:160]}")
    try:
        return r.json()
    except ValueError:
        return {}


def enviar(con, fernet, canal: str, telefono: str, url: str, tipo: str, client: httpx.Client | None = None) -> dict:
    """Devuelve {"via": "sms" | "whatsapp" | "whatsapp_web", ...}."""
    numero = normalizar(telefono)
    msg = texto(url, tipo)
    c = leer_canales(con)
    if canal == "sms":
        _post("https://api.brevo.com/v3/transactionalSMS/send", _clave(con, fernet),
              {"sender": c["sms_remitente"], "recipient": numero, "content": msg, "type": "transactional", "tag": "ivo-acceso"}, client)
        return {"via": "sms", "telefono": numero[:-4] + "****"}
    if canal == "whatsapp":
        if c["wa_numero"] and c["wa_plantilla"]:
            _post("https://api.brevo.com/v3/whatsapp/sendMessage", _clave(con, fernet),
                  {"senderNumber": c["wa_numero"], "contactNumbers": [numero], "templateId": c["wa_plantilla"],
                   "params": {"ENLACE": url}}, client)
            return {"via": "whatsapp", "telefono": numero[:-4] + "****"}
        return {"via": "whatsapp_web", "whatsapp_url": f"https://wa.me/{numero}?text={quote(msg)}"}
    raise MensajeError("Canal desconocido")
