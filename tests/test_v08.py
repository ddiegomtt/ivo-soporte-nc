"""v0.8: fechas en español, comandos rápidos, agenda/recordatorios y pendientes olvidados."""
import os
from datetime import date, datetime, time, timedelta

import pytest

os.environ.setdefault("JARVIS_APPROVERS", "diego.morales@aiep.cl,jean.soto@aiep.cl")
os.environ["RECORDATORIOS"] = "0"

from app import casos, comandos, notify, prefs, recordatorios as rec, security  # noqa: E402
from app.assistant import Ctx  # noqa: E402
from app.fechas import TZ, interpretar  # noqa: E402
from tests.test_core import con  # noqa: E402,F401

BASE = datetime(2026, 12, 11, 10, 0, tzinfo=TZ)          # viernes 10:00
U = "diego.morales@aiep.cl"


@pytest.mark.parametrize("txt,fecha,hora,resto", [
    ("mañana 9:00 revisar notebook", date(2026, 12, 12), time(9), "revisar notebook"),
    ("pasado mañana entrega", date(2026, 12, 13), None, "entrega"),
    ("mañana en la tarde llamar", date(2026, 12, 12), time(15, 30), "llamar"),
    ("el lunes en la mañana cambio COM1", date(2026, 12, 14), time(9), "cambio COM1"),
    ("15/12 10:00 cambio sala 204", date(2026, 12, 15), time(10), "cambio sala 204"),
    ("10/1 algo", date(2027, 1, 10), None, "algo"),
    ("20 de diciembre revisar", date(2026, 12, 20), None, "revisar"),
    ("en 2 horas subir ticket", date(2026, 12, 11), time(12), "subir ticket"),
    ("a las 9 llamar a Jean", date(2026, 12, 12), time(9), "llamar a Jean"),
    ("cerrar ticket 458812", None, None, "cerrar ticket 458812"),
])
def test_fechas(txt, fecha, hora, resto):
    assert interpretar(txt, BASE) == (fecha, hora, resto)


def _ctx(c, user=U, scopes=None, imagen=None):
    return Ctx(c, user, frozenset(scopes or security.SCOPES), "windows", imagen=imagen)


def test_ayuda_y_desconocido(con):  # noqa: F811
    r = comandos.ejecutar(_ctx(con), "/ayuda")
    assert "/asignar" in r["respuesta"] and "/agendar" in r["respuesta"]
    assert "No conozco /xyz" in comandos.ejecutar(_ctx(con), "/xyz")["respuesta"]
    assert {c["cmd"] for c in comandos.catalogo()} >= {"asignar", "devolucion", "recordar", "agendar", "ticket"}


def test_cambio_crea_pendiente_y_aprobar_con_hash(con):  # noqa: F811
    r = comandos.ejecutar(_ctx(con), "/cambio COM133582010003 a raul.lagos@aiep.cl")
    res = r["acciones"][0]["resultado"]
    assert res["estado"] == "pending_approval" and "/aprobar" in r["respuesta"]
    malo = comandos.ejecutar(_ctx(con), f"/aprobar {res['id'][:8]} 00000000")
    assert "No se aprobó" in malo["respuesta"]
    ok = comandos.ejecutar(_ctx(con), f"/aprobar {res['id'][:8]} {res['hash8']}")
    assert "aprobada" in ok["respuesta"]
    sin = comandos.ejecutar(_ctx(con, scopes={"chat", "crear"}), f"/aprobar {res['id'][:8]} {res['hash8']}")
    assert "permiso" in sin["respuesta"]


def test_asignar_sin_destino_y_devolucion(con):  # noqa: F811
    assert "Uso: /asignar" in comandos.ejecutar(_ctx(con), "/asignar COM133582010003")["respuesta"]
    assert "Falta el destino" in comandos.ejecutar(_ctx(con), "/cambio COM133582010003")["respuesta"]
    r = comandos.ejecutar(_ctx(con), "/devolución COM089181010074")
    assert r["comando"] == "devolucion" and r["acciones"][0]["resultado"]["estado"] in (
        "pending_approval", "needs_clarification")


def test_buscar(con):  # noqa: F811
    r = comandos.ejecutar(_ctx(con), "/buscar PF2ASV4M")
    assert "COM089181010074" in r["respuesta"]


def test_cerrar_y_ticket_con_id_corto(con):  # noqa: F811
    cid = casos.crear(con, tipo="cuenta", titulo="Desbloqueo cuenta", solicitante="raul.lagos@aiep.cl", origen="correo")
    r = comandos.ejecutar(_ctx(con), f"/cerrar {cid[:6]} listo")
    assert "cerrado" in r["respuesta"] and f"/ticket {cid[:6]}" in r["respuesta"]
    assert casos.obtener(con, cid)["estado"] == "hecho"
    t = comandos.ejecutar(_ctx(con), f"/ticket {cid[:6]} desbloqueo hecho")
    assert "pendiente de aprobación" in t["respuesta"]
    assert "no existe" in comandos.ejecutar(_ctx(con), "/cerrar ffffff")["respuesta"]


def test_recordar_y_cancelar(con):  # noqa: F811
    r = comandos.ejecutar(_ctx(con), "/recordar en 2 horas subir ticket 458812")
    assert r["respuesta"].startswith("Listo, te aviso")
    prox = rec.proximos(con, U)
    assert len(prox) == 1 and prox[0]["texto"] == "subir ticket 458812"
    assert "Dime cuándo" in comandos.ejecutar(_ctx(con), "/recordar llamar a Jean")["respuesta"]
    assert "Cancelado" in comandos.ejecutar(_ctx(con), f"/cancelar {prox[0]['id'][:6]}")["respuesta"]
    assert rec.proximos(con, U) == []


