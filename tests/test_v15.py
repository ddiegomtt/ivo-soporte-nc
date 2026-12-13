"""v0.15: búsqueda en Outlook a pedido del chat, apps de Microsoft 365 del PC, teléfono y canal del enlace."""
import threading
from datetime import date

from app import assistant, buzon
from tests.test_core import con  # noqa: F401

YO = "diego.morales@aiep.cl"


def test_rango_y_terminos():
    hoy = date(2026, 12, 12)   # sábado
    assert buzon.rango("los correos de ayer", hoy) == (date(2026, 12, 11),) * 2
    assert buzon.rango("del lunes", hoy) == (date(2026, 12, 7),) * 2
    assert buzon.rango("la semana pasada", hoy) == (date(2026, 11, 30), date(2026, 12, 6))
    assert buzon.rango("últimos 5 días", hoy) == (date(2026, 12, 7), hoy)
    assert buzon.rango("el 20/12", hoy) == (date(2025, 12, 20),) * 2
    assert buzon.rango("sin fecha", hoy) == (None, None)
    assert buzon.terminos("revísame los correos de ayer sobre la asignación de la COM 1234") == "asignación COM 1234"


def _agente(con, resultados, error=""):  # noqa: F811
    """Simula el agente Outlook del PC: toma la búsqueda y responde."""
    def correr():
        for _ in range(100):
            pend = buzon.pendientes(con, YO)
            if pend:
                buzon.responder(con, YO, pend[0]["id"], resultados, error)
                return
            threading.Event().wait(.02)
    t = threading.Thread(target=correr)
    t.start()
    return t


def test_busqueda_va_y_vuelve_sin_guardar_correo(con):  # noqa: F811
    t = _agente(con, [{"fecha": "2026-12-11 09:10", "carpeta": "Bandeja de entrada", "de": "Ana <ana@aiep.cl>",
                       "asunto": "Devolución COM 1234", "extracto": "Adjunto acta. Contraseña: hola123 RUT 12.345.678-9"}])
    r = buzon.buscar(con, YO, "COM 1234", "ayer", espera=3)
    t.join()
    assert r["total"] == 1 and r["correos"][0]["asunto"] == "Devolución COM 1234"
    ext = r["correos"][0]["extracto"]
    assert "hola123" not in ext and "12.345.678-9" not in ext
    assert con.execute("SELECT count(*) FROM busquedas_correo").fetchone()[0] == 0


def test_busqueda_sin_agente_explica(con):  # noqa: F811
    r = buzon.buscar(con, YO, "x", "", espera=.3)
    assert "agente de Outlook" in r["error"]


def test_otro_usuario_no_responde_mi_busqueda(con):  # noqa: F811
    bid = buzon.encolar(con, YO, "x")
    assert buzon.pendientes(con, "otro@aiep.cl") == []
    assert not buzon.responder(con, "otro@aiep.cl", bid, [])


def test_chat_revisa_correos_aunque_el_modelo_no_llame(con, monkeypatch):  # noqa: F811
    visto = {}
    monkeypatch.setattr(buzon, "buscar", lambda con, user, texto="", cuando="", carpeta="todos", espera=0, maximo=15, clasificar=False:
                        visto.update(texto=texto, cuando=cuando, carpeta=carpeta, maximo=maximo) or {
                            "total": 2, "periodo": "11/12", "busqueda": "(todo)", "correos": [
                                {"fecha": "2026-12-11 09:10", "de": "Ana <ana@aiep.cl>", "asunto": "Devolución COM 1", "extracto": "x" * 900},
                                {"fecha": "2026-12-11 10:00", "de": "Luis <l@aiep.cl>", "asunto": "Préstamo", "extracto": "y"}]})

    class R:
        def raise_for_status(self): pass
        def json(self): return {"message": {"content": "Ayer te llegaron 2 correos."}}

    class C:
        def post(self, url, json):
            visto["prompt"] = json["messages"][-1]["content"]
            return R()

    ctx = assistant.Ctx(con, YO, frozenset({"chat"}), "windows")
    r = assistant.chat(ctx, "revisa los correos de outlook de ayer", [], client=C())
    a = r["acciones"][0]
    assert a["herramienta"] == "resumen_correos" and visto["cuando"] and visto["texto"] == "" and visto["maximo"] == 500
    assert [g["tipo"] for g in a["resultado"]["grupos"]] == ["devolucion", "prestamo"] and "_completo" not in a
    assert "Devoluciones: 1" in visto["prompt"] and "Devolución COM 1" in visto["prompt"] and "x" * 200 not in visto["prompt"]

    class Caido:
        def post(self, url, json):
            raise __import__("httpx").ReadTimeout("lento")

    r = assistant.chat(ctx, "revisa los correos de ayer", [], client=Caido())
    assert "Devolución COM 1" in r["respuesta"] and "Préstamo" in r["respuesta"]


def test_apps_m365(con):  # noqa: F811
    assert "error" in buzon.apps_equipo(con, YO)
    buzon.guardar_equipo(con, YO, "NC-SOP-01", {"office": {"version": "16.0.18324.20194", "canal": "Actual"},
                                               "apps": [{"nombre": "Microsoft Teams", "version": "25.1"}]})
    r = buzon.apps_equipo(con, YO)
    assert r["equipos"][0]["equipo"] == "NC-SOP-01" and r["equipos"][0]["office"]["canal"] == "Actual"


