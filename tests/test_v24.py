"""v0.24: el correo se clasifica también por lo que pide (requerimiento real, consulta, seguimiento, resuelto,
informativo) y la IA externa puede tomar solo las preguntas que piden razonar."""
import importlib.util
from pathlib import Path

from app import buzon, casos, ia_externa, notify
from app.classifier import por_reglas, reglas_para_agente
from app.config import settings
from app.evaluacion_correos import CORREOS, evaluar
from tests.test_core import con  # noqa: F401
from tests.test_v20 import F, YO, _activar

object.__setattr__(settings, "classifier_llm", False)
spec = importlib.util.spec_from_file_location("clasificador_pc", Path(__file__).resolve().parents[1] /
                                              "deploy/windows/clasificador_pc.py")
cpc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cpc)


def test_evaluacion_mejor_que_antes():
    r = evaluar()
    assert r["nat_ahora"] >= 95 and r["caso_ahora"] >= 90, r["fallos"]
    assert r["nat_ahora"] > r["nat_antes"] and r["caso_ahora"] > r["caso_antes"]


def test_lo_citado_no_cuenta():
    # el «necesito» está en la cita del correo original; lo nuevo solo da las gracias
    c = por_reglas("RE: Préstamo", "Gracias, ya lo recibí.\n\nDe: Ana\nAsunto: Préstamo\nNecesito un notebook prestado")
    assert c.naturaleza == "resuelto" and not c.relevante


def test_pc_igual_que_servidor_con_naturaleza():
    r = reglas_para_agente()
    for a, c, *_ in CORREOS:
        s, p = por_reglas(a, c), cpc.clasificar(a, c, r)
        assert (p["tipo"], p["prioridad"], p["ticket"], p["naturaleza"]) == (s.tipo, s.prioridad, s.ticket_ref,
                                                                              s.naturaleza), a
    viejas = {k: v for k, v in r.items() if k != "naturaleza"}      # servidor antiguo: sin naturaleza, como antes
    assert "naturaleza" not in cpc.clasificar("Préstamo", "necesito un notebook", viejas)


def _mail(mid, asunto, cuerpo="", conv=""):
    return dict(message_id=mid, asunto=asunto, remitente="ana.rojas@aiep.cl", cuerpo=cuerpo, conversacion=conv)


def test_ingesta_por_naturaleza(con):  # noqa: F811
    r = casos.ingerir_correo(con, **_mail("<1>", "Consulta préstamo", "¿Cómo se solicita un préstamo de notebook?"))
    c = casos.obtener(con, r["caso_id"])
    assert r["accion"] == "creado" and c["naturaleza"] == "consulta" and c["prioridad"] == "baja"
    assert casos.ingerir_correo(con, **_mail("<2>", "Comunicado", "Les informamos la mantención programada del sábado"
                                             ))["accion"] == "ignorado"
    r = casos.ingerir_correo(con, **_mail("<3>", "Cuenta bloqueada", "No puedo ingresar, cuenta bloqueada", conv="C9"))
    casos.actualizar(con, r["caso_id"], YO, estado="esperando")
    r2 = casos.ingerir_correo(con, **_mail("<4>", "RE: Cuenta bloqueada", "Gracias, ya pude ingresar.", conv="C9"))
    assert r2["accion"] == "resuelto" and r2["caso_id"] == r["caso_id"]
    assert casos.obtener(con, r["caso_id"])["estado"] == "esperando"          # no se reabre: se ofrece cerrar
    assert "Dicen que ya quedó resuelto" in [n["titulo"] for n in notify.pendientes(con, YO, 0)]
    # «ya quedó» sin caso abierto no crea nada
    assert casos.ingerir_correo(con, **_mail("<5>", "RE: Préstamo", "Equipo recibido conforme"))["accion"] == "ignorado"


