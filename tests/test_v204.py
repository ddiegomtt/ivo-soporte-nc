"""v0.20.4: el agente de Outlook que no responde dice la causa concreta y da el diagnóstico de PowerShell."""
import threading
import time

from app import buzon
from tests.test_core import con  # noqa: F401
from tests.test_v15 import YO


def test_agente_que_nunca_se_conecto_da_diagnostico(con):  # noqa: F811
    buzon._VISTO.pop(YO, None)
    r = buzon.buscar(con, YO, "x", "", espera=.3)
    assert "no se ha conectado" in r["error"] and "agente-outlook.log" in r["error"] and "Start-ScheduledTask" in r["error"]


def test_agente_que_dejo_de_conectarse_dice_desde_cuando(con):  # noqa: F811
    buzon._VISTO[YO] = time.time() - 600
    r = buzon.buscar(con, YO, "x", "", espera=.3)
    assert "no se conecta desde las" in r["error"]


def test_busqueda_tomada_espera_mas_y_si_no_termina_lo_dice(con):  # noqa: F811
    bid = buzon.encolar(con, YO, "x")
    buzon.pendientes(con, YO)                       # el agente la toma y no contesta
    t0 = time.monotonic()
    r = buzon.esperar(con, bid, segundos=.2, paso=.05, trabajo=.6)
    assert r == {"sin_respuesta": "en_curso"} and time.monotonic() - t0 >= .5
    assert "no terminó" in buzon.sin_respuesta(YO, r["sin_respuesta"])


def test_busqueda_lenta_que_termina_llega(con):  # noqa: F811
    bid = buzon.encolar(con, YO, "x")

    def agente():
        buzon.pendientes(con, YO)
        time.sleep(.5)                              # más que la espera inicial
        buzon.responder(con, YO, bid, [{"asunto": "hola"}])
    t = threading.Thread(target=agente)
    t.start()
    r = buzon.esperar(con, bid, segundos=.3, paso=.05, trabajo=2)
    t.join()
    assert r["resultados"][0]["asunto"] == "hola"


def test_ad_sin_agente_explica_rsat_y_dominio(con):  # noqa: F811
    from app import ad
    ad._VISTO.pop(YO, None)
    e = ad.consultar(con, YO, "usuario", "x.y", espera=.3)["error"]
    assert "RSAT" in e and "PartOfDomain" in e
    ad.pendientes(con, YO)
    e = ad.consultar(con, YO, "usuario", "x.y", espera=.3)["error"]
    assert "no responde" in e and "agente-ad.log" in e
