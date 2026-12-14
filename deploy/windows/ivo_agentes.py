"""Lanzador de los agentes de IVO para Windows, empaquetado como ivo-agentes.exe (PyInstaller, sin Python).

Uso: ivo-agentes.exe outlook | teams | excel | ad | diagnostico | aranda [--login | --prueba]
Lee la configuración que deja la app de IVO en %APPDATA%\\IVO\\agentes.json (dirección y clave de este PC)
y usa el certificado de la CA interna copiado por el instalador en %ProgramData%\\IVO\\root.crt.
Las variables de entorno, si existen, tienen prioridad (instalación manual con instalar-ivo.ps1)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

AGENTES = {"outlook": "outlook_agent", "teams": "teams_agent", "excel": "excel_agent", "ad": "ad_agent",
           "aranda": "aranda_agent"}


def configurar() -> None:
    f = Path(os.getenv("APPDATA", "")) / "IVO" / "agentes.json"
    try:
        datos = json.loads(f.read_text("utf-8"))
    except (OSError, ValueError):
        datos = {}
    # lo que deja la app manda: una variable JARVIS_URL vieja del usuario (jarvis.lan) dejaba al agente sin servidor
    for k, v in datos.items():
        if k.startswith(("JARVIS_", "GRAPH_")) and isinstance(v, str) and v:
            os.environ[k] = v
    if "JARVIS_KEY" in os.environ:
        os.environ.setdefault("JARVIS_API_KEY", os.environ["JARVIS_KEY"])   # nombre que usa el agente de Teams
    ca = Path(os.getenv("PROGRAMDATA", r"C:\ProgramData")) / "IVO" / "root.crt"
    # la CA interna solo sirve para ivo.lan; una URL pública (Cloudflare) usa los certificados normales
    if ca.exists() and (urlsplit(os.getenv("JARVIS_URL", "https://ivo.lan")).hostname or "").endswith(".lan"):
        os.environ.setdefault("JARVIS_CA", str(ca))


def registro(cual: str) -> None:
    """Sin consola: la salida va a %LOCALAPPDATA%\\IVO\\agente-<cual>.log (se reinicia al pasar 2 MB)."""
    d = Path(os.getenv("LOCALAPPDATA", ".")) / "IVO"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"agente-{cual}.log"
    if f.exists() and f.stat().st_size > 2_000_000:
        f.unlink()
    sys.stdout = sys.stderr = open(f, "a", encoding="utf-8", buffering=1)


def diagnostico(cual: str) -> str:
    """Primeras líneas del registro (y modo «diagnostico»): URL, IP resuelta, TCP y HTTPS con tiempos, sin mostrar la clave."""
    import socket
    import time

    import httpx

    from acceso import cabeceras
    url = os.getenv("JARVIS_URL", "https://ivo.lan").rstrip("/")
    u = urlsplit(url)
    puerto = u.port or (443 if u.scheme == "https" else 80)
    proxy = {k: v for k, v in os.environ.items() if k.upper() in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY")}
    out = [f"agente {cual}: URL {url} · clave {'sí' if os.getenv('JARVIS_KEY') else 'NO (abre IVO e inicia sesión)'} · "
           f"CA {os.getenv('JARVIS_CA', 'la de Windows')} · Cloudflare Access {'sí' if os.getenv('JARVIS_ACCESS') else 'no'} · "
           f"proxy {proxy or 'ninguno'}"]
    try:
        ips = sorted({a[4][0] for a in socket.getaddrinfo(u.hostname, puerto, type=socket.SOCK_STREAM)})
        out.append(f"  DNS {u.hostname} → {', '.join(ips)}")
    except OSError as e:
        ips = []
        out.append(f"  DNS {u.hostname}: FALLA {e} (falta en C:\\Windows\\System32\\drivers\\etc\\hosts)")
    for ip in ips:
        t = time.monotonic()
        try:
            socket.create_connection((ip, puerto), 5).close()
            r = "OK"
        except OSError as e:
            r = f"FALLA {e}"
        out.append(f"  TCP {ip}:{puerto} {r} ({time.monotonic() - t:.1f} s)")
    for ruta, clave in (("/health", False), ("/agent/busquedas", True)):
        t = time.monotonic()
        try:
            r = httpx.get(url + ruta, verify=os.getenv("JARVIS_CA", True), timeout=10,
                          headers=cabeceras(os.getenv("JARVIS_KEY", "") if clave else None))
            res = f"HTTP {r.status_code}" + (" (clave rechazada)" if r.status_code in (401, 403) else "")
        except httpx.HTTPError as e:
            res = f"FALLA {type(e).__name__} {e}"
        out.append(f"  GET {ruta} {res} ({time.monotonic() - t:.1f} s)")
    return "\n".join(out)


def main() -> int:
    cual = (sys.argv[1] if len(sys.argv) > 1 else "outlook").lower()
    if cual == "diagnostico":      # ivo-agentes.exe diagnostico → %LOCALAPPDATA%\\IVO\\agente-diagnostico.log
        if sys.stdout is None or getattr(sys, "frozen", False):
            registro(cual)
        configurar()
        print(diagnostico(cual))
        return 0
    if cual not in AGENTES:
        print(f"Agente desconocido: {cual}. Usa: {', '.join(AGENTES)}")
        return 2
    if sys.stdout is None or getattr(sys, "frozen", False):
        registro(cual)
    configurar()
    print(diagnostico(cual))
    mod = __import__(AGENTES[cual])
    r = mod.main()
    return r if isinstance(r, int) else 0


if __name__ == "__main__":
    sys.exit(main())
