"""v0.13: resumen del Panel de Windows."""
from datetime import date

from app import casos, panel, recordatorios as rec
from tests.test_core import con  # noqa: F401


def test_panel_reune_todo(con):  # noqa: F811
    yo = "diego.morales@aiep.cl"
    a = casos.crear(con, tipo="asignacion", titulo="Notebook para Ana", origen="chat", prioridad="alta")
    casos.crear(con, tipo="ticket", titulo="Impresora sala 3", origen="chat")
    con.execute("UPDATE casos SET creado_en=datetime('now','-3 day') WHERE id=?", (a,))
    con.execute("INSERT INTO equipos(af,serie,marca,modelo,estado,fuente) VALUES ('COM1','S1','Dell','5440','DISPONIBLE','t')")
    con.execute("INSERT INTO equipos(af,serie,marca,modelo,estado,fuente) VALUES ('COM2','S2','HP','830','EN USO','t')")
    rec.agendar(con, yo, date.today(), "Entrega notebook")
    r = panel.resumen(con, yo)
    t = r["tiempos"]
    assert t["abiertos"] == 2 and t["urgentes"] == 1 and t["mas_48h"] == 1 and t["sin_asignar"] == 2
    assert [c["titulo"] for c in r["por_asignar"]["casos"]] == ["Notebook para Ana"]
    assert "COM1" in [e["af"] for e in r["por_asignar"]["equipos"]] and "COM2" not in [e["af"] for e in r["por_asignar"]["equipos"]]
    assert r["agenda"]["eventos"][0]["titulo"] == "Entrega notebook"
    assert r["pendientes"][0]["horas"] >= 71
