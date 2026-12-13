"""Botón «Actualizar»: el servidor trae la última versión publicada de IVO desde GitHub.

Fuente principal: la última GitHub Release (vX.Y.Z), que publica .github/workflows/windows.yml cuando sube el
archivo VERSION. De ahí baja IVO_x.y.z_x64-setup.exe a data/actualizaciones (la app lo descarga y verifica con
SHA-256) y, si la Release trae un servidor más nuevo que el que corre, deja data/actualizar.pedido: el servicio
ivo-actualizar de la VM (systemd .path) lo ve y corre deploy/proxmox/actualizar.sh solo, sin SCP ni SSH.

Respaldo: si el repositorio aún no tiene Releases o el token no puede leerlas, usa el artefacto IVO-Windows de la
última ejecución exitosa de windows.yml (como hasta 0.18).

Solo descarga (no envía datos). Token fine-grained de solo lectura en .env: GITHUB_TOKEN (permisos
«Contents: Read» para Releases y «Actions: Read» para el respaldo) y GITHUB_REPO=usuario/repo."""
from __future__ import annotations

import io
import logging
import os
import re
import zipfile
from pathlib import Path

import httpx

from app.config import settings
from app.version import VERSION, tupla

log = logging.getLogger("jarvis.actualizador")
_SETUP = re.compile(r"(?:^|/)(IVO_(\d+)\.(\d+)\.(\d+)_x64-setup\.exe)$")
_SERVIDOR = re.compile(r"^ivo-servidor-(\d+\.\d+\.\d+)\.tar\.gz$")
_TAG = re.compile(r"^v\d+\.\d+")
API = "https://api.github.com"
MAX_ZIP = 400 * 1024 * 1024
PEDIDO = "actualizar.pedido"          # lo vigila ivo-actualizar.path en la VM
AUTO = ".autoactualizar"              # lo deja actualizar.sh cuando el servicio de la VM está instalado


class ActualizacionError(Exception):
    pass


def configurado() -> bool:
    return bool(os.getenv("GITHUB_TOKEN")) and bool(os.getenv("GITHUB_REPO"))


def _dir() -> Path:
    d = settings.data_dir / "actualizaciones"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _version_local(d: Path) -> tuple[int, int, int]:
    vs = [tuple(int(x) for x in m.groups()[1:]) for f in d.glob("IVO_*_x64-setup.exe") if (m := _SETUP.search(f.name))]
    return max(vs) if vs else (0, 0, 0)


def _publicable(run: dict) -> bool:
    rama = run.get("head_branch") or ""
    return rama == "main" or bool(_TAG.match(rama))


def _release(client: httpx.Client, h: dict, repo: str) -> dict | None:
    """Última Release publicada, o None si no hay o el token no tiene «Contents: Read» (se usa el respaldo)."""
    r = client.get(f"{API}/repos/{repo}/releases/latest", headers=h)
    if r.status_code in (403, 404):
        return None
    if r.status_code == 401:
        raise ActualizacionError("GitHub rechazó el token (401).")
    r.raise_for_status()
    return r.json()


def _desde_release(client: httpx.Client, h: dict, rel: dict) -> dict:
    tag = rel.get("tag_name", "")
    asset = next((a for a in rel.get("assets") or [] if _SETUP.search(a.get("name", ""))), None)
    if not asset:
        raise ActualizacionError(f"La Release {tag} no trae IVO_x.y.z_x64-setup.exe.")
    if asset.get("size", 0) > MAX_ZIP:
        raise ActualizacionError("El instalador es demasiado grande.")
    m = _SETUP.search(asset["name"])
    archivo, ver = m.group(1), tuple(int(x) for x in m.groups()[1:])
    d = _dir()
    previa = _version_local(d)
    if ver <= previa:
        return {"version": ".".join(map(str, previa)), "nueva": False, "commit": tag}
    tmp = d / (archivo + ".parcial")
    with client.stream("GET", asset["url"], headers={**h, "Accept": "application/octet-stream"}) as r:
        r.raise_for_status()
        with tmp.open("wb") as dst:
            for b in r.iter_bytes(1 << 20):
                dst.write(b)
    tmp.replace(d / archivo)
    log.info("instalador %s traído de la Release %s", archivo, tag)
    return {"version": ".".join(map(str, ver)), "nueva": True, "commit": tag}


