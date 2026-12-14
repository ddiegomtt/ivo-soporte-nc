"""Lanzador de los agentes de IVO para Windows, empaquetado como ivo-agentes.exe (PyInstaller, sin Python).

Uso: ivo-agentes.exe outlook | teams | excel | ad
Lee la configuración que deja la app de IVO en %APPDATA%\\IVO\\agentes.json (dirección y clave de este PC)
y usa el certificado de la CA interna copiado por el instalador en %ProgramData%\\IVO\\root.crt.
Las variables de entorno, si existen, tienen prioridad (instalación manual con instalar-ivo.ps1)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

AGENTES = {"outlook": "outlook_agent", "teams": "teams_agent", "excel": "excel_agent", "ad": "ad_agent"}


def configurar() -> None:
    f = Path(os.getenv("APPDATA", "")) / "IVO" / "agentes.json"
    try:
        datos = json.loads(f.read_text("utf-8"))
    except (OSError, ValueError):
        datos = {}
    for k, v in datos.items():
        if k.startswith(("JARVIS_", "GRAPH_")) and isinstance(v, str):
            os.environ.setdefault(k, v)
    if os.environ.get("JARVIS_PROXY"):        # el proxy que usa la app para llegar a IVO (httpx no lee el de Windows)
        os.environ.setdefault("HTTPS_PROXY", os.environ["JARVIS_PROXY"])
    if "JARVIS_KEY" in os.environ:
        os.environ.setdefault("JARVIS_API_KEY", os.environ["JARVIS_KEY"])   # nombre que usa el agente de Teams
    ca = Path(os.getenv("PROGRAMDATA", r"C:\ProgramData")) / "IVO" / "root.crt"
    if ca.exists():
        os.environ.setdefault("JARVIS_CA", str(ca))


def registro(cual: str) -> None:
    """Sin consola: la salida va a %LOCALAPPDATA%\\IVO\\agente-<cual>.log (se reinicia al pasar 2 MB)."""
    d = Path(os.getenv("LOCALAPPDATA", ".")) / "IVO"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"agente-{cual}.log"
    if f.exists() and f.stat().st_size > 2_000_000:
        f.unlink()
    sys.stdout = sys.stderr = open(f, "a", encoding="utf-8", buffering=1)


def probar_conexion(cual: str) -> str:
    """Primera línea del registro: a dónde y por dónde se conecta el agente, y si llega."""
    import httpx
    url = os.getenv("JARVIS_URL", "https://ivo.lan")
    via = os.getenv("HTTPS_PROXY") or "directo"
    try:
        httpx.get(url + "/health", verify=os.getenv("JARVIS_CA", True), timeout=10).raise_for_status()
        return f"agente {cual}: conectado a {url} ({via})"
    except httpx.HTTPError as e:
        return (f"agente {cual}: NO llega a {url} ({via}): {type(e).__name__} {e}. Si el chat de IVO sí conecta, "
                "falta el proxy de Windows (abre IVO para que lo entregue) o un firewall/antivirus bloquea ivo-agentes.exe.")


def main() -> int:
    cual = (sys.argv[1] if len(sys.argv) > 1 else "outlook").lower()
    if cual not in AGENTES:
        print(f"Agente desconocido: {cual}. Usa: {', '.join(AGENTES)}")
        return 2
    if sys.stdout is None or getattr(sys, "frozen", False):
        registro(cual)
    configurar()
    print(probar_conexion(cual))
    mod = __import__(AGENTES[cual])
    r = mod.main()
    return r if isinstance(r, int) else 0


if __name__ == "__main__":
    sys.exit(main())
