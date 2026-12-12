"""Botón «Actualizar» de la app: el servidor trae el último instalador de Windows desde GitHub Actions.

Solo descarga (no envía datos): usa un token de GitHub de solo lectura (fine-grained, permiso «Actions: Read»
sobre el repositorio) definido en .env como GITHUB_TOKEN, y el repositorio en GITHUB_REPO. Busca la última
ejecución exitosa del flujo windows.yml en main, baja el artefacto IVO-Windows (zip), extrae
IVO_x.y.z_x64-setup.exe y lo deja en data/actualizaciones, de donde la app lo descarga y verifica con SHA-256."""
from __future__ import annotations

import io
import logging
import os
import re
import zipfile
from pathlib import Path

import httpx

from app.config import settings

log = logging.getLogger("jarvis.actualizador")
_SETUP = re.compile(r"(?:^|/)(IVO_(\d+)\.(\d+)\.(\d+)_x64-setup\.exe)$")
API = "https://api.github.com"
MAX_ZIP = 400 * 1024 * 1024


class ActualizacionError(Exception):
    pass


def configurado() -> bool:
    return bool(os.getenv("GITHUB_TOKEN")) and bool(os.getenv("GITHUB_REPO"))


def _version_local(d: Path) -> tuple[int, int, int]:
    vs = [tuple(int(x) for x in m.groups()[1:]) for f in d.glob("IVO_*_x64-setup.exe") if (m := _SETUP.search(f.name))]
    return max(vs) if vs else (0, 0, 0)


def traer(client: httpx.Client | None = None) -> dict:
    token, repo = os.getenv("GITHUB_TOKEN", ""), os.getenv("GITHUB_REPO", "")
    if not (token and repo):
        raise ActualizacionError("Falta GITHUB_TOKEN y GITHUB_REPO en el .env del servidor (token de solo lectura de Actions).")
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
         "User-Agent": "ivo-servidor"}
    own = client is None
    client = client or httpx.Client(timeout=120, follow_redirects=True)
    try:
        r = client.get(f"{API}/repos/{repo}/actions/workflows/windows.yml/runs",
                       params={"branch": "main", "status": "success", "per_page": 1}, headers=h)
        if r.status_code in (401, 403, 404):
            raise ActualizacionError(f"GitHub rechazó el token o no ve el repositorio ({r.status_code}).")
        r.raise_for_status()
        runs = r.json().get("workflow_runs") or []
        if not runs:
            raise ActualizacionError("No hay compilaciones de Windows terminadas en GitHub.")
        run = runs[0]
        arts = client.get(f"{API}/repos/{repo}/actions/runs/{run['id']}/artifacts", headers=h).raise_for_status().json()
        art = next((a for a in arts.get("artifacts", []) if a["name"] == "IVO-Windows" and not a.get("expired")), None)
        if not art:
            raise ActualizacionError("La última compilación no tiene el instalador (artefacto vencido o ausente).")
        if art.get("size_in_bytes", 0) > MAX_ZIP:
            raise ActualizacionError("El artefacto es demasiado grande.")
        z = client.get(art["archive_download_url"], headers=h)
        z.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
            nombre = next((n for n in zf.namelist() if _SETUP.search(n)), None)
            if not nombre:
                raise ActualizacionError("El artefacto no trae IVO_x.y.z_x64-setup.exe.")
            m = _SETUP.search(nombre)
            archivo, ver = m.group(1), tuple(int(x) for x in m.groups()[1:])
            d = settings.data_dir / "actualizaciones"
            d.mkdir(parents=True, exist_ok=True)
            previa = _version_local(d)
            if ver <= previa:
                return {"version": ".".join(map(str, previa)), "nueva": False, "commit": run.get("head_sha", "")[:7]}
            tmp = d / (archivo + ".parcial")
            with zf.open(nombre) as src, tmp.open("wb") as dst:
                while b := src.read(1 << 20):
                    dst.write(b)
            tmp.replace(d / archivo)
        log.info("instalador %s traído desde GitHub (run %s)", archivo, run["id"])
        return {"version": ".".join(map(str, ver)), "nueva": True, "commit": run.get("head_sha", "")[:7]}
    except httpx.HTTPError as e:
        raise ActualizacionError(f"No pude conectar con GitHub: {e}") from e
    finally:
        if own:
            client.close()
