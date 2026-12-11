"""v0.7: preferencias (tema, cara, trato, burbuja) y tipo en los avisos."""
import os

import pytest

os.environ.setdefault("JARVIS_APPROVERS", "diego.morales@aiep.cl,jean.soto@aiep.cl")

from app import assistant, casos, notify, prefs, security  # noqa: E402
from tests.test_core import con  # noqa: E402,F401
from tests.test_v05 import FakeOllama  # noqa: E402


def test_primera_vez_y_nombre_de_cuenta(con):  # noqa: F811
    con.execute("INSERT INTO colaboradores(correo,nombre) VALUES ('diego.morales@aiep.cl','DIEGO ANDRES MORALES SOTO')")
    p = prefs.obtener(con, "diego.morales@aiep.cl")
    assert p["primera_vez"] and p["datos"]["nombre_cuenta"] == "Diego Morales"
    assert [t["id"] for t in p["temas"]] == ["noche", "oceano", "boreal", "atardecer", "grafito", "claro"]
    assert prefs.obtener(con, "jean.soto@aiep.cl")["datos"]["nombre_cuenta"] == "Jean Soto"   # sin planilla: desde el correo


def test_guardar_valida_y_limita(con):  # noqa: F811
    p = prefs.guardar(con, "diego", {"tema": "boreal", "cara": "anime", "orbe_tam": 500, "aviso_seg": 1,
                                     "posicion": "arriba-izquierda", "modo": "sistema"})
    d = p["datos"]
    assert not p["primera_vez"] and d["orbe_tam"] == 112 and d["aviso_seg"] == 5 and d["cara"] == "anime"
    for malo in ({"tema": "rosado"}, {"cara": "visor"}, {"posicion": "centro"}, {"admin": True}, {"trato": "apodo"}):
        with pytest.raises(ValueError):
            prefs.guardar(con, "diego", malo)
    d = prefs.guardar(con, "diego", {"trato": "apodo", "apodo": "<b>Dieguito</b>\n"})["datos"]
    assert d["apodo"] == "bDieguito/b" and prefs.trato(con, "diego") == "bDieguito/b"


def test_trato_llega_al_modelo(con):  # noqa: F811
    prefs.guardar(con, "jean.soto@aiep.cl", {"trato": "apodo", "apodo": "Jeancito"})
    fake = FakeOllama([{"role": "assistant", "content": "hola"}])
    assistant.chat(assistant.Ctx(con, "jean.soto@aiep.cl", frozenset(security.SCOPES), "windows"), "hola", client=fake)
    assert "«Jeancito»" in fake.calls[0]["messages"][0]["content"]


def test_aviso_lleva_tipo(con):  # noqa: F811
    casos.crear(con, tipo="cambio", titulo="Cambio de notebook en sede", origen="correo")
    n = notify.pendientes(con, "diego", 0)[0]
    assert n["tipo"] == "cambio" and n["cuerpo"] == "Cambio de notebook en sede"
