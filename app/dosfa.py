"""Verificación en dos pasos 100 % local: TOTP (RFC 6238, 6 dígitos, 30 s, SHA-1) compatible con Duo Mobile,
Microsoft Authenticator y Google Authenticator. Sin Duo Push ni servicios externos: el teléfono genera el código
y el servidor lo valida con el mismo secreto.

- El secreto se guarda cifrado (Fernet, llave derivada del pepper local); la base sola no sirve.
- Anti-repetición: un código ya usado no vale otra vez (se guarda el último contador).
- 10 códigos de respaldo de un solo uso (guardados con HMAC).
- Tras un código válido, ESA clave de dispositivo queda verificada 10 min (no se pide en cada clic)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import secrets
import struct
import time
import urllib.parse

from cryptography.fernet import Fernet, InvalidToken

DIGITOS, PASO, VENTANA = 6, 30, 1
EMISOR = "IVO Soporte TI"
GRACIA_S = 600


def fernet(pepper: bytes) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"ivo-2fa|" + pepper).digest()))


def nuevo_secreto() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _hotp(secreto: str, contador: int) -> str:
    k = base64.b32decode(secreto + "=" * (-len(secreto) % 8))
    h = hmac.new(k, struct.pack(">Q", contador), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    n = (struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 10 ** DIGITOS
    return str(n).zfill(DIGITOS)


def codigo(secreto: str, t: float | None = None) -> str:
    return _hotp(secreto, int((t or time.time()) // PASO))


def verificar(secreto: str, cod: str, ultimo: int, t: float | None = None) -> int | None:
    """Devuelve el contador usado si el código vale (y es posterior al último usado); si no, None."""
    cod = "".join(ch for ch in str(cod) if ch.isdigit())
    if len(cod) != DIGITOS:
        return None
    actual = int((t or time.time()) // PASO)
    for c in range(actual - VENTANA, actual + VENTANA + 1):
        if c > (ultimo or 0) and hmac.compare_digest(_hotp(secreto, c), cod):
            return c
    return None


def uri(secreto: str, cuenta: str) -> str:
    etq = urllib.parse.quote(f"{EMISOR}:{cuenta}")
    q = urllib.parse.urlencode({"secret": secreto, "issuer": EMISOR, "digits": DIGITOS, "period": PASO},
                               quote_via=urllib.parse.quote)
    return f"otpauth://totp/{etq}?{q}"


def qr_svg(texto: str) -> str:
    import segno
    buf = io.BytesIO()
    segno.make(texto, error="m").save(buf, kind="svg", scale=5, border=2, dark="#000", light="#fff", xmldecl=False,
                                      svgns=True, nl=False)
    return buf.getvalue().decode()


def respaldo() -> list[str]:
    alfa = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
    return ["".join(secrets.choice(alfa) for _ in range(4)) + "-" + "".join(secrets.choice(alfa) for _ in range(4))
            for _ in range(10)]


def cifrar(f: Fernet, s: str) -> str:
    return f.encrypt(s.encode()).decode()


def descifrar(f: Fernet, s: str) -> str | None:
    try:
        return f.decrypt(s.encode()).decode()
    except (InvalidToken, ValueError):
        return None
