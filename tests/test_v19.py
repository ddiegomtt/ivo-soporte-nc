"""v0.19: versión única (archivo VERSION) y actualización desde GitHub Releases (app + servidor)."""
import re
from pathlib import Path

import httpx
import pytest

RAIZ = Path(__file__).resolve().parent.parent


def test_version_unica():
    from app import version
    v = (RAIZ / "VERSION").read_text().strip()
    assert re.fullmatch(r"\d+\.\d+\.\d+", v)
    assert version.VERSION == v
    from app.main import app
    assert app.version == v
    # nadie más escribe el número a mano
    csproj = (RAIZ / "clients/windows/IVO/IVO.csproj").read_text(encoding="utf-8")
    assert re.search(r"<Version>\$\(\[System\.IO\.File\]::ReadAllText\(.*VERSION", csproj)
    assert 'version="0.' not in (RAIZ / "app/main.py").read_text(encoding="utf-8")
    assert "COPY VERSION" in (RAIZ / "Dockerfile").read_text()


def test_tupla():
    from app.version import tupla
    assert tupla("v0.19.0") == (0, 19, 0) and tupla("1.2.10") > tupla("1.2.9") and tupla("x") == (0, 0, 0)


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    from app import actualizador
    from app.config import settings
    monkeypatch.setenv("GITHUB_TOKEN", "t"); monkeypatch.setenv("GITHUB_REPO", "o/r")
    monkeypatch.setattr(type(settings), "data_dir", property(lambda s: tmp_path), raising=False)
    monkeypatch.setattr(actualizador, "VERSION", "0.18.0")
    return tmp_path


def _rel(tag="v0.19.0", servidor=True):
    v = tag.lstrip("v")
    assets = [{"name": f"IVO_{v}_x64-setup.exe", "url": "https://api.github.com/repos/o/r/releases/assets/1", "size": 2}]
    if servidor:
        assets.append({"name": f"ivo-servidor-{v}.tar.gz", "url": "https://api.github.com/repos/o/r/releases/assets/2", "size": 9})
    return {"tag_name": tag, "assets": assets}


def _cliente(rel, pedidos):
    def h(req: httpx.Request):
        pedidos.append(req.url.path)
        assert req.headers["Authorization"] == "Bearer t"
        if req.url.path.endswith("/releases/latest"):
            return httpx.Response(200, json=rel)
        if req.url.path.endswith("/assets/1"):
            assert req.headers["Accept"] == "application/octet-stream"
            return httpx.Response(200, content=b"MZ")
        raise AssertionError(f"no debía pedir {req.url}")      # nada de Actions si hay Release
    return httpx.Client(transport=httpx.MockTransport(h))


def test_release_trae_instalador_y_pide_actualizar_servidor(entorno):
    from app import actualizador
    (entorno / ".autoactualizar").touch()
    pedidos = []
    r = actualizador.traer(_cliente(_rel(), pedidos))
    assert r["version"] == "0.19.0" and r["nueva"] is True and r["commit"] == "v0.19.0"
    assert (entorno / "actualizaciones" / "IVO_0.19.0_x64-setup.exe").read_bytes() == b"MZ"
    assert r["servidor"] == {"actual": "0.18.0", "disponible": "0.19.0", "programada": True}
    assert (entorno / "actualizar.pedido").read_text().strip() == "0.19.0"
    # segunda vez: el instalador ya está, no lo baja de nuevo
    pedidos.clear()
    assert actualizador.traer(_cliente(_rel(), pedidos))["nueva"] is False
    assert not any(p.endswith("/assets/1") for p in pedidos)


def test_servidor_sin_servicio_avisa_en_vez_de_pedir(entorno):
    from app import actualizador
    r = actualizador.traer(_cliente(_rel(), []))
    assert r["servidor"]["programada"] is False and "actualizar.sh" in r["servidor"]["aviso"]
    assert not (entorno / "actualizar.pedido").exists()


def test_servidor_al_dia_no_pide(entorno, monkeypatch):
    from app import actualizador
    (entorno / ".autoactualizar").touch()
    monkeypatch.setattr(actualizador, "VERSION", "0.19.0")
    r = actualizador.traer(_cliente(_rel(), []))
    assert r["servidor"]["programada"] is False and not (entorno / "actualizar.pedido").exists()


def test_release_sin_instalador_es_error_claro(entorno):
    from app import actualizador
    rel = {"tag_name": "v0.19.0", "assets": []}
    with pytest.raises(actualizador.ActualizacionError, match="no trae"):
        actualizador.traer(_cliente(rel, []))


def test_actualizar_sh_sintaxis_y_servicio():
    import shutil
    import subprocess
    s = (RAIZ / "deploy/proxmox/actualizar.sh").read_text(encoding="utf-8")
    for clave in ("releases/latest", "ivo-actualizar.path", "actualizar.pedido", "ivo-actualizar.timer", "--solo-servicio"):
        assert clave in s
    if shutil.which("bash"):
        subprocess.run(["bash", "-n", str(RAIZ / "deploy/proxmox/actualizar.sh")], check=True)
