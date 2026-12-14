"""v0.6: correos en tiempo real → casos, avisos, ticket de respaldo con compuerta."""
import json
import os

import pytest

os.environ.setdefault("JARVIS_APPROVERS", "diego.morales@aiep.cl,jean.soto@aiep.cl")

from app import approvals, assistant, casos, executors, notify, security  # noqa: E402
from app.classifier import por_reglas  # noqa: E402
from app.config import settings  # noqa: E402
from tests.test_core import con  # noqa: E402,F401
from tests.test_v05 import FakeOllama, _call  # noqa: E402

object.__setattr__(settings, "classifier_llm", False)


@pytest.mark.parametrize("asunto,cuerpo,tipo", [
    ("Desbloqueo de cuenta", "Hola, mi usuario quedó bloqueado", "cuenta"),
    ("Consulta", "Olvidé mi clave y no puedo ingresar al correo", "cuenta"),
    ("[Aranda] Se le ha asignado el caso N° 458812", "Caso 458812: falla impresora piso 3", "ticket"),
    ("Solicitud de cambio de equipo", "El notebook está lento, solicito reemplazo de equipo", "cambio"),
    ("Nuevo ingreso lunes", "Ingresa una asesora, necesita un notebook", "asignacion"),
    ("Desvinculación Juan Pérez", "Favor coordinar la devolución del equipo", "devolucion"),
    ("Préstamo de notebook", "Necesitamos un equipo en préstamo para el evento", "prestamo"),
    ("Robo de equipo", "Se adjunta constancia de denuncia", "baja"),
    ("Boletín mensual", "webinar de bienestar, unsubscribe", "otro"),
    ("Almuerzo viernes", "¿Vamos?", "otro"),
])
def test_clasificador(asunto, cuerpo, tipo):
    assert por_reglas(asunto, cuerpo).tipo == tipo


def test_aranda_sobre_cuenta_es_cuenta_con_ticket():
    c = por_reglas("Aranda: nuevo caso 77881", "Usuario solicita desbloqueo de cuenta, urgente")
    assert c.tipo == "cuenta" and c.ticket_ref == "77881" and c.prioridad == "urgente"


def _mail(mid, asunto, cuerpo="", remitente="ana.rojas@aiep.cl", conv=""):
    return dict(message_id=mid, asunto=asunto, remitente=remitente, cuerpo=cuerpo, conversacion=conv)


def test_ingesta_crea_deduplica_y_agrupa_hilo(con):  # noqa: F811
    r = casos.ingerir_correo(con, **_mail("<a@x>", "Desbloqueo de cuenta", "clave: Hunter22 rut 15.820.480-0", conv="C1"))
    assert r["accion"] == "creado" and r["tipo"] == "cuenta"
    c = casos.obtener(con, r["caso_id"])
    assert "Hunter22" not in c["detalle"] and "15.820" not in c["detalle"]       # no se guardan claves ni RUT
    assert c["solicitante"] == "ana.rojas@aiep.cl" and c["prioridad"] == "alta"
    assert casos.ingerir_correo(con, **_mail("<a@x>", "Desbloqueo de cuenta"))["accion"] == "duplicado"
    casos.actualizar(con, r["caso_id"], "diego.morales@aiep.cl", estado="esperando")
    r2 = casos.ingerir_correo(con, **_mail("<b@x>", "RE: Desbloqueo de cuenta", "¿alguna novedad?", conv="C1"))
    assert r2["accion"] == "actualizado" and r2["caso_id"] == r["caso_id"]
    assert casos.obtener(con, r["caso_id"])["estado"] == "en_curso"            # volvió la respuesta
    assert casos.ingerir_correo(con, **_mail("<c@x>", "Almuerzo viernes"))["accion"] == "ignorado"
    titulos = [n["titulo"] for n in notify.pendientes(con, "diego.morales@aiep.cl", 0)]
    assert titulos == ["Cuenta / acceso", "Respuesta en caso abierto"]


def test_ticket_por_numero_agrupa(con):  # noqa: F811
    r = casos.ingerir_correo(con, **_mail("<1>", "Aranda caso 458812 asignado", remitente="noreply@aranda.aiep.cl",
                                          cuerpo="Solicitante: pedro.soto@aiep.cl"))
    assert casos.obtener(con, r["caso_id"])["solicitante"] == "pedro.soto@aiep.cl"
    r2 = casos.ingerir_correo(con, **_mail("<2>", "Aranda caso 458812 actualizado", remitente="noreply@aranda.aiep.cl"))
    assert r2["accion"] == "actualizado" and r2["caso_id"] == r["caso_id"]


