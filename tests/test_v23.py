"""v0.23: tickets aprobados → agente Aranda del PC (portal de clientes, navegador en segundo plano)."""
import importlib.util
import json
import os
from pathlib import Path

os.environ.setdefault("JARVIS_APPROVERS", "diego.morales@aiep.cl,jean.soto@aiep.cl")

from app import aranda, approvals, comandos, executors, security  # noqa: E402
from app.assistant import Ctx  # noqa: E402
from tests.test_core import con  # noqa: E402,F401
from tests.test_v22 import ASUNTO, FORM_LLENO, U, _caso, _correo  # noqa: E402


CATALOGO = Path("deploy/aranda_categorias.ejemplo.json").read_text("utf-8")


def _caso_con_ticket_aprobado(con, catalogo=CATALOGO, sede="NIVEL CENTRAL"):  # noqa: F811
    from app.config import settings
    (settings.data_dir / "aranda_categorias.json").write_text(catalogo, "utf-8")
    r = comandos.ejecutar(Ctx(con, U, frozenset(security.SCOPES), "windows"), "/asigna COM133582010003 a raul.lagos@aiep.cl")
    cid = r["acciones"][0]["resultado"]["caso_id"]
    _correo(con, "Re: " + ASUNTO, "Michael.Arce@aiep.cl", "Autorizado.", "a1")
    _correo(con, "RE: " + ASUNTO, "raul.lagos@aiep.cl", "Datos\nDe: Diego\n" + FORM_LLENO.replace("CDN Ñuñoa", sede), "a2")
    sid = _caso(con, cid)["solicitud_id"]
    assert aranda.pendientes(con, U) == []                          # sin /aprobar no sale nada
    h = con.execute("SELECT payload_hash FROM solicitudes WHERE id=?", (sid,)).fetchone()[0]
    approvals.decide(con, sid, U, True, h[:8])
    executors.execute(con, sid, U)
    return cid, sid, h


def test_ticket_aprobado_llega_sin_rut_y_vuelve_con_numero(con):  # noqa: F811
    cid, sid, h = _caso_con_ticket_aprobado(con)
    assert aranda.pendientes(con, "jean.soto@aiep.cl") == []        # cada PC sube solo los suyos
    [t] = aranda.pendientes(con, U)
    assert t["aranda"]["formulario"] == "clientes" and t["aranda"]["ruta"][-1] == "Guias de despacho"
    assert t["datos"]["hilo_asunto"] == ASUNTO and t["datos"]["correo_colaborador"] == "raul.lagos@aiep.cl"
    assert t["datos"]["tipo"] == "requerimiento" and "Jefatura Directa: Francisca Ramirez" in t["datos"]["descripcion"]
    assert "rut" not in t["datos"]["descripcion"].lower()

    assert not aranda.registrar(con, U, sid, t["op_index"], "otrohash", True, "1")
    avisos = lambda: con.execute("SELECT count(*) FROM notificaciones WHERE titulo='Ticket pendiente en Aranda'").fetchone()[0]  # noqa: E731
    for _ in range(3):                                              # reintentos con la misma causa: un solo aviso
        assert aranda.registrar(con, U, sid, t["op_index"], h, False, detalle="Aranda pide iniciar sesión")
    assert avisos() == 1 and len(aranda.pendientes(con, U)) == 1 and _caso(con, cid)["paso"] == "ticket"

    aranda.registrar(con, U, sid, t["op_index"], h, True, "Caso RF-0001234-0-151084 creado")
    c = _caso(con, cid)
    assert c["ticket_ref"] == "RF-0001234-0-151084" and c["paso"] == "af" and aranda.pendientes(con, U) == []


def test_enviado_sin_numero_no_se_reintenta(con):  # noqa: F811
    _, sid, h = _caso_con_ticket_aprobado(con)
    [t] = aranda.pendientes(con, U)
    aranda.registrar(con, U, sid, t["op_index"], h, True, "")       # ok sin número no cuenta como subido
    assert len(aranda.pendientes(con, U)) == 1
    aranda.registrar(con, U, sid, t["op_index"], h, False, detalle="enviado sin número", reintentar=False)
    assert aranda.pendientes(con, U) == []


def test_sin_rut():
    assert aranda.sin_rut("Nombre: Ana\nRut: 11.111.111-1\nSede: NC") == "Nombre: Ana\nSede: NC"
    assert "15820480" not in aranda.sin_rut("dato 15820480-0 suelto")


