"""v0.22: /asignar de punta a punta; cada correo de respuesta avanza el caso (textos con la forma de los reales)."""
import json
import os

os.environ.setdefault("JARVIS_APPROVERS", "diego.morales@aiep.cl,jean.soto@aiep.cl")

from app import casos, comandos, drafts, flujos, security  # noqa: E402
from app.assistant import Ctx  # noqa: E402
from tests.test_core import con  # noqa: E402,F401

U = "diego.morales@aiep.cl"
ASUNTO = "Autorización entrega de equipo Raul Andres Lagos Guzman"
FORM_LLENO = """Nombre y Apellido
@Raul Andres Lagos Guzman
Rut
11.111.111-1
Cargo del Responsable
Asesor generalista
Jefatura Directa
Francisca Ramirez
Sede
CDN Ñuñoa
Correo Electrónico
raul.lagos@aiep.cl
Tipo de contrato
Indefinido
Dirección Particular del Responsable
Calle Falsa 123
Comuna
Ñuñoa
Ciudad
Santiago
Teléfono
+56 9 0000 0000
Centro de Costo (solo en caso de despacho)
Descripción del Activo
HP EliteBook 830 G6
Serie
5CG013FYFS"""


def _correo(con, asunto, remitente, cuerpo, mid):  # noqa: F811
    return casos.ingerir_correo(con, message_id=mid, asunto=asunto, remitente=remitente, cuerpo=cuerpo)


def _caso(con, cid):  # noqa: F811
    return casos.obtener(con, cid)


def test_asignacion_de_punta_a_punta(con):  # noqa: F811
    r = comandos.ejecutar(Ctx(con, U, frozenset(security.SCOPES), "windows"), "/asigna COM133582010003 a raul.lagos@aiep.cl")
    res = r["acciones"][0]["resultado"]
    cid = res["caso_id"]
    assert "1/4" in r["respuesta"] and _caso(con, cid)["paso"] == "autorizacion"
    assert drafts.decidir(con, U, res["borrador_id"], "outlook")
    b = drafts.pending_for(con, U)[0]
    assert b["plantilla"] == "autorizacion_entrega" and b["asunto"] == ASUNTO and b["para"] == ["Michael.Arce@aiep.cl"]
    assert "Asesor generalista" in b["cuerpo_html"] and "ServiciosTI@aiep.cl" in b["cc"]

    # respuestas automáticas y de otros no avanzan
    assert _correo(con, "Respuesta automática: " + ASUNTO, "michael.arce@aiep.cl", "Autorizado", "m0")["accion"] != "flujo"
    assert _correo(con, "RE: " + ASUNTO, "otro@aiep.cl", "Autorizado.", "m1")["accion"] != "flujo"
    assert _caso(con, cid)["paso"] == "autorizacion"

    # Michael autoriza → borrador en el hilo con el formulario de la GD
    out = _correo(con, "Re: " + ASUNTO, "Michael.Arce@aiep.cl", "Autorizado.\n\nSaludos.\nDe: Diego\nFavor su...", "m2")
    assert out == {"accion": "flujo", "caso_id": cid} and _caso(con, cid)["paso"] == "datos"
    gd = [d for d in drafts.pending_for(con, U) if d["plantilla"] == "datos_gd"][0]
    assert gd["responder_en_hilo"] and gd["hilo_asunto"] == "Re: " + ASUNTO and gd["para"] == ["raul.lagos@aiep.cl"]
    assert "5CG013FYFS" in gd["cuerpo_html"] and "COM133582010003" in gd["cuerpo_html"] and "Rut" in gd["cuerpo_html"]
    assert gd["enviar"] is True                                              # Diego 14/12: completo → se envía solo

    # respuesta sin datos (solo el formulario vacío citado) → no crea ticket
    _correo(con, "RE: " + ASUNTO, "raul.lagos@aiep.cl", "Gracias\nDe: Diego\nCargo del Responsable\nJefatura Directa\nSede\n", "m3")
    assert _caso(con, cid)["paso"] == "datos"

    # el colaborador completa el formulario (en la cita, como en los correos reales) → solicitud por aprobar
    _correo(con, "RE: " + ASUNTO, "raul.lagos@aiep.cl", "Adjunto datos\nDe: Diego\nEstimado/a, favor completar\n" + FORM_LLENO, "m4")
    c = _caso(con, cid)
    assert c["paso"] == "ticket" and c["solicitud_id"]
    sol = con.execute("SELECT payload_json FROM solicitudes WHERE id=?", (c["solicitud_id"],)).fetchone()[0]
    assert "11.111.111-1" not in sol and "11111111" not in sol                    # el RUT nunca se guarda
    p = json.loads(sol)["propuesta"]
    assert [o["tipo"] for o in p["operaciones"]] == ["excel_update", "ticket_handoff"]
    assert "Jefatura Directa: Francisca Ramirez" in p["operaciones"][1]["datos"]["descripcion"]
    assert "11.111" not in json.dumps(json.loads(c["flujo_datos"]))
    assert "/aprobar" in con.execute("SELECT cuerpo FROM notificaciones ORDER BY id DESC").fetchone()[0]

    # Aranda: requerimiento asignado con la serie → espera AF; «requerimiento atendido» → hecho
    _correo(con, "RE: Requerimiento N° 151084 asignado", "jose.adames@aiep.cl", "Serie: 5CG013FYFS", "m5")
    c = _caso(con, cid)
    assert c["ticket_ref"] == "151084" and c["paso"] == "af" and c["estado"] != "hecho"
    _correo(con, "RE: Requerimiento N° 151084 asignado", "jose.adames@aiep.cl",
            "Estimado requerimiento atendido\nDe: Aranda\nSerie: 5CG013FYFS", "m6")
    assert _caso(con, cid)["estado"] == "hecho"


