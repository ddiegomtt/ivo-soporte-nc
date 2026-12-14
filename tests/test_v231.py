import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "deploy/windows"))
from acceso import cabeceras  # noqa: E402


def test_cabeceras_sin_access(monkeypatch):
    monkeypatch.delenv("JARVIS_ACCESS", raising=False)
    assert cabeceras("k") == {"X-API-Key": "k"}
    assert cabeceras() == {}


def test_cabeceras_con_token_de_servicio(monkeypatch):
    monkeypatch.setenv("JARVIS_ACCESS", "abc.access:se:creto")
    assert cabeceras("k") == {"X-API-Key": "k", "CF-Access-Client-Id": "abc.access", "CF-Access-Client-Secret": "se:creto"}
    monkeypatch.setenv("JARVIS_ACCESS", "solo-id")
    assert cabeceras("k") == {"X-API-Key": "k"}