def test_actualizador_trae_instalador_de_github(tmp_path, monkeypatch):
    import io
    import zipfile

    import httpx

    from app import actualizador
    from app.config import settings
    monkeypatch.setenv("GITHUB_TOKEN", "t"); monkeypatch.setenv("GITHUB_REPO", "o/r")
    monkeypatch.setattr(type(settings), "data_dir", property(lambda s: tmp_path), raising=False)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("IVO_0.15.0_x64-setup.exe", b"MZ-instalador")
    zip_bytes = buf.getvalue()

    def h(req: httpx.Request):
        assert req.headers["Authorization"] == "Bearer t"
        if req.url.path.endswith("/releases/latest"):
            return httpx.Response(404)          # repo sin Releases: usa el artefacto de Actions
        if req.url.path.endswith("/runs"):
            return httpx.Response(200, json={"workflow_runs": [{"id": 9, "head_sha": "abcdef123", "head_branch": "main"}]})
        if req.url.path.endswith("/artifacts"):
            return httpx.Response(200, json={"artifacts": [{"name": "IVO-Windows", "archive_download_url": "https://api.github.com/zip", "size_in_bytes": 10}]})
        return httpx.Response(200, content=zip_bytes)

    c = httpx.Client(transport=httpx.MockTransport(h))
    r = actualizador.traer(c)
    assert r == {"version": "0.15.0", "nueva": True, "commit": "abcdef1"}
    assert (tmp_path / "actualizaciones" / "IVO_0.15.0_x64-setup.exe").read_bytes() == b"MZ-instalador"
    assert actualizador.traer(c)["nueva"] is False


def test_actualizador_acepta_tags_y_salta_artefactos_vencidos(tmp_path, monkeypatch):
    import io
    import zipfile

    import httpx

    from app import actualizador
    from app.config import settings
    monkeypatch.setenv("GITHUB_TOKEN", "t"); monkeypatch.setenv("GITHUB_REPO", "o/r")
    monkeypatch.setattr(type(settings), "data_dir", property(lambda s: tmp_path), raising=False)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("IVO_0.17.0_x64-setup.exe", b"MZ")
    runs = [{"id": 1, "head_sha": "rama0000", "head_branch": "claude/x"},   # rama de trabajo: no se publica
            {"id": 2, "head_sha": "tag00000", "head_branch": "v0.17.0"},    # lanzada por tag: antes quedaba fuera
            {"id": 3, "head_sha": "main0000", "head_branch": "main"}]
    vistos = []

    def h(req: httpx.Request):
        if req.url.path.endswith("/releases/latest"):
            return httpx.Response(403)          # token solo con Actions: Read
        if req.url.path.endswith("/runs"):
            assert "branch" not in req.url.params
            return httpx.Response(200, json={"workflow_runs": runs})
        if req.url.path.endswith("/artifacts"):
            rid = int(req.url.path.split("/")[-2]); vistos.append(rid)
            return httpx.Response(200, json={"artifacts": [{"name": "IVO-Windows", "expired": rid == 2,
                                                            "archive_download_url": "https://api.github.com/zip", "size_in_bytes": 10}]})
        return httpx.Response(200, content=buf.getvalue())

    r = actualizador.traer(httpx.Client(transport=httpx.MockTransport(h)))
    assert vistos == [2, 3] and r == {"version": "0.17.0", "nueva": True, "commit": "main000"}


def test_enlace_por_sms_y_whatsapp(con, monkeypatch):  # noqa: F811
    import httpx
    import pytest

    from app import mensajes
    assert mensajes.normalizar("+56 9 1234 5678") == mensajes.normalizar("912345678") == "56912345678"
    with pytest.raises(mensajes.MensajeError):
        mensajes.normalizar("1234")
    monkeypatch.setattr(mensajes, "_clave", lambda con, f: "xkeysib-x")
    enviados = []

    def h(req: httpx.Request):
        enviados.append((req.url.path, req.headers["api-key"], __import__("json").loads(req.content)))
        return httpx.Response(201, json={"messageId": 1})

    c = httpx.Client(transport=httpx.MockTransport(h))
    url = "https://ivo.lan/?invitacion=abc"
    r = mensajes.enviar(con, None, "sms", "+56 9 1234 5678", url, "invitacion", c)
    assert r["via"] == "sms" and enviados[0][0] == "/v3/transactionalSMS/send"
    cuerpo = enviados[0][2]
    assert cuerpo["recipient"] == "56912345678" and url in cuerpo["content"] and len(cuerpo["sender"]) <= 11
    # WhatsApp sin cuenta de Brevo: enlace wa.me con el mensaje listo
    r = mensajes.enviar(con, None, "whatsapp", "912345678", url, "restablecer", c)
    assert r["via"] == "whatsapp_web" and r["whatsapp_url"].startswith("https://wa.me/56912345678?text=")
    mensajes.guardar_canales(con, YO, "IVOSoporte", "+56 9 8765 4321", 7)
    r = mensajes.enviar(con, None, "whatsapp", "912345678", url, "invitacion", c)
    assert r["via"] == "whatsapp" and enviados[-1][2]["templateId"] == 7 and enviados[-1][2]["params"]["ENLACE"] == url