def _desde_actions(client: httpx.Client, h: dict, repo: str) -> dict:
    # Sin filtro de rama: las ejecuciones lanzadas por un tag v* traen head_branch = nombre del tag.
    r = client.get(f"{API}/repos/{repo}/actions/workflows/windows.yml/runs",
                   params={"status": "success", "per_page": 20}, headers=h)
    if r.status_code in (401, 403, 404):
        raise ActualizacionError(f"GitHub rechazó el token o no ve el repositorio ({r.status_code}).")
    r.raise_for_status()
    runs = [x for x in r.json().get("workflow_runs") or [] if _publicable(x)]
    if not runs:
        raise ActualizacionError("No hay Releases ni compilaciones de Windows terminadas en GitHub.")
    run = art = None
    for run in runs[:5]:
        arts = client.get(f"{API}/repos/{repo}/actions/runs/{run['id']}/artifacts", headers=h).raise_for_status().json()
        art = next((a for a in arts.get("artifacts", []) if a["name"] == "IVO-Windows" and not a.get("expired")), None)
        if art:
            break
    if not art:
        raise ActualizacionError("Las últimas compilaciones no tienen el instalador (artefacto vencido o ausente).")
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
        d = _dir()
        previa = _version_local(d)
        if ver <= previa:
            return {"version": ".".join(map(str, previa)), "nueva": False, "commit": run.get("head_sha", "")[:7]}
        tmp = d / (archivo + ".parcial")
        with zf.open(nombre) as src, tmp.open("wb") as dst:
            while b := src.read(1 << 20):
                dst.write(b)
        tmp.replace(d / archivo)
    log.info("instalador %s traído desde GitHub Actions (run %s)", archivo, run["id"])
    return {"version": ".".join(map(str, ver)), "nueva": True, "commit": run.get("head_sha", "")[:7]}


def _servidor(rel: dict) -> dict:
    """Si la Release trae un servidor más nuevo que el que corre, pide a la VM que se actualice sola."""
    tag = (rel.get("tag_name") or "").lstrip("v")
    tiene = any(_SERVIDOR.match(a.get("name", "")) for a in rel.get("assets") or [])
    out = {"actual": VERSION, "disponible": tag, "programada": False}
    if not tiene or tupla(tag) <= tupla(VERSION):
        return out
    if not (settings.data_dir / AUTO).exists():
        out["aviso"] = ("El servidor no tiene instalado el servicio de actualización automática: corre una vez "
                        "`sudo bash /opt/ivo/deploy/proxmox/actualizar.sh` en la VM.")
        return out
    (settings.data_dir / PEDIDO).write_text(tag + "\n", encoding="utf-8")
    log.info("actualización del servidor %s -> %s pedida a la VM", VERSION, tag)
    out["programada"] = True
    return out


def traer(client: httpx.Client | None = None) -> dict:
    token, repo = os.getenv("GITHUB_TOKEN", ""), os.getenv("GITHUB_REPO", "")
    if not (token and repo):
        raise ActualizacionError("Falta GITHUB_TOKEN y GITHUB_REPO en el .env del servidor (token de solo lectura).")
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
         "User-Agent": "ivo-servidor"}
    own = client is None
    client = client or httpx.Client(timeout=120, follow_redirects=True)
    try:
        rel = _release(client, h, repo)
        if rel is None:
            return _desde_actions(client, h, repo)
        r = _desde_release(client, h, rel)
        r["servidor"] = _servidor(rel)
        return r
    except httpx.HTTPError as e:
        raise ActualizacionError(f"No pude conectar con GitHub: {e}") from e
    finally:
        if own:
            client.close()
