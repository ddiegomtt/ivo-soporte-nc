"""v0.20: app nativa iPhone/Android (Expo): push de Expo por celular, sin datos personales por defecto."""
import json

import pytest

from app import notify
from tests.test_core import con  # noqa: F401

U = "diego.morales@aiep.cl"
TOKEN = "ExponentPushToken[abcdefghij0123]"


def test_registrar_valida_token(con):  # noqa: F811
    notify.registrar_expo(con, U, TOKEN, "ios")
    notify.registrar_expo(con, U, TOKEN, "ios")          # repetir no duplica
    assert con.execute("SELECT count(*) FROM expo_tokens").fetchone()[0] == 1
    for malo in ("", "https://evil", "ExponentPushToken[x]", TOKEN + "]"):
        with pytest.raises(ValueError):
            notify.registrar_expo(con, U, malo)


def test_publicar_envia_sin_detalle_y_borra_caducados(con, monkeypatch):  # noqa: F811
    import httpx

    notify.registrar_expo(con, U, TOKEN, "android")
    notify.registrar_expo(con, "jean.soto@aiep.cl", "ExpoPushToken[otro0123456789]", "ios")
    enviados = []

    class R:
        def json(self):
            return {"data": [{"status": "error", "details": {"error": "DeviceNotRegistered"}}]}

    monkeypatch.setattr(httpx, "post", lambda url, json, timeout: enviados.append((url, json)) or R())
    monkeypatch.setattr(notify.threading, "Thread",
                        lambda target, args, daemon: type("T", (), {"start": lambda s: target(*args)})())
    from app import db
    monkeypatch.setattr(db, "connect", lambda p: type("C", (), {"executemany": lambda s, *a: con.executemany(*a),
                                                              "close": lambda s: None})())

    notify.publicar(con, "Préstamo de Juan Pérez vence hoy", "Notebook COM1234", usuario=U)
    url, msgs = enviados[0]
    assert url.startswith("https://exp.host/")
    assert [m["to"] for m in msgs] == [TOKEN]              # solo los celulares de ese usuario
    assert "Juan" not in json.dumps(msgs) and "COM1234" not in json.dumps(msgs)
    assert con.execute("SELECT count(*) FROM expo_tokens WHERE usuario=?", (U,)).fetchone()[0] == 0