def test_resumen_cuenta_requerimientos_y_consultas(monkeypatch):
    def falso(*a, **k):
        return {"periodo": "semana", "total": 3, "correos": [
            buzon._limpio({"asunto": "Duda devolución", "extracto": "¿Qué necesito para la devolución?",
                           "tipo": "devolucion", "prioridad": "baja", "naturaleza": "consulta"}),
            buzon._limpio({"asunto": "Devolución Paula", "extracto": "se requiere retirar el equipo",
                           "tipo": "devolucion", "prioridad": "normal"}),          # agente antiguo: sin naturaleza
            buzon._limpio({"asunto": "Hola", "extracto": "almorzamos", "tipo": "otro", "prioridad": "normal"})]}
    monkeypatch.setattr(buzon, "buscar", falso)
    res = buzon.resumen(None, "diego", cuando="semana")
    assert res["naturalezas"] == {"requerimiento": 1, "consulta": 1, "informativo": 1}
    dev = res["grupos"][0]["correos"]
    assert [c["naturaleza"] for c in dev] == ["requerimiento", "consulta"]       # lo que pide acción primero
    t = buzon.texto_resumen(res)
    assert "requerimientos reales: 1 · consultas: 1" in t and "Duda devolución [consulta]" in t


def test_modo_para_razonar(con):  # noqa: F811
    ia_externa.guardar(con, F, YO, "gemini", "analisis", "AIzaPRUEBA")
    assert ia_externa.debe_usar(con, "analisis") and ia_externa.debe_usar(con, "respaldo")
    assert not ia_externa.debe_usar(con, "siempre")
    _activar(con, "respaldo")
    assert not ia_externa.debe_usar(con, "analisis")


def test_con_externa_ella_interpreta_las_instrucciones(con, monkeypatch):  # noqa: F811
    from app import assistant
    from app.evaluacion import LISTA_PEGADA
    from tests.test_v20 import _ctx, _ollama_caido
    ia_externa.guardar(con, F, YO, "gemini", "analisis", "AIzaPRUEBA")
    monkeypatch.setattr(ia_externa, "conversar", lambda *a, **k: {"respuesta": "Ext", "acciones": [], "motor": "G"})
    # instrucción (antes la tomaban las reglas): la interpreta la externa
    assert assistant.chat(_ctx(con), LISTA_PEGADA, client=_ollama_caido())["respuesta"] == "Ext"
    assert assistant.chat(_ctx(con), "cómo reparo el perfil de Outlook", client=_ollama_caido())["respuesta"] == "Ext"
    # consulta de datos simple: reglas locales, sin gastar la externa
    assert assistant.chat(_ctx(con), "cuántos equipos hay", client=_ollama_caido())["intencion"] == "inventario_resumen"

    def falla(*a, **k):
        raise ia_externa.IaError("sin red")
    monkeypatch.setattr(ia_externa, "conversar", falla)       # si la externa falla, las reglas responden
    assert assistant.chat(_ctx(con), "cuál es el proceso de baja por daño",
                          client=_ollama_caido())["intencion"] == "procedimiento"


def test_externa_habla_como_ivo_y_conoce_la_guia(con, monkeypatch):  # noqa: F811
    from app import assistant
    from tests.test_v20 import _ctx
    visto = {}

    def conversar(con, f, u, sistema, hist, entrada, tools, run):
        visto["sistema"], visto["tools"] = sistema, [t["function"]["name"] for t in tools]
        visto["guia"] = run("consultar_procedimiento", {"tema": "devolucion"})
        return {"respuesta": "ok", "acciones": [], "motor": "G"}
    monkeypatch.setattr(ia_externa, "conversar", conversar)
    assistant._externa(_ctx(con), "S", [], "x", [])
    assert "nunca digas" in visto["sistema"] and "consultar_procedimiento" in visto["tools"]
    assert "Guía de procedimientos" in visto["guia"]["texto"]


