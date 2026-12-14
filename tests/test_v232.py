"""v0.23.2: Ivo distingue al operador del colaborador del caso, arma el ticket de respaldo y no repite respuestas."""
from app import assistant, casos, evaluacion, intenciones
from tests.test_core import con  # noqa: F401
from tests.test_v05 import FakeOllama
from tests.test_v20 import _ctx

TEXTO_MALO = ("Ah, Kerry, te explico: el ticket de respaldo se genera cuando un caso ya está hecho. "
              "¿Qué estado tiene ese caso? ¿Está abierto, hecho o descartado?")


def _kerry(con):  # noqa: F811
    con.execute("INSERT INTO equipos(af,serie,marca,correo,fuente) VALUES ('COM555','SER555','HP','kerry.carrillo@aiep.cl','x')")
    return casos.crear(con, tipo="baja", titulo="Baja de cuenta Kerry Carrillo", solicitante="kerry.carrillo@aiep.cl",
                       avisar=False)


def test_captura_ticket_de_respaldo_con_el_caso_de_la_conversacion(con):  # noqa: F811
    cid = _kerry(con)
    casos.crear(con, tipo="ticket", titulo="Otro caso", solicitante="ana.perez@aiep.cl", avisar=False)
    out = assistant.chat(_ctx(con), "Que? Es para generar un ticket de respaldo", evaluacion.PREVIO_KERRY[:1],
                         client=FakeOllama([]))       # sin modelo: lo arma el código
    t = out["respuesta"]
    assert out["intencion"] == "ticket_respaldo" and "/aprobar" in t and "COM555" in t
    assert "Kerry Carrillo" in t and "atendido por ti" in t and "estado" not in t.lower()
    s = con.execute("SELECT accion, estado FROM solicitudes").fetchone()
    assert tuple(s) == ("ticket_respaldo", "pending_approval")
    assert casos.obtener(con, cid)["solicitud_id"]
    # la corrección «yo no soy Kerry» retoma el mismo ticket, no lo duplica ni repite la explicación
    out = assistant.chat(_ctx(con), "Yo no soy Kerry xd es la persona a quien le resolví el ticket",
                         evaluacion.PREVIO_KERRY, client=FakeOllama([]))
    assert "ya está listo" in out["respuesta"] and "/aprobar" in out["respuesta"]
    assert con.execute("SELECT count(*) FROM solicitudes").fetchone()[0] == 1


def test_respaldo_sin_caso_claro_pregunta_cual(con):  # noqa: F811
    _kerry(con)
    casos.crear(con, tipo="ticket", titulo="Impresora", solicitante="ana.perez@aiep.cl", avisar=False)
    t = assistant.chat(_ctx(con), "haz el ticket de respaldo", client=FakeOllama([]))["respuesta"]
    assert "/ticket" in t and "kerry.carrillo@aiep.cl" in t and "ana.perez@aiep.cl" in t
    assert not con.execute("SELECT count(*) FROM solicitudes").fetchone()[0]
    # preguntar cómo se hace no lo ejecuta
    assert intenciones.clasificar(con, "cómo se hace un ticket de respaldo")[0] != "ticket_respaldo"


def test_el_prompt_separa_operador_de_colaborador(con):  # noqa: F811
    _kerry(con)
    fake = FakeOllama([{"role": "assistant", "content": "Tienes un caso de baja."}])
    assistant.chat(_ctx(con), "qué casos de baja hay en aranda", client=fake)
    sistema = fake.calls[0]["messages"][0]["content"]
    assert "operador" in sistema and "Nunca lo llames por el nombre de un colaborador" in sistema
    assert "{" not in sistema                       # las plantillas se interpolan (antes quedaba la llave literal)
    res = {"casos": casos.listar(con), "total": 1}
    assert "colaborador_atendido" in assistant.para_modelo("listar_casos", res)
    assert "solicitante" not in assistant.para_modelo("listar_casos", res)


def test_no_repite_la_misma_respuesta_ante_una_correccion(con):  # noqa: F811
    hist = [{"role": "user", "content": "anota algo en el caso"}, {"role": "assistant", "content": TEXTO_MALO}]
    fake = FakeOllama([{"role": "assistant", "content": TEXTO_MALO.replace("explico", "explico mejor")},
                       {"role": "assistant", "content": "Perdón, entendido: tú resolviste el caso."}])
    out = assistant.chat(_ctx(con), "eso no es lo que te pedí, anota en el caso", hist, client=fake)
    assert out["respuesta"] == "Perdón, entendido: tú resolviste el caso." and len(fake.calls) == 2
    assert any("No la repitas" in m["content"] for m in fake.calls[1]["messages"] if m["role"] == "user")
    # si insiste en lo mismo, no se le muestra al usuario
    fake = FakeOllama([{"role": "assistant", "content": TEXTO_MALO}] * 2)
    out = assistant.chat(_ctx(con), "eso no es lo que te pedí, anota en el caso", hist, client=fake)
    assert out["respuesta"].startswith("Tienes razón, me enredé")
