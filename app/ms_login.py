"""«Iniciar sesión con Microsoft» (Entra ID, OIDC + PKCE). Apagado hasta que el .env tenga MS_CLIENT_ID y
MS_TENANT_ID (app registrada por Plataforma). Solo entra quien ya existe y está activo en el panel de IVO:
Microsoft confirma la identidad; los permisos los sigue dando IVO. Al entrar, el dispositivo recibe su propia
clave (como al vincular con código)."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import threading
import time

import httpx

TENANT = os.getenv("MS_TENANT_ID", "")
CLIENT = os.getenv("MS_CLIENT_ID", "")
SECRET = os.getenv("MS_CLIENT_SECRET", "")          # opcional (app web confidencial)
REDIRECT = os.getenv("MS_REDIRECT_URI", "https://jarvis.lan/auth/ms/callback")
_PEND: dict[str, tuple[str, str, str, float]] = {}  # state -> (verifier, nonce, etiqueta, t)
_LOCK = threading.Lock()
TTL = 600


class LoginError(ValueError):
    pass


def activo() -> bool:
    return bool(TENANT and CLIENT)


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def url_login(etiqueta: str = "") -> str:
    if not activo():
        raise LoginError("Inicio con Microsoft no configurado")
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    ahora = time.time()
    with _LOCK:
        for k in [k for k, v in _PEND.items() if ahora - v[3] > TTL]:
            del _PEND[k]
        _PEND[state] = (verifier, nonce, etiqueta[:60], ahora)
    q = httpx.QueryParams({
        "client_id": CLIENT, "response_type": "code", "redirect_uri": REDIRECT, "response_mode": "query",
        "scope": "openid profile email", "state": state, "nonce": nonce, "prompt": "select_account",
        "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256"})
    return f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/authorize?{q}"


def _validar_id_token(token: str, nonce: str) -> dict:
    import jwt
    jwks = jwt.PyJWKClient(f"https://login.microsoftonline.com/{TENANT}/discovery/v2.0/keys")
    key = jwks.get_signing_key_from_jwt(token).key
    claims = jwt.decode(token, key, algorithms=["RS256"], audience=CLIENT,
                        issuer=f"https://login.microsoftonline.com/{TENANT}/v2.0")
    if claims.get("nonce") != nonce or claims.get("tid") != TENANT:
        raise LoginError("Respuesta de Microsoft inválida")
    return claims


def canjear(code: str, state: str, client: httpx.Client | None = None, validar=_validar_id_token) -> tuple[str, str]:
    """Devuelve (correo, etiqueta). Lanza LoginError si algo no cuadra."""
    with _LOCK:
        pend = _PEND.pop(state, None)
    if not pend or time.time() - pend[3] > TTL:
        raise LoginError("La sesión de inicio venció. Intenta de nuevo.")
    verifier, nonce, etiqueta, _ = pend
    datos = {"client_id": CLIENT, "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT,
             "code_verifier": verifier, "scope": "openid profile email"}
    if SECRET:
        datos["client_secret"] = SECRET
    own = client is None
    client = client or httpx.Client(timeout=20)
    try:
        r = client.post(f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token", data=datos)
        if r.status_code != 200:
            raise LoginError("Microsoft rechazó el inicio de sesión")
        claims = validar(r.json()["id_token"], nonce)
    finally:
        if own:
            client.close()
    correo = (claims.get("preferred_username") or claims.get("email") or "").strip().lower()
    if "@" not in correo:
        raise LoginError("La cuenta no trae correo")
    return correo, etiqueta


def pagina_ok(clave: str) -> str:
    """Guarda la clave del dispositivo y vuelve a la app. La clave viaja solo en esta respuesta (TLS, no-store)."""
    valor = json.dumps(clave).replace("<", "\\u003c")
    return ("<!DOCTYPE html><meta charset=utf-8><title>IVO</title><script>"
            f"localStorage.k={valor};location.replace('/');</script>")
