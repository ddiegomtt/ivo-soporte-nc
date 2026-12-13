"""v0.18: consultas de solo lectura a Active Directory vía el agente AD del PC (RSAT)."""
import sys
import threading
from pathlib import Path

from app import ad, assistant, comandos
from tests.test_core import con  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy" / "windows"))
import ad_agent  # noqa: E402

YO = "diego.morales@aiep.cl"
FICHA = {"usuario": {"nombre": "Juan Pérez", "usuario": "juan.perez", "correo": "juan.perez@aiep.cl", "habilitada": True,
                     "bloqueada": True, "intentos_fallidos": 5, "ultimo_logon": "2026-12-11 08:10",
                     "clave_cambiada": "2026-10-01 09:00", "clave_vence": "2026-12-30 09:00", "clave_vencida": False,
                     "clave_no_vence": False, "grupos": ["GG-Docentes", "VPN"], "ou": "Docentes / NC",
                     "descripcion": "RUT 12.345.678-9 clave: Hola1234", "employeeID": "12345678-9"}}


def _agente(con, datos, error="", visto=None):  # noqa: F811
    def correr():
        for _ in range(150):
            pend = ad.pendientes(con, YO)
            if pend:
                if visto is not None:
                    visto.update(pend[0])
                ad.responder(con, YO, pend[0]["id"], datos, error)
                return
            threading.Event().wait(.02)
    t = threading.Thread(target=correr)
    t.start()
    return t


def test_consulta_va_y_vuelve_sin_datos_sensibles(con):  # noqa: F811
    visto = {}
    t = _agente(con, FICHA, visto=visto)
    r = ad.consultar(con, YO, "usuario", "juan.perez", espera=3)
    t.join()
    assert visto["tipo"] == "usuario" and visto["q"] == "juan.perez"
    u = r["usuario"]
    assert u["bloqueada"] and u["grupos"] == ["GG-Docentes", "VPN"]
    assert "employeeID" not in u and "12.345.678-9" not in u["descripcion"] and "Hola1234" not in u["descripcion"]
    assert con.execute("SELECT count(*) FROM consultas_ad").fetchone()[0] == 0
    txt = ad.texto(r)
    assert "BLOQUEADA" in txt and "Intentos fallidos: 5" in txt and "/ticket" in txt


def test_sin_agente_explica_y_valida_entrada(con):  # noqa: F811
    assert "agente de Active Directory" in ad.consultar(con, YO, "usuario", "x.y", espera=.3)["error"]
    assert "error" in ad.consultar(con, YO, "borrar", "x")
    assert "error" in ad.consultar(con, YO, "usuario", "")
    assert "error" in ad.consultar(con, YO, "usuario", "a)(|(x=*")


def test_otro_usuario_no_ve_mi_consulta(con):  # noqa: F811
    cid = ad.encolar(con, YO, "usuario", "x.y")
    assert ad.pendientes(con, "otro@aiep.cl") == []
    assert not ad.responder(con, "otro@aiep.cl", cid, {})


def test_comando_ad(con, monkeypatch):  # noqa: F811
    pedido = {}

    def falso(con, user, tipo="usuario", q="", espera=0):
        pedido.update(tipo=tipo, q=q)
        return {"tipo": tipo, "consulta": q, "lista": [{"nombre": "Juan Pérez", "usuario": "juan.perez", "habilitada": False}],
                "total": 1}
    monkeypatch.setattr(ad, "consultar", falso)
    ctx = assistant.Ctx(con, YO, frozenset({"chat"}), "windows")
    for msg, tipo, q in [("/ad juan.perez", "usuario", "juan.perez"), ("/ad juan perez", "buscar", "juan perez"),
                         ("/ad grupos juan.perez", "grupos", "juan.perez"), ("/ad grupo GG-Docentes", "miembros", "GG-Docentes"),
                         ("/ad equipo NB-0123", "equipo", "NB-0123"), ("/ad bloqueados", "bloqueados", "")]:
        r = comandos.ejecutar(ctx, msg)
        assert (pedido["tipo"], pedido["q"]) == (tipo, q), msg
        assert r["comando"] == "ad"
    assert "deshabilitada" in comandos.ejecutar(ctx, "/ad juan perez")["respuesta"]
    assert any(c["cmd"] == "ad" for c in comandos.catalogo())


def test_chat_consulta_ad_sin_depender_del_modelo(con, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ad, "consultar", lambda con, user, tipo="usuario", q="", espera=0: {"tipo": tipo, "consulta": q, **FICHA})

    class SinModelo:
        def post(self, *a, **k):
            raise AssertionError("no debe llamar al modelo")
    ctx = assistant.Ctx(con, YO, frozenset({"chat"}), "windows")
    r = assistant.chat(ctx, "¿está bloqueada la cuenta de juan.perez en AD?", [], client=SinModelo())
    assert r["acciones"][0]["herramienta"] == "consultar_ad" and "BLOQUEADA" in r["respuesta"]
    assert any(t["function"]["name"] == "consultar_ad" for t in assistant.TOOLS)


def test_agente_escapa_filtros_ldap():
    f = ad_agent.filtros("usuario", "x*)(|(cn=*")
    assert "*)(|" not in f["exacto"] and r"x\2a\29\28|\28cn=\2a" in f["exacto"]
    assert "(displayName=*juan*perez*)" in ad_agent.filtros("buscar", "juan perez")["parcial"]
    assert "(sAMAccountName=juan.perez)" in ad_agent.filtros("usuario", "juan.perez@aiep.cl")["exacto"]
    rut = ad_agent.filtros("buscar", "12.345.678-9")
    assert "(employeeID=12345678-9)" in rut["exacto"] and not rut["parcial"]
    assert "(name=NB-01)" in ad_agent.filtros("equipo", "NB-01$")["exacto"]
    assert "-EncodedCommand" not in ad_agent.PS and "IVO_AD_Q" in ad_agent.PS
    for verbo in ("Set-AD", "Unlock-AD", "Remove-AD", "Add-ADGroupMember", "New-AD", "Enable-AD", "Disable-AD"):
        assert verbo not in ad_agent.PS