def test_otro_requerimiento_no_toca_el_caso(con):  # noqa: F811
    res = comandos.ejecutar(Ctx(con, U, frozenset(security.SCOPES), "windows"),
                            "/asignar 5CG013FYFS a raul.lagos@aiep.cl")["acciones"][0]["resultado"]
    con.execute("UPDATE casos SET paso='ticket' WHERE id=?", (res["caso_id"],))
    _correo(con, "RE: Requerimiento N° 999999 asignado", "jose.adames@aiep.cl", "requerimiento atendido Serie: OTRA", "x1")
    assert _caso(con, res["caso_id"])["ticket_ref"] is None


def test_colaborador_fuera_de_la_base_y_faltantes(con):  # noqa: F811
    r = comandos.ejecutar(Ctx(con, U, frozenset(security.SCOPES), "windows"), "/asignar 5CG54219ZZ a nuevo.colab@aiep.cl")
    res = r["acciones"][0]["resultado"]
    assert res["colaborador"] == "Nuevo Colab" and "cargo" in res["faltan"] and "etiqueta AF" in res["faltan"]
    assert drafts.decidir(con, U, res["borrador_id"], "outlook")
    b = drafts.pending_for(con, U)[0]
    assert "[COMPLETAR CARGO]" in b["cuerpo_html"] and "REVISAR Y BORRAR" in b["cuerpo_html"]
    assert "correo institucional" in comandos.ejecutar(Ctx(con, U, frozenset(security.SCOPES), "windows"),
                                                       "/asignar 5CG54219ZZ a Fulano Desconocido")["respuesta"]


def test_leer_datos_gd_formato_dos_puntos():
    g = flujos.leer_datos_gd("Cargo del Responsable: Jefa\nJefatura Directa: Ana\nSede: TEMUCO\nRut: 1.111.111-1\nSedentario")
    assert g == {"Cargo del Responsable": "Jefa", "Jefatura Directa": "Ana", "Sede": "TEMUCO"}


def test_formulario_incompleto_queda_como_borrador(con):  # noqa: F811
    res = comandos.ejecutar(Ctx(con, U, frozenset(security.SCOPES), "windows"),
                            "/asignar 5CG54219ZZ a nuevo.colab@aiep.cl")["acciones"][0]["resultado"]
    _correo(con, "RE: Autorización entrega de equipo Nuevo Colab", "michael.arce@aiep.cl", "Autorizado.", "z1")
    gd = [d for d in drafts.pending_for(con, U) if d["plantilla"] == "datos_gd"][0]
    assert "enviar" not in gd and "[COMPLETAR ETIQUETA AF]" in gd["cuerpo_html"] and res["caso_id"]


def test_envio_fallido_vuelve_a_borrador(con):  # noqa: F811
    comandos.ejecutar(Ctx(con, U, frozenset(security.SCOPES), "windows"), "/asignar COM133582010003 a raul.lagos@aiep.cl")
    _correo(con, "RE: " + ASUNTO, "michael.arce@aiep.cl", "Autorizado.", "y1")
    gd = [d for d in drafts.pending_for(con, U) if d["plantilla"] == "datos_gd"][0]
    assert drafts.ack(con, U, gd["id"], False, "agente sin soporte")
    otra = [d for d in drafts.pending_for(con, U) if d["id"] == gd["id"]][0]
    assert "enviar" not in otra                                    # la próxima pasada del agente lo deja como borrador


def test_agente_envia_formulario_gd_solo_interno():
    from tests.test_v05 import FakeMail, FakeOutlook, _load_outlook_agent
    import pytest
    ag = _load_outlook_agent()
    enviados = []

    class Hilo(FakeMail):
        def ReplyAll(self):  # noqa: N802
            m = Hilo("RE: " + self.Subject, "Michael.Arce@aiep.cl", "SoporteNC@aiep.cl; ServiciosTI@aiep.cl")
            m.Send = lambda: enviados.append(m)
            return m

    ol = FakeOutlook([Hilo("RE: Devolución equipo X")])
    d = {"plantilla": "datos_gd", "enviar": True, "para": ["raul.lagos@aiep.cl"], "cc": ["SoporteNC@aiep.cl"],
         "hilo_asunto": "RE: Devolución equipo X", "cuerpo_html": "<p>favor completar</p>"}
    assert "enviado" in ag.procesar(ol, d)
    m = enviados[0]
    assert m.To == "raul.lagos@aiep.cl" and "Michael.Arce@aiep.cl" in m.CC and "favor completar" in m.HTMLBody
    for malo in ({"para": ["x@gmail.com"]}, {"cuerpo_html": "[COMPLETAR ETIQUETA AF]"}, {"hilo_asunto": ""},
                 {"para": ["a@aiep.cl", "b@aiep.cl"]}):
        with pytest.raises(ValueError):
            ag.procesar(ol, {**d, **malo})
    assert len(enviados) == 1
