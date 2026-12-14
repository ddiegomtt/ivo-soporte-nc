"""v0.20: IA externa complementaria (ChatGPT / Gemini / compatible), opt-in del admin y anonimizada."""
import json

import httpx
import pytest

from app import assistant, comandos, dosfa, ia_externa
from tests.test_core import con  # noqa: F401

YO = "diego.morales@aiep.cl"
F = dosfa.fernet(b"p" * 32)


def _ctx(con, **kw):  # noqa: F811
    c = assistant.Ctx(con, YO, frozenset({"chat", "crear"}), "windows", **kw)
    c.fernet = F
    return c


def _activar(con, modo="manual", anon=True):  # noqa: F811
    return ia_externa.guardar(con, F, YO, "gemini", modo, "AIzaPRUEBA", anonimizar=anon)


def test_apagada_por_defecto_y_validaciones(con):  # noqa: F811
    c = ia_externa.publica(con)
    assert c["modo"] == "apagado" and not c["activa"] and not c["con_clave"]
    assert not ia_externa.debe_usar(con, "manual")
    with pytest.raises(ia_externa.IaError, match="Falta la clave"):
        ia_externa.guardar(con, F, YO, "openai", "manual")
    # sin validar prefijos: las claves válidas de Gemini no siempre empiezan igual
    assert ia_externa.guardar(con, F, YO, "gemini", "apagado", "clave-sin-prefijo")["con_clave"]
    with pytest.raises(ia_externa.IaError, match="https"):
        ia_externa.guardar(con, F, YO, "compatible", "manual", "k", modelo="m", base_url="http://x")
    p = _activar(con)
    assert p["activa"] and p["con_clave"] and p["modelo"] == "gemini-flash-latest"
    # la clave nunca vuelve en claro y queda cifrada
    fila = con.execute("SELECT valor FROM ajustes WHERE clave='ia_externa'").fetchone()["valor"]
    assert "AIzaPRUEBA" not in fila and "AIzaPRUEBA" not in json.dumps(p)
    # vacío = conservar la clave
    assert ia_externa.guardar(con, F, YO, "gemini", "respaldo")["con_clave"]
    assert ia_externa.debe_usar(con, "respaldo") and not ia_externa.debe_usar(con, "siempre")


def test_mascara_ida_y_vuelta():
    m = ia_externa.Mascara()
    t = m.ocultar("Asignar a ana.perez@aiep.cl, RUT 12.345.678-9, fono +56 9 1234 5678; copia ana.perez@aiep.cl")
    assert "ana.perez" not in t and "12.345.678" not in t and "1234 5678" not in t
    assert t.count("[CORREO_1]") == 2 and "[RUT_1]" in t and "[FONO_1]" in t
    assert m.mostrar("Listo, [CORREO_1]") == "Listo, ana.perez@aiep.cl"
    assert m.mostrar_args({"destinatario": "[CORREO_1]", "x": ["[RUT_1]"]}) == {
        "destinatario": "ana.perez@aiep.cl", "x": ["12.345.678-9"]}
    assert ia_externa.Mascara(False).ocultar("a@b.cl") == "a@b.cl"


def _transporte(visto):
    """Primera vuelta pide buscar_equipo con el marcador; la segunda responde con el marcador."""
    def h(req: httpx.Request):
        cuerpo = json.loads(req.content)
        visto.append((str(req.url), req.headers["authorization"], cuerpo))
        if len(visto) == 1:
            return httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "buscar_equipo",
                                                              "arguments": json.dumps({"q": "[CORREO_1]"})}}]}}],
                "usage": {"total_tokens": 50}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "No hay equipos de [CORREO_1]."}}],
                                         "usage": {"total_tokens": 30}})
    return httpx.MockTransport(h)


def test_conversar_anonimiza_ejecuta_aqui_y_audita_sin_contenido(con, monkeypatch):  # noqa: F811
    _activar(con)
    visto, corridas = [], []
    cli = httpx.Client(transport=_transporte(visto))
    out = ia_externa.conversar(con, F, YO, "sistema", [], "¿Qué equipo tiene ana.perez@aiep.cl?",
                               assistant.TOOLS, lambda n, a: corridas.append((n, a)) or {"equipos": []}, client=cli)
    assert corridas == [("buscar_equipo", {"q": "ana.perez@aiep.cl"})]          # la herramienta recibe el dato real
    assert out["respuesta"] == "No hay equipos de ana.perez@aiep.cl." and out["motor"] == "Gemini (Google)"
    url, auth, _ = visto[0]
    assert url == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    assert auth == "Bearer AIzaPRUEBA"
    assert "ana.perez" not in json.dumps([v[2] for v in visto])                 # nada sale en claro
    assert visto[1][2]["messages"][-1] == {"role": "tool", "tool_call_id": "c1", "content": '{"equipos": []}'}
    bit = con.execute("SELECT detalle FROM auditoria WHERE evento='ia_externa:consulta'").fetchone()["detalle"]
    assert "80 tokens" in bit and "ana" not in bit
    assert ia_externa.usadas_hoy(con) == 2