def test_agendar_dia_anterior_manana_y_tarde(con):  # noqa: F811
    ev = rec.agendar(con, U, date(2026, 12, 15), "Cambio de equipo sala 204", time(10, 0), base=BASE)
    rows = con.execute("SELECT texto, cuando FROM recordatorios WHERE evento_id=? ORDER BY cuando", (ev["id"],)).fetchall()
    locales = [rec._local(r["cuando"]).strftime("%d %H:%M") for r in rows]
    assert locales == ["14 09:00", "14 15:30", "15 09:00"]
    assert rows[0]["texto"] == "Cambio de equipo sala 204 · 15/12 10:00"
    assert rec.tick(con, datetime(2026, 12, 14, 9, 1, tzinfo=TZ)) >= 1
    n = [x for x in notify.pendientes(con, U, 0) if x["tipo"] == "recordatorio"]
    assert n[-1]["titulo"] == "Mañana a las 10:00" and n[-1]["cuerpo"].startswith("Cambio de equipo")
    # Preferencias: otra hora de la tarde y sin aviso el mismo día
    prefs.guardar(con, U, {"rec_tarde": "16:45", "rec_mismo_dia": False})
    ev2 = rec.agendar(con, U, date(2026, 12, 16), "Entrega", None, base=BASE)
    assert len(ev2["recordatorios"]) == 2
    with pytest.raises(ValueError):
        prefs.guardar(con, U, {"rec_manana": "25:00"})
    with pytest.raises(rec.RecError):
        rec.agendar(con, U, date(2026, 12, 1), "pasado", base=BASE)
    # Cancelar el evento cancela todos sus avisos
    rec.cancelar(con, U, ev["id"])
    assert rec.tick(con, datetime(2026, 12, 15, 9, 1, tzinfo=TZ)) >= 0
    assert not [p for p in rec.proximos(con, U) if p["evento_id"] == ev["id"]]


def test_agendar_manana_omite_horas_pasadas(con):  # noqa: F811
    tarde = datetime(2026, 12, 11, 12, 0, tzinfo=TZ)
    ev = rec.agendar(con, U, date(2026, 12, 12), "Cambio", time(11, 0), base=tarde)
    assert len(ev["recordatorios"]) == 2          # hoy 15:30 y mañana 09:00 (hoy 09:00 ya pasó)


def test_tick_envia_una_vez_al_usuario(con):  # noqa: F811
    rec.recordar(con, U, BASE + timedelta(minutes=30), "llamar a Jean", base=BASE)
    assert rec.tick(con, BASE + timedelta(minutes=10)) == 0
    assert rec.tick(con, BASE + timedelta(minutes=31)) >= 1
    assert rec.tick(con, BASE + timedelta(minutes=32)) == 0
    n = [x for x in notify.pendientes(con, U, 0) if x["tipo"] == "recordatorio"]
    assert len(n) == 1 and n[0]["cuerpo"] == "llamar a Jean"
    assert not [x for x in notify.pendientes(con, "jean.soto@aiep.cl", 0) if x["tipo"] == "recordatorio"]


def test_olvidos_una_vez_por_dia_y_horario(con):  # noqa: F811
    cid = casos.crear(con, tipo="ticket", titulo="Impresora sala 3", origen="correo", avisar=False)
    casos.actualizar(con, cid, U, asignado_a=U)
    con.execute("UPDATE casos SET actualizado_en=datetime('now','-50 hours') WHERE id=?", (cid,))
    noche = datetime(2026, 12, 11, 22, 0, tzinfo=TZ)
    assert rec._olvidos(con, noche) == 0                       # fuera de horario
    assert rec._olvidos(con, BASE) == 1
    assert rec._olvidos(con, BASE + timedelta(hours=2)) == 0   # ya avisado hoy
    n = [x for x in notify.pendientes(con, U, 0) if x["tipo"] == "olvido"]
    assert n and n[0]["titulo"].startswith("Sin movimiento hace 2 días")
    prefs.guardar(con, U, {"olvido_horas": 0})
    assert rec._olvidos(con, BASE + timedelta(days=3)) == 0    # lunes, pero desactivado


def test_pendientes_resume(con):  # noqa: F811
    cid = casos.crear(con, tipo="cambio", titulo="Cambio notebook Ana", origen="correo", avisar=False)
    casos.actualizar(con, cid, U, asignado_a=U)
    rec.recordar(con, U, datetime.now(TZ) + timedelta(hours=1), "revisar cambio")
    r = comandos.ejecutar(_ctx(con), "/pendientes")["respuesta"]
    assert "Tus casos abiertos: 1" in r and "revisar cambio" in r


def test_herramientas_del_modelo(con):  # noqa: F811
    from app import assistant
    ctx = _ctx(con)
    r = assistant.run_tool(ctx, "agendar", {"cuando": "31/12 10:00", "titulo": "Cambio de equipo"})
    assert r["fecha"].endswith("-12-31") and r["recordatorios"]
    assert "error" in assistant.run_tool(ctx, "recordar", {"cuando": "algún día", "texto": "x"})
    assert {t["function"]["name"] for t in assistant.TOOLS} >= {"recordar", "agendar"}
