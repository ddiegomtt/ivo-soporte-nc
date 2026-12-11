"""Auth X-API-Key por usuario + saneamiento de logs (PII y secretos)."""
from __future__ import annotations

import hashlib
import hmac
import logging
import re

from fastapi import Header, HTTPException

from app.config import settings


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


# Scopes (capa preparada para el Blueprint AIEP: API key + scope por usuario).
SCOPES = {"crear", "aprobar", "borradores", "chat", "correos", "agente"}
DEFAULT_SCOPES = frozenset(SCOPES - {"agente"})   # "agente" solo si se declara explícito


def _parse_keys(raw: str) -> dict[str, tuple[str, frozenset[str]]]:
    """Formato: "usuario:clave[:scope1|scope2]" separados por coma."""
    out = {}
    for entry in filter(None, (p.strip() for p in raw.split(","))):
        parts = entry.split(":")
        if len(parts) < 2 or not parts[0] or not parts[1]:
            continue
        scopes = frozenset(s.strip() for s in parts[2].split("|") if s.strip()) if len(parts) > 2 else DEFAULT_SCOPES
        if scopes - SCOPES:
            raise ValueError(f"Scope desconocido en JARVIS_API_KEYS: {sorted(scopes - SCOPES)}")
        out[_sha(parts[1])] = (parts[0].strip().lower(), scopes)
    return out


_KEYS = _parse_keys(settings.api_keys_raw)


def reload_keys(raw: str) -> None:
    global _KEYS
    _KEYS = _parse_keys(raw)


def _lookup(x_api_key: str) -> tuple[str, frozenset[str]]:
    h = _sha(x_api_key)
    for known, val in _KEYS.items():
        if hmac.compare_digest(known, h):
            return val
    raise HTTPException(status_code=401, detail="X-API-Key inválida")


def require_user(x_api_key: str = Header(default="")) -> str:
    return _lookup(x_api_key)[0]


def require_principal(x_api_key: str = Header(default="")) -> tuple[str, frozenset[str]]:
    return _lookup(x_api_key)


def require_scope(scope: str):
    if scope not in SCOPES:
        raise ValueError(scope)

    def dep(x_api_key: str = Header(default="")) -> str:
        user, scopes = _lookup(x_api_key)
        if scope not in scopes:
            raise HTTPException(status_code=403, detail=f"Falta scope '{scope}'")
        return user
    return dep


def is_approver(user: str) -> bool:
    return user.lower() in settings.approvers


# --- Saneamiento -------------------------------------------------------------
_RUT = re.compile(r"\b\d{1,2}\.?\d{3}\.?\d{3}-[\dkK]\b")
_EMAIL = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_PHONE = re.compile(r"\+?56\s?9?\s?\d{4}\s?\d{4}\b")
_SECRET = re.compile(r"(?i)(password|contrase(?:ñ|n)a|clave|token|api[_-]?key|secret)\s*[:=]\s*\S+")
_BEARER = re.compile(r"(?i)bearer\s+[A-Za-z0-9\-._~+/]+=*")


def sanitize(text: str) -> str:
    text = _SECRET.sub(lambda m: f"{m.group(1)}=***", text)
    text = _BEARER.sub("Bearer ***", text)
    text = _RUT.sub("[RUT]", text)
    text = _EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", text)
    text = _PHONE.sub("[TEL]", text)
    return text


def redact_secrets(text: str) -> str:
    """Para guardar texto de correos: quita contraseñas, tokens y RUT; conserva correos (se necesitan)."""
    text = _SECRET.sub(lambda m: f"{m.group(1)}: [OCULTO]", text)
    text = _BEARER.sub("Bearer [OCULTO]", text)
    return _RUT.sub("[RUT]", text)


def contains_forbidden_pii(text: str) -> bool:
    """La guía prohíbe RUT y contraseñas en correos/Teams: bloquea borradores que los incluyan."""
    return bool(_RUT.search(text) or _SECRET.search(text))


class SanitizingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = sanitize(str(record.getMessage()))
        record.args = ()
        return True


def setup_logging() -> None:
    h = logging.StreamHandler()
    h.addFilter(SanitizingFilter())
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(logging.INFO)
