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


# ---------- tono por usuario, charla, estado del servidor y actualizaciones ----------
def test_estilo_aprende_tono(con):  # noqa: F811
    from app import estilo
    u = "ana.perez@aiep.cl"
    assert "cercano" in estilo.instruccion(con, u)               # sin datos: tono por defecto
    for m in ["wena po jaja", "oye cachai si llegó el ticket xd", "jaja ya po, bacán", "dale al tiro"]:
        estilo.aprender(con, u, m)
    estilo.aprender(con, u, "/pendientes")                        # los comandos no cuentan
    p = estilo.perfil(con, u)
    assert p["muestras"] == 4 and p["informal"] > 0.45 and p["humor"] > 0.25
    t = estilo.instruccion(con, u)
    assert "relajado" in t and "broma" in t and "po" in t
    assert "wena po jaja" not in str(p)                           # no guarda el texto
    formal = "jefe.area@aiep.cl"
    for m in ["Estimado, ¿podrían revisar el equipo de la sala 204?", "Muchas gracias por su ayuda.", "Quedo atento."]:
        estilo.aprender(con, formal, m)
    assert "formal" in estilo.instruccion(con, formal)


def test_charla_sin_herramientas(con, monkeypatch):  # noqa: F811
    enviado = {}

    class R:
        def raise_for_status(self): pass
        def json(self): return {"message": {"content": "¡Wena! Aquí ando, listo para lo que necesites."}}

    class C:
        def post(self, url, json):
            enviado.update(json)
            return R()

    ctx = assistant.Ctx(con, "ana.perez@aiep.cl", frozenset({"chat"}), "windows")
    r = assistant.chat(ctx, "wena ivo como estai", [], client=C())
    assert r["respuesta"].startswith("¡Wena") and r.get("charla") and "tools" not in enviado
    assert "amigo" in enviado["messages"][0]["content"]
    assert not assistant.es_charla("hola, busca el COM133582010003")


def test_estado_servidor_recomienda(monkeypatch):
    from app import sistema
    monkeypatch.setattr(sistema, "_ollama", lambda: {"modelo": "qwen3.5:4b", "contexto": 4096, "cargado": True})
    monkeypatch.setattr(sistema, "_cpu_pct", lambda intervalo=0.4: 12.0)
    e = sistema.estado()
    assert {"ram", "cpu", "disco", "modelo", "recomendaciones", "salud"} <= set(e)
    base = {"ram": {"total_gb": 6, "usada_gb": 5.7, "pct": 95, "swap_gb": 1.2}, "cpu": {"pct": 99, "nucleos": 6, "carga_1m": 7, "carga_15m": 6.5},
            "disco": {"total_gb": 60, "usado_gb": 56, "pct": 93, "respaldos": 40, "respaldos_gb": 3.1},
            "modelo": {"modelo": "qwen3.5:4b", "cargado": True}, "respuesta": {"mediana_s": 41, "muestras": 9}}
    titulos = {r["titulo"] for r in sistema.recomendar(base)}
    assert {"Falta memoria", "CPU saturada", "Disco casi lleno", "Respuestas lentas"} <= titulos


def test_instaladores_windows(tmp_path, monkeypatch):
    from app import main
    import dataclasses
    monkeypatch.setattr(main, "settings", dataclasses.replace(main.settings, data_dir=tmp_path))
    d = tmp_path / "actualizaciones"
    d.mkdir()
    for v in ("0.9.0", "0.12.0", "0.11.1"):
        (d / f"IVO_{v}_x64-setup.exe").write_bytes(v.encode())
    (d / "otro.exe").write_bytes(b"x")
    assert main._instaladores()[-1][1].name == "IVO_0.12.0_x64-setup.exe"
    import hashlib
    assert main._sha256(d / "IVO_0.12.0_x64-setup.exe") == hashlib.sha256(b"0.12.0").hexdigest()
    with pytest.raises(main.HTTPException):
        main.descarga("../jarvis.db")
    assert str(main.descarga("IVO_0.12.0_x64-setup.exe").path).endswith("IVO_0.12.0_x64-setup.exe")