def test_lista_pegada_inicia_asignacion_y_no_baja(con):  # noqa: F811
    from app import assistant, intenciones
    from app.evaluacion import LISTA_PEGADA
    assert intenciones.clasificar(con, LISTA_PEGADA)[0] == "asignacion_lote"
    ctx = assistant.Ctx(con, YO, frozenset({"chat", "crear", "borradores"}), "windows")
    r = intenciones.resolver(ctx, LISTA_PEGADA)
    assert "3 colaborador" in r["respuesta"] and "baja" not in r["respuesta"].lower()
    b = [r["payload_json"] for r in con.execute("SELECT payload_json FROM borradores ORDER BY rowid")]
    assert len(b) == 3 and "Guiselle Alejandra Olivares Rosales" in b[1] and "Community Manager" in b[0]
    assert "Autorización entrega de equipo Daniela Muñoz" in b[0]
    # misma jefatura → un solo correo con «Nombre Apellido/Nombre Apellido» (Diego 14/12)
    con.execute("DELETE FROM borradores")
    intenciones.resolver(ctx, "Ana Maria Rojas Diaz | Analista | Jefa Uno\nLuis Soto | Técnico | jefa uno\n"
                              "Pedro Lara | Analista | Otro Jefe\nasignar equipos")
    asuntos = sorted(r["a"] for r in con.execute("SELECT json_extract(payload_json,'$.asunto') a FROM borradores"))
    assert asuntos == ["Autorización entrega de equipo Ana Rojas/Luis Soto", "Autorización entrega de equipo Pedro Lara"]


def test_ivo_aprende_procedimientos_con_aprobacion(con):  # noqa: F811
    from app import assistant, comandos
    from tests.test_v20 import _ctx
    ctx = _ctx(con)
    r = assistant.run_tool(ctx, "proponer_procedimiento", {"titulo": "Reseteo de token MFA", "cuando": "Pierde el celular",
                                                           "pasos": ["Ticket Aranda", "Avisar a Seguridad"]})
    pid = r["id"]
    assert assistant.run_tool(ctx, "consultar_procedimiento", {"tema": "token MFA"}).get("no_existe")  # aún no vale
    assert "Por aprobar" in comandos.ejecutar(ctx, "/procedimientos")["respuesta"]
    assert "aprobado" in comandos.ejecutar(ctx, f"/procedimientos aprobar {pid}")["respuesta"]
    t = assistant.run_tool(ctx, "consultar_procedimiento", {"tema": "token MFA"})["texto"]
    assert "Avisar a Seguridad" in t
    assert "Reseteo de token MFA" in assistant.run_tool(ctx, "consultar_procedimiento", {"tema": "lista"})["aprendidos"]
    assert "Guía" in assistant.run_tool(ctx, "consultar_procedimiento", {"tema": "devolucion"})["texto"]


def test_correo_revisado_en_el_chat(con):  # noqa: F811
    """Diego 14/12: ver el correo en el chat y autorizar el envío; el agente no lo toca hasta que decide."""
    from app import drafts
    U = "diego.morales@aiep.cl"
    datos = {"colaborador": "Raul Lagos", "equipo": "HP 840 G8", "motivo": "ingreso"}
    bid = drafts.create(con, U, "autorizacion", datos, revision=True)
    assert drafts.pending_for(con, U) == []
    v = drafts.vista(con, U, bid)
    assert v["estado"] == "revision" and "Raul Lagos" in v["texto"] and "<" not in v["texto"]
    assert drafts.vista(con, "otro@aiep.cl", bid) is None
    assert not drafts.decidir(con, "otro@aiep.cl", bid, "enviar")
    assert drafts.decidir(con, U, bid, "enviar") and not drafts.decidir(con, U, bid, "descartar")
    p = drafts.pending_for(con, U)[0]
    assert p["enviar"] and p["aprobado"]
    drafts.ack(con, U, bid, False, "agente antiguo")             # no salió: queda como borrador normal
    p = drafts.pending_for(con, U)[0]
    assert not p.get("enviar") and not p.get("aprobado")
    drafts.ack(con, U, bid, True, "borrador guardado")
    assert drafts.vista(con, U, bid)["estado"] == "created"
    b2 = drafts.create(con, U, "autorizacion", datos, revision=True)
    assert drafts.decidir(con, U, b2, "descartar") and drafts.vista(con, U, b2)["estado"] == "error"
