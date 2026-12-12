"""v0.12: actualizar la base de equipos desde un Excel enviado por el chat (con aprobación)."""
import io

import pytest
from openpyxl import Workbook

from app import assistant, comandos, files, inventario
from tests.test_core import con  # noqa: F401


def _excel() -> str:
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen"
    ws.append(["Informe de inventario"])
    ws2 = wb.create_sheet("NOTEBOOK NC")
    ws2.append(["Inventario Soporte NC 2026"])           # fila de título antes de los encabezados
    ws2.append([])
    ws2.append(["COM", "N° SERIE", "MARCA", "MODELO", "ESTADO", "COLABORADOR", "CORREO", "SEDE"])
    ws2.append(["COM133582010003", "5CG013FYFS", "HP", "EliteBook 830 G6", "EN USO", "Ana Pérez", "Ana.Perez@aiep.cl", "NC"])
    ws2.append(["COM089181010074", "PF2ASV4M", "Lenovo", "T14s", "EN USO", "CLAUDIA ORTIZ", "claudia.ortiz@aiep.cl", None])
    ws2.append(["COM999", "ZZ1", "Dell", "Latitude 5440", "DISPONIBLE", None, None, "NC"])
    ws2.append([None, None, "fila vacía"])
    b = io.BytesIO()
    wb.save(b)
    return files.save("inventario nuevo.xlsx", b.getvalue())


def _ctx(con, scopes=("chat", "crear", "aprobar")):  # noqa: F811
    c = assistant.Ctx(con, "diego.morales@aiep.cl", frozenset(scopes), "windows", archivo_id=_excel())
    c.archivo_nombre, c.clave, c.otp = "inventario nuevo.xlsx", "", ""
    return c


def test_previsualizar_y_aplicar(con):  # noqa: F811
    ctx = _ctx(con)
    r = assistant.run_tool(ctx, "importar_inventario", {})
    assert r["hoja"] == "NOTEBOOK NC" and r["filas"] == 3
    assert (r["nuevos"], r["cambios"], r["sin_cambios"]) == (1, 1, 1) and r["estado"] == "pending_approval"
    assert "Ana Pérez" in str(r["ejemplos"]) or "colaborador" in str(r["ejemplos"])
    # nada se escribió aún
    assert con.execute("SELECT count(*) FROM equipos").fetchone()[0] == 2
    # hash incorrecto -> no aplica
    out = comandos.ejecutar(ctx, f"/aprobar {r['id']} 00000000")
    assert "no coincide" in out["respuesta"]
    out = comandos.ejecutar(ctx, f"/aprobar {r['id']} {r['hash8']}")
    assert "1 nuevos y 1 actualizados" in out["respuesta"]
    e = con.execute("SELECT colaborador, correo, estado FROM equipos WHERE af='COM133582010003'").fetchone()
    assert tuple(e) == ("Ana Pérez", "ana.perez@aiep.cl", "EN USO")
    assert con.execute("SELECT count(*) FROM equipos").fetchone()[0] == 3
    # FTS se mantiene al día con los UPDATE
    assert assistant.run_tool(ctx, "buscar_equipo", {"q": "Ana"})["total"] == 1
    assert assistant.run_tool(ctx, "buscar_equipo", {"q": "Latitude"})["total"] == 1
    with pytest.raises(inventario.InventarioError):
        inventario.aplicar(con, r["id"], "otro")                     # ya aplicada


def test_chat_entiende_actualizar_base_sin_modelo(con):  # noqa: F811
    ctx = _ctx(con)
    out = assistant.chat(ctx, "actualiza tu base de datos con este excel", client=object())   # no llama al modelo
    assert "1 nuevos, 1 con cambios" in out["respuesta"] and "/aprobar imp" in out["respuesta"]
    assert out["acciones"][0]["herramienta"] == "importar_inventario"


def test_importar_requiere_permiso_y_archivo(con):  # noqa: F811
    ctx = _ctx(con, scopes=("chat",))
    assert "permiso" in assistant.run_tool(ctx, "importar_inventario", {})["error"]
    ctx = assistant.Ctx(con, "x", frozenset({"chat", "crear"}), "windows")
    assert "Adjunta" in assistant.run_tool(ctx, "importar_inventario", {})["error"]
    sin_cols = files.save("x.csv", "nombre;cargo\nAna;Jefa\n".encode())
    ctx.archivo_id = sin_cols
    assert "COM/AF" in assistant.run_tool(ctx, "importar_inventario", {})["error"]


def test_inventario_y_rechazo(con):  # noqa: F811
    ctx = _ctx(con)
    out = comandos.ejecutar(ctx, "/inventario")
    assert "2 equipos" in out["respuesta"]
    r = assistant.run_tool(ctx, "importar_inventario", {"hoja": "NOTEBOOK NC"})
    assert inventario.rechazar(con, r["id"], "diego")["estado"] == "rechazada"
    with pytest.raises(inventario.InventarioError):
        inventario.aplicar(con, r["id"], "diego")


def test_brevo_api_https(con, monkeypatch):  # noqa: F811
    from app import correo_smtp, dosfa
    f = dosfa.fernet(b"x" * 32)
    with pytest.raises(correo_smtp.SmtpError, match="xkeysib"):
        correo_smtp.guardar(con, f, "d", "", 0, "", "xsmtpsib-123", "ivo.nc@gmail.com", tipo="brevo_api")
    pub = correo_smtp.guardar(con, f, "d", "", 0, "", "xkeysib-abc", "ivo.nc@gmail.com", tipo="brevo_api")
    assert pub["tipo"] == "brevo_api" and pub["host"] == "api.brevo.com"
    llamadas = []

    class R:
        status_code = 201

    def post(url, **kw):
        llamadas.append((url, kw))
        return R()
    import httpx
    monkeypatch.setattr(httpx, "post", post)
    correo_smtp.enviar(correo_smtp.leer(con, f), "jean@aiep.cl", "Acceso", "<p>Hola <a href='x'>enlace</a></p>")
    url, kw = llamadas[0]
    assert url == "https://api.brevo.com/v3/smtp/email" and kw["headers"]["api-key"] == "xkeysib-abc"
    assert kw["json"]["to"] == [{"email": "jean@aiep.cl"}] and kw["json"]["sender"]["email"] == "ivo.nc@gmail.com"
    R.status_code = 401
    with pytest.raises(correo_smtp.SmtpError, match="rechazó"):
        correo_smtp.enviar(correo_smtp.leer(con, f), "jean@aiep.cl", "x", "<p>x</p>")