def test_ticket_respaldo_pasa_por_compuerta(con):  # noqa: F811
    r = casos.ingerir_correo(con, **_mail("<t>", "Desbloqueo de cuenta", "usuario bloqueado"))
    casos.actualizar(con, r["caso_id"], "jean.soto@aiep.cl", estado="hecho", nota="desbloqueada en AD")
    s = casos.ticket_respaldo(con, r["caso_id"], "jean.soto@aiep.cl", descripcion="Desbloqueo de cuenta en AD")
    assert s.estado == "pending_approval"
    op = s.propuesta.operaciones[0]
    assert op.tipo == "ticket_handoff" and op.datos["afectado"] == "ana.rojas@aiep.cl" and op.datos["tipo"] == "respaldo"
    assert not settings.tickets_outbox.exists()                                # nada sale sin aprobación
    approvals.decide(con, s.id, "diego.morales@aiep.cl", True, s.payload_hash[:8])
    executors.execute(con, s.id, "diego.morales@aiep.cl")
    t = json.loads(settings.tickets_outbox.read_text().splitlines()[0])
    assert t["datos"]["caso_id"] == r["caso_id"] and t["payload_hash"] == s.payload_hash
    evs = [e["evento"] for e in casos.obtener(con, r["caso_id"])["eventos"]]
    assert evs[-2:] == ["ticket_respaldo", "ejecutada"]


def test_ticket_sin_afectado_pide_aclaracion(con):  # noqa: F811
    cid = casos.crear(con, tipo="cuenta", titulo="Reset MFA", origen="manual")
    s = casos.ticket_respaldo(con, cid, "jean.soto@aiep.cl")
    assert s.estado == "needs_clarification" and s.propuesta.preguntas


def test_validaciones_y_asignacion_avisa(con):  # noqa: F811
    cid = casos.crear(con, tipo="prestamo", titulo="Notebook evento", origen="manual", avisar=False)
    with pytest.raises(casos.CasoError):
        casos.actualizar(con, cid, "x", estado="cerrado")
    casos.actualizar(con, cid, "diego.morales@aiep.cl", asignado_a="jean.soto@aiep.cl")
    assert [n["titulo"] for n in notify.pendientes(con, "jean.soto@aiep.cl", 0)] == ["Te asignaron un caso"]
    assert notify.pendientes(con, "diego.morales@aiep.cl", 0) == []
    casos.actualizar(con, cid, "jean.soto@aiep.cl", estado="hecho")
    assert casos.resumen(con)["hechos_hoy"] == 1 and casos.listar(con, "hoy")[0]["id"] == cid


def test_push_suscripcion_y_vapid(con):  # noqa: F811
    with pytest.raises(ValueError):
        notify.suscribir(con, "diego", {"endpoint": "http://evil", "keys": {"p256dh": "a", "auth": "b"}})
    notify.suscribir(con, "diego", {"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": "a", "auth": "b"}})
    pub, priv = notify.generar_vapid()
    assert len(pub) == 87 and len(priv) == 43


def test_push_sin_datos_personales(con, monkeypatch):  # noqa: F811
    enviados = []
    monkeypatch.setattr(notify, "push_enabled", lambda: True)
    monkeypatch.setattr(notify, "_send_push", lambda db, subs, data: enviados.append(data))
    monkeypatch.setattr(notify.threading, "Thread", lambda target, args, daemon: type(
        "T", (), {"start": lambda self: target(*args)})())
    notify.suscribir(con, "diego", {"endpoint": "https://fcm.googleapis.com/x", "keys": {"p256dh": "a", "auth": "b"}})
    casos.crear(con, tipo="cuenta", titulo="Desbloqueo Ana Rojas", origen="correo")
    assert enviados and "Ana" not in json.dumps(enviados) and enviados[0]["titulo"] == "Nuevo caso: Cuenta / acceso"


def test_chat_gestiona_casos(con):  # noqa: F811
    cid = casos.crear(con, tipo="cuenta", titulo="Desbloqueo", solicitante="ana.rojas@aiep.cl", origen="manual")
    fake = FakeOllama([_call("listar_casos"), _call("gestionar_caso", caso_id=cid, estado="hecho", nota="ok AD"),
                       _call("ticket_respaldo", caso_id=cid),
                       {"role": "assistant", "content": "Listo"}])
    out = assistant.chat(assistant.Ctx(con, "jean.soto@aiep.cl", frozenset(security.SCOPES), "windows"), "x", client=fake)
    r = [a["resultado"] for a in out["acciones"]]
    assert r[0]["total"] == 1 and r[1]["estado"] == "hecho" and r[2]["estado"] == "pending_approval"


def test_outlook_mail_to_dict():
    from tests.test_v05 import _load_outlook_agent
    ag = _load_outlook_agent()

    class PA:
        def GetProperty(self, _):
            return "<m1@aiep.cl>"

    class Item:
        Class, EntryID, Subject, Body, ConversationID, ReceivedTime = 43, "E1", "Desbloqueo", "x" * 9000, "C9", "hoy"
        SenderEmailType, SenderEmailAddress, PropertyAccessor = "SMTP", "ana@aiep.cl", PA()

    d = ag.mail_to_dict(Item())
    assert d["message_id"] == "<m1@aiep.cl>" and len(d["cuerpo"]) == 4000 and d["remitente"] == "ana@aiep.cl"
    Item.Class = 26                                        # invitación de reunión: se ignora
    assert ag.mail_to_dict(Item()) is None
