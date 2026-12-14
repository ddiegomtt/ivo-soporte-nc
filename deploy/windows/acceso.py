"""Cabeceras para llamar a IVO. Si IVO está publicado con Cloudflare Tunnel + Access, los agentes no pueden
hacer el login del navegador: pasan el token de servicio de Access (JARVIS_ACCESS="<client_id>:<client_secret>",
lo deja la app en agentes.json). En la red local (https://ivo.lan) JARVIS_ACCESS queda vacío y no se envía nada."""
from __future__ import annotations

import os


def cabeceras(clave: str | None = None) -> dict[str, str]:
    h = {"X-API-Key": clave} if clave else {}
    cid, _, secreto = os.getenv("JARVIS_ACCESS", "").strip().partition(":")
    if cid and secreto:
        h |= {"CF-Access-Client-Id": cid, "CF-Access-Client-Secret": secreto}
    return h
