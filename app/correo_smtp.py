"""Envío del correo de acceso a IVO por SMTP desde una casilla dedicada (Brevo por defecto: smtp-relay.brevo.com:587).

Solo lo usan las plantillas de acceso (invitación / restablecer contraseña): un destinatario, sin copias, y el
cuerpo lleva únicamente el enlace de un solo uso. El resto de correos siguen siendo borradores en Outlook.
Configuración: panel ⚙︎ › Administración › Correo de acceso (gana) o variables SMTP_* del .env.
La contraseña del panel se guarda cifrada (Fernet, llave derivada del pepper) y nunca vuelve al navegador.
"""
from __future__ import annotations

import json
import os
import re
import smtplib
import socket
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from app import db, dosfa

_CORREO = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_TAGS = re.compile(r"<[^>]+>")


class SmtpError(ValueError):
    pass


def _env() -> dict | None:
    if not os.getenv("SMTP_HOST"):
        return None
    return {"host": os.getenv("SMTP_HOST", ""), "puerto": int(os.getenv("SMTP_PORT", "587")),
            "usuario": os.getenv("SMTP_USER", ""), "password": os.getenv("SMTP_PASS", ""),
            "remitente": os.getenv("SMTP_FROM", "") or os.getenv("SMTP_USER", ""),
            "nombre": os.getenv("SMTP_NOMBRE", "IVO · Soporte TI"), "origen": "env"}


def leer(con, fernet) -> dict | None:
    """Configuración vigente (con contraseña descifrada) o None si no hay."""
    r = con.execute("SELECT valor FROM ajustes WHERE clave='smtp'").fetchone()
    if r:
        c = json.loads(r["valor"])
        c["password"] = dosfa.descifrar(fernet, c.pop("password_cifrada", "")) if c.get("password_cifrada") else ""
        c["origen"] = "panel"
        return c
    return _env()


def publica(con, fernet) -> dict:
    c = leer(con, fernet)
    if not c:
        return {"configurado": False}
    return {"configurado": True, "origen": c["origen"], "host": c["host"], "puerto": c["puerto"],
            "usuario": c["usuario"], "remitente": c["remitente"], "nombre": c.get("nombre", ""),
            "con_password": bool(c.get("password"))}


def guardar(con, fernet, quien: str, host: str, puerto: int, usuario: str, password: str | None,
            remitente: str = "", nombre: str = "") -> dict:
    host, usuario, remitente = host.strip(), usuario.strip(), (remitente or usuario).strip()
    if not re.fullmatch(r"[A-Za-z0-9.-]+", host or ""):
        raise SmtpError("Servidor SMTP inválido")
    if int(puerto) not in (465, 587, 2525):
        raise SmtpError("Usa el puerto 587 o 2525 (STARTTLS) o 465 (SSL)")
    if not _CORREO.match(remitente) or remitente.lower().endswith("@smtp-brevo.com"):
        raise SmtpError("Indica el correo remitente verificado (en Brevo el usuario SMTP no sirve como remitente)")
    previa = leer(con, fernet)
    if password is None or password == "":
        password = previa["password"] if previa and previa.get("origen") == "panel" else ""
    if not password:
        raise SmtpError("Falta la clave SMTP")
    password = password.strip()
    valor = {"host": host, "puerto": int(puerto), "usuario": usuario, "remitente": remitente,
             "nombre": (nombre or "IVO · Soporte TI").strip()[:60], "password_cifrada": dosfa.cifrar(fernet, password)}
    with db.tx(con):
        con.execute("INSERT INTO ajustes(clave, valor) VALUES ('smtp', ?) ON CONFLICT(clave) DO UPDATE SET "
                    "valor=excluded.valor, actualizado_en=datetime('now')", (json.dumps(valor),))
        db.audit(con, quien, "admin:smtp_configurado", detalle=f"{usuario} @ {host}:{puerto}")
    return publica(con, fernet)


def borrar(con, quien: str) -> None:
    with db.tx(con):
        con.execute("DELETE FROM ajustes WHERE clave='smtp'")
        db.audit(con, quien, "admin:smtp_borrado")


def enviar(cfg: dict, para: str, asunto: str, html: str, timeout: int = 8) -> None:
    """Un destinatario, TLS obligatorio con certificado verificado. Lanza SmtpError con un motivo legible."""
    if not _CORREO.match(para or ""):
        raise SmtpError("Destinatario inválido")
    msg = EmailMessage()
    msg["From"] = formataddr((cfg.get("nombre") or "IVO", cfg["remitente"]))
    msg["To"] = para
    msg["Subject"] = asunto
    msg["Message-ID"] = make_msgid(domain=cfg["remitente"].split("@")[1])
    texto = _TAGS.sub("", html.replace("</p>", "\n\n").replace("<br>", "\n")).replace("&#39;", "'").strip()
    msg.set_content(texto)
    msg.add_alternative(html, subtype="html")
    ctx = ssl.create_default_context()
    try:
        if int(cfg["puerto"]) == 465:
            s = smtplib.SMTP_SSL(cfg["host"], 465, timeout=timeout, context=ctx)
        else:
            s = smtplib.SMTP(cfg["host"], int(cfg["puerto"]), timeout=timeout)
            s.ehlo()
            s.starttls(context=ctx)
            s.ehlo()
        with s:
            if cfg.get("usuario"):
                s.login(cfg["usuario"], cfg["password"])
            s.send_message(msg, to_addrs=[para])
    except smtplib.SMTPAuthenticationError:
        raise SmtpError("El servidor rechazó el usuario o la clave SMTP") from None
    except smtplib.SMTPNotSupportedError:
        raise SmtpError("El servidor no ofrece STARTTLS en ese puerto") from None
    except socket.gaierror:
        raise SmtpError(f"No se resolvió {cfg['host']} (DNS de la VM)") from None
    except (TimeoutError, socket.timeout, ConnectionRefusedError):
        raise SmtpError(f"Sin conexión a {cfg['host']}:{cfg['puerto']}: la red parece bloquear ese puerto") from None
    except ssl.SSLError:
        raise SmtpError("Falló el cifrado TLS (¿un proxy intercepta el correo?)") from None
    except (OSError, smtplib.SMTPException) as e:
        raise SmtpError(f"No se pudo enviar por {cfg['host']}:{cfg['puerto']} ({type(e).__name__})") from None
