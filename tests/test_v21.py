"""v0.21: Ivo más inteligente — enrutador de intenciones, procedimientos, inventario visible y bucle que no se traba."""
import io

from openpyxl import load_workbook

from app import assistant, evaluacion, ia_externa, intenciones, inventario
from tests.test_core import con  # noqa: F401
from tests.test_v05 import FakeOllama, _call
from tests.test_v20 import _activar, _ctx


def test_set_de_evaluacion_completo(con):  # noqa: F811
    r = evaluacion.evaluar_offline(con)
    assert r["fallas"] == [], r["fallas"]


def test_puedo_visualizarlo_tras_el_inventario(con):  # noqa: F811
    # el caso de la captura: antes terminaba en «No pude cerrar la respuesta en pocos pasos»
    out = assistant.chat(_ctx(con), "puedo visualizarlo en alguna parte?", evaluacion.PREVIO_INV, client=FakeOllama([]))
    assert out["intencion"] == "exportar_inventario" and "Excel" in out["respuesta"]
    assert out["acciones"][0]["resultado"] == {"total": 2, "ruta": "/v1/equipos/exportar"}


def test_resumen_y_lista_con_datos_reales(con):  # noqa: F811
    t = assistant.chat(_ctx(con), "y que inventarios tienes?", client=FakeOllama([]))["respuesta"]
    assert "**2 equipos**" in t and "1 asignados y 1 sin asignar" in t and "HP 1" in t
    out = assistant.chat(_ctx(con), "cuántos equipos HP sin asignar hay", client=FakeOllama([]))
    assert "**1 equipos HP sin asignar**" in out["respuesta"] and "COM133582010003" in out["respuesta"]
    assert inventario.listar(con, marca="lenovo", asignado=True)["equipos"][0]["colaborador"] == "CLAUDIA ORTIZ"
    assert inventario.listar(con, marca="dell")["total"] == 0


def test_procedimiento_desde_la_guia(con):  # noqa: F811
    t = assistant.chat(_ctx(con), "cómo hago una devolución de equipo", client=FakeOllama([]))["respuesta"]
    assert "Devolución equipo <Nombre completo>" in t and "Activo.Fijo@aiep.cl" in t and "Información actualizada" in t
    # pedir hacerlo (con COM) no es preguntar el procedimiento
    assert intenciones.clasificar(con, "devuelve la COM123456 a bodega")[0] == ""


def test_exportar_excel(con):  # noqa: F811
    ws = load_workbook(io.BytesIO(inventario.exportar_xlsx(con))).active
    filas = list(ws.iter_rows(values_only=True))
    assert filas[0][0] == "COM / AF" and len(filas) == 3 and ws.auto_filter.ref


def test_bucle_repetido_cierra_con_respuesta(con):  # noqa: F811
    fake = FakeOllama([_call("estadisticas_inventario")] * 2 + [{"role": "assistant", "content": "Son 2 equipos."}])
    out = assistant.chat(_ctx(con), "compara las marcas de equipos y dime cuál conviene renovar", client=fake)
    assert out["respuesta"] == "Son 2 equipos." and len(out["acciones"]) == 1
    assert "tools" not in fake.calls[-1]          # la última vuelta va sin herramientas


def test_menos_herramientas_y_sin_herramientas_para_dudas_generales(con):  # noqa: F811
    fake = FakeOllama([{"role": "assistant", "content": "Paso 1…"}])
    assistant.chat(_ctx(con), "cómo reparo un perfil de Outlook dañado", client=fake)
    assert "tools" not in fake.calls[0] and "conocimiento de soporte TI" in fake.calls[0]["messages"][0]["content"]
    fake = FakeOllama([{"role": "assistant", "content": "ok"}])
    assistant.chat(_ctx(con), "recuérdame mañana a las 9 llamar a Jean", client=fake)
    assert {t["function"]["name"] for t in fake.calls[0]["tools"]} == {"recordar", "agendar"}


def test_historial_corto():
    h = [{"role": "user", "content": "x" * 5000}] * 20
    out = assistant._historial(h)
    assert len(out) == assistant.HIST_MENSAJES and all(len(m["content"]) == assistant.HIST_CHARS for m in out)


def test_respaldo_externo_aunque_el_local_haya_leido(con, monkeypatch):  # noqa: F811
    _activar(con, "respaldo")
    monkeypatch.setattr(ia_externa, "conversar", lambda *a, **k: {"respuesta": "Ext", "acciones": [], "motor": "G"})
    vacio = {"role": "assistant", "content": ""}
    fake = FakeOllama([_call("listar_equipos", marca="HP"), vacio, vacio])
    assert assistant.chat(_ctx(con), "analiza los equipos por modelo", client=fake)["respuesta"] == "Ext"
    # si el local ya creó algo, la externa NO reintenta (no se duplica)
    fake = FakeOllama([_call("recordar", cuando="mañana 9:00", texto="x"), vacio, vacio])
    assert assistant.chat(_ctx(con), "recuérdame mañana", client=fake)["respuesta"] != "Ext"