def test_tope_diario(con):  # noqa: F811
    ia_externa.guardar(con, F, YO, "gemini", "manual", "AIzaX", limite_diario=1)
    cli = httpx.Client(transport=_transporte([]))
    with pytest.raises(ia_externa.IaError, match="tope diario"):
        ia_externa.conversar(con, F, YO, "s", [], "hola", [], lambda n, a: {}, client=cli)


def test_errores_legibles(con):  # noqa: F811
    _activar(con)
    cli = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401, json={})))
    with pytest.raises(ia_externa.IaError, match="rechazó la clave"):
        ia_externa.conversar(con, F, YO, "s", [], "x", [], lambda n, a: {}, client=cli)


def test_comando_ia(con, monkeypatch):  # noqa: F811
    r = comandos.ejecutar(_ctx(con), "/ia cómo reparo un perfil de Outlook")
    assert "apagada" in r["respuesta"] and r["comando"] == "ia"
    _activar(con)
    monkeypatch.setattr(ia_externa, "conversar", lambda *a, **k: {"respuesta": "Así.", "acciones": [], "motor": "Gemini (Google)"})
    r = comandos.ejecutar(_ctx(con), "/gemini cómo reparo un perfil de Outlook")
    assert r["respuesta"] == "Así." and r["motor"] == "Gemini (Google)"
    assert any(c["cmd"] == "ia" for c in comandos.catalogo())


def _ollama_caido():
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))


def test_respaldo_cuando_el_local_falla(con, monkeypatch):  # noqa: F811
    llamado = []
    monkeypatch.setattr(ia_externa, "conversar", lambda *a, **k: llamado.append(1) or
                        {"respuesta": "Respuesta externa", "acciones": [], "motor": "Gemini (Google)"})
    # modo manual: el local falla y NO se usa la externa
    _activar(con, "manual")
    r = assistant.chat(_ctx(con), "revisa el inventario de notebooks", client=_ollama_caido())
    assert "modelo local no respondió" in r["respuesta"] and not llamado
    # modo respaldo: entra la externa
    _activar(con, "respaldo")
    r = assistant.chat(_ctx(con), "revisa el inventario de notebooks", client=_ollama_caido())
    assert r["respuesta"] == "Respuesta externa" and r["motor"] and llamado


def test_siempre_y_vuelta_al_local_si_falla(con, monkeypatch):  # noqa: F811
    _activar(con, "siempre")
    monkeypatch.setattr(ia_externa, "conversar", lambda *a, **k: {"respuesta": "Ext", "acciones": [], "motor": "G"})
    assert assistant.chat(_ctx(con), "revisa el inventario de notebooks", client=_ollama_caido())["respuesta"] == "Ext"

    def falla(*a, **k):
        raise ia_externa.IaError("sin red")
    monkeypatch.setattr(ia_externa, "conversar", falla)
    ok = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"message": {"content": "Local"}})))
    r = assistant.chat(_ctx(con), "revisa el inventario de notebooks", client=ok)
    assert r["respuesta"].startswith("Local") and "sin red" in r["respuesta"] and "motor" not in r


def test_nemotron_nvidia(con):  # noqa: F811
    p = ia_externa.guardar(con, F, YO, "nvidia", "manual", "nvapi-PRUEBA")
    assert p["activa"] and p["modelo"] == "nvidia/nemotron-3-ultra-550b-a55b"
    visto = []
    cli = httpx.Client(transport=_transporte(visto))
    out = ia_externa.conversar(con, F, YO, "s", [], "hola", [], lambda n, a: {}, client=cli)
    assert visto[0][0] == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert visto[0][2]["model"] == "nvidia/nemotron-3-ultra-550b-a55b" and out["motor"] == "Nemotron (NVIDIA)"