def _agente():
    spec = importlib.util.spec_from_file_location("aranda_agent", Path("deploy/windows/aranda_agent.py"))
    ag = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ag)
    return ag


def test_agente_arma_la_gd_sin_rut_desde_la_config():
    ag = _agente()
    form = json.loads(Path("deploy/windows/aranda.ejemplo.json").read_text("utf-8"))["formularios"]["clientes"]
    gd = json.loads(CATALOGO)["categorias"]["Administración / Guía de despacho"]
    desc = ("Estimados\nNombre y Apellido: Raul Lagos\nCargo del Responsable: Asesor\nTipo de contrato: Indefinido\n"
            "Descripción del Activo: HP EliteBook\nSerie: 5CG0\nNúmero de Etiqueta AF: COM1\nAccesorios: Cargador")
    v = {k: x for k, (_, x) in ag.valores(form, {"tipo": "requerimiento", "descripcion": desc}, gd).items()}
    assert v["asunto"].endswith("Asignación HP EliteBook - Raul Lagos") and v["nombre_completo"] == "Raul Lagos"
    assert v["contrato"] == "Indefinido" and v["activo"] == "HP EliteBook - Serie 5CG0 - Cargador" and v["etiqueta_af"] == "COM1"
    assert "rut" not in v and v["sede"] == "27- NIVEL CENTRAL" and v["adjunto_excel"] == "sí"   # RUT va aparte


def test_agente_lee_rut_valido_del_correo():
    ag = _agente()
    assert ag.rut_en_texto("Gracias\nDe: Diego\nRut\n\nCargo") is None                 # formulario vacío citado
    assert ag.rut_en_texto("Rut: 12.345.678-0\nRut\n11.111.111-1") == "11.111.111-1"   # salta el dígito inválido
    assert ag.rut_valido("12.345.678-0") is False and ag.rut_valido("12.345.678-5") and ag.rut_valido("11111111-1")


def test_equipo_de_sercotec_queda_pendiente(con):  # noqa: F811
    _caso_con_ticket_aprobado(con, sede="CDN Ñuñoa")
    assert aranda.pendientes(con, U) == []
    assert "caso especial" in con.execute("SELECT detalle FROM ticket_envios").fetchone()[0]


def test_categoria_fuera_del_catalogo_queda_pendiente_y_pregunta(con):  # noqa: F811
    otro = json.dumps({"categorias": {"Cuentas y accesos / Desbloqueo o restablecimiento": {"ruta": ["Cuentas"]}}})
    cid, sid, h = _caso_con_ticket_aprobado(con, otro)
    assert aranda.pendientes(con, U) == [] and aranda.pendientes(con, U) == []
    avisos = con.execute("SELECT cuerpo FROM notificaciones WHERE titulo='Ticket pendiente en Aranda'").fetchall()
    assert len(avisos) == 1 and "no está en el catálogo" in avisos[0][0]
    falta = json.dumps({"categorias": {"Administración / Guía de despacho": {"ruta": ["A"], "obligatorios": ["afectado", "sede"]}}})
    (__import__("app.config").config.settings.data_dir / "aranda_categorias.json").write_text(falta, "utf-8")
    assert aranda.pendientes(con, U) == []
    assert "le falta sede" in con.execute("SELECT detalle FROM ticket_envios").fetchone()[0]
    assert "Guía de despacho → A" in comandos.ejecutar(Ctx(con, U, frozenset(security.SCOPES), "windows"),
                                                     "/ticket categorias")["respuesta"]


def test_respaldo_toma_nombre_y_af_del_colaborador(con):  # noqa: F811
    from app import casos
    from app.config import settings
    (settings.data_dir / "aranda_categorias.json").write_text(CATALOGO, "utf-8")
    cid = casos.crear(con, tipo="cuenta", titulo="Desbloqueo", solicitante="claudia.ortiz@aiep.cl", usuario=U)
    out = casos.ticket_respaldo(con, cid, U)
    approvals.decide(con, out.id, U, True, out.payload_hash[:8])
    executors.execute(con, out.id, U)
    [t] = aranda.pendientes(con, U)
    assert t["aranda"]["formulario"] == "especialista" and t["datos"]["af"] == "COM089181010074"
    assert t["datos"]["nombre"] == "Claudia Ortiz"
