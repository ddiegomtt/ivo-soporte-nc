"""v0.5: plantillas, borradores, archivos, scopes, chat con tools y agente Outlook."""
import importlib.util
import json
import os
from pathlib import Path

import pytest
from fastapi import HTTPException

os.environ.setdefault("JARVIS_APPROVERS", "diego.morales@aiep.cl,jean.soto@aiep.cl")

from app import assistant, drafts, files, security  # noqa: E402
from app.mail_templates import TemplateError, render  # noqa: E402
from tests.test_core import con  # noqa: E402,F401  (fixture)

ROOT = Path(__file__).resolve().parents[1]
EQ = {"af": "COM133582010003", "serie": "5CG013FYFS", "marca": "HP", "modelo": "EliteBook 830 G6"}


# ---------- plantillas ----------
def test_devolucion_cc_fijo_y_asunto():
    out = render("devolucion", {"equipos": [{**EQ, "colaborador": "Raul Lagos", "correo": "r@aiep.cl", "cargo": "x"}]})
    assert out["asunto"] == "Devolución equipo Raul Lagos"
    assert "Activo.Fijo@aiep.cl" in out["cc"] and "SoporteNC@aiep.cl" in out["cc"]
    assert "COM133582010003" in out["cuerpo_html"]


def test_plantilla_bloquea_rut_y_faltantes():
    with pytest.raises(TemplateError, match="RUT"):
        render("autorizacion", {"colaborador": "Juan 15.820.480-0", "equipo": "HP", "motivo": "x"})
    with pytest.raises(TemplateError, match="Faltan"):
        render("informe_baja", {"equipos": [EQ]})
    with pytest.raises(TemplateError, match="hilo_asunto"):
        render("respuesta_af", {"af": "COM1", "destinatario_nombre": "Claudia"})


def test_html_escapado():
    out = render("autorizacion", {"colaborador": "<script>x</script>", "equipo": "HP", "motivo": "m"})
    assert "<script>" not in out["cuerpo_html"]


# ---------- archivos ----------
def test_analizar_csv(tmp_path):
    from app.config import settings
    object.__setattr__(settings, "data_dir", tmp_path)
    fid = files.save("inv.csv", "COM;SERIE;ESTADO\nCOM1;A1;EN USO\nCOM2;A2;BAJA\nCOM1;A3;EN USO\n".encode())
    assert files.analyze(fid)["filas"] == 3
    assert dict(files.analyze(fid, "contar_por", "estado")["conteo"])["EN USO"] == 2
    assert files.analyze(fid, "duplicados", "COM")["duplicados"] == [("COM1", 2)]
    assert files.analyze(fid, "buscar", valor="a2")["total"] == 1
    with pytest.raises(ValueError):
        files.save("x.exe", b"MZ")
    with pytest.raises(ValueError):
        files.analyze("../../etc/passwd")


# ---------- scopes ----------
def test_scopes():
    security.reload_keys("diego@aiep.cl:k1,jean@aiep.cl:k2:chat|crear,agent:k3:agente")
    assert security.require_scope("aprobar")("k1") == "diego@aiep.cl"
    with pytest.raises(HTTPException) as e:
        security.require_scope("aprobar")("k2")
    assert e.value.status_code == 403
    with pytest.raises(HTTPException):
        security.require_scope("agente")("k1")          # agente nunca va por defecto
    assert security.require_scope("agente")("k3") == "agent"
    with pytest.raises(ValueError):
        security.reload_keys("x:k:superadmin")
    security.reload_keys(os.getenv("JARVIS_API_KEYS", ""))


# ---------- chat con tools (Ollama simulado) ----------
class FakeOllama:
    def __init__(self, script):
        self.script, self.calls = list(script), []

    def post(self, url, json):
        self.calls.append(json)
        msg = self.script.pop(0)

        class R:
            def raise_for_status(self):
                return self

            def json(self):
                return {"message": msg}
        return R()


def _call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


ALL = frozenset(security.SCOPES)


def test_chat_crea_solicitud_pendiente(con):  # noqa: F811
    fake = FakeOllama([_call("buscar_equipo", q="5CG013FYFS"),
                       _call("crear_solicitud", accion="asignacion", texto="COM133582010003 5CG013FYFS",
                             destinatario="raul.lagos@aiep.cl"),
                       {"role": "assistant", "content": "Listo, quedó pendiente de aprobación."}])
    ctx = assistant.Ctx(con, "jean.soto@aiep.cl", ALL, "windows")
    out = assistant.chat(ctx, "asigna el HP 5CG013FYFS a raul.lagos@aiep.cl", client=fake)
    assert out["acciones"][0]["resultado"]["total"] == 1
    sol = out["acciones"][1]["resultado"]
    assert sol["estado"] == "pending_approval" and len(sol["hash8"]) == 8
    assert con.execute("SELECT estado FROM solicitudes").fetchone()[0] == "pending_approval"
    assert any(m["role"] == "tool" for m in fake.calls[-1]["messages"])   # el resultado volvió al modelo
    assert "no inventes" in fake.calls[0]["messages"][0]["content"].lower()


def test_chat_respeta_scopes_y_errores(con):  # noqa: F811
    fake = FakeOllama([_call("crear_solicitud", accion="asignacion"), _call("generar_borrador", plantilla="x", datos={}),
                       {"role": "assistant", "content": "ok"}])
    ctx = assistant.Ctx(con, "jean.soto@aiep.cl", frozenset({"chat"}), "windows")
    out = assistant.chat(ctx, "hola", client=fake)
    assert all("error" in a["resultado"] for a in out["acciones"])
    assert con.execute("SELECT count(*) FROM solicitudes").fetchone()[0] == 0


def test_chat_borrador_y_limite_iteraciones(con):  # noqa: F811
    fake = FakeOllama([_call("generar_borrador", plantilla="autorizacion",
                             datos={"colaborador": "Raul Lagos", "equipo": "HP 840 G8", "motivo": "ingreso"})] +
                      [_call("buscar_equipo", q="x")] * 10)
    ctx = assistant.Ctx(con, "diego.morales@aiep.cl", ALL, "movil")
    out = assistant.chat(ctx, "pide autorización", client=fake)
    assert out["acciones"][0]["resultado"]["para"] == ["Michael.Arce@aiep.cl"]
    # v0.21: la llamada repetida (buscar_equipo «x» otra vez) corta el bucle en vez de gastar todas las vueltas
    assert [a["herramienta"] for a in out["acciones"]] == ["generar_borrador", "buscar_equipo"]
    assert drafts.pending_for(con, "diego.morales@aiep.cl") == []    # v0.26: espera la revisión en el chat
    assert drafts.decidir(con, "diego.morales@aiep.cl", out["acciones"][0]["resultado"]["borrador_id"], "outlook")
    assert drafts.pending_for(con, "diego.morales@aiep.cl")[0]["plantilla"] == "autorizacion"
    assert drafts.pending_for(con, "jean.soto@aiep.cl") == []        # cada uno ve solo los suyos


# ---------- agente Outlook (COM simulado) ----------
def _load_outlook_agent():
    spec = importlib.util.spec_from_file_location("outlook_agent", ROOT / "deploy/windows/outlook_agent.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class FakeMail:
    def __init__(self, subject="", to="", cc=""):
        self.Subject, self.To, self.CC = subject, to, cc
        self.HTMLBody = "<html><body><p>--<br>Firma Diego</p></body></html>"
        self.saved = False

    @property
    def GetInspector(self):
        return object()

    def Save(self):
        self.saved = True

    def ReplyAll(self):
        return FakeMail("RE: " + self.Subject, "claudia.marchant@aiep.cl", "Activo.Fijo@aiep.cl")

    def Send(self):
        raise AssertionError("¡Jarvis nunca debe enviar!")


class FakeItems:
    def __init__(self, items):
        self.items = items
        self.Count = len(items)

    def Restrict(self, f):
        return FakeItems([i for i in self.items if "Devolución" in i.Subject and "Devolución" in f])

    def Sort(self, *a):
        pass

    def GetFirst(self):
        return self.items[0]


class FakeOutlook:
    def __init__(self, inbox):
        self.inbox, self.created = inbox, []

    def GetNamespace(self, _):
        o = self

        class NS:
            def GetDefaultFolder(self, _):
                return type("F", (), {"Items": FakeItems(o.inbox)})()
        return NS()

    def CreateItem(self, _):
        m = FakeMail()
        self.created.append(m)
        return m


def test_outlook_agent_nuevo_y_respuesta():
    ag = _load_outlook_agent()
    ol = FakeOutlook([FakeMail("Devolución equipo Raul Lagos")])
    d = render("autorizacion", {"colaborador": "Raul", "equipo": "HP", "motivo": "m"})
    ag.create_draft(ol, d)
    m = ol.created[0]
    assert m.saved and m.To == "Michael.Arce@aiep.cl" and m.HTMLBody.index("Favor") < m.HTMLBody.index("Firma")
    d = render("respuesta_af", {"af": "COM1", "destinatario_nombre": "Claudia",
                                "hilo_asunto": "RE: Devolución equipo Raul Lagos"})
    assert "respuesta" in ag.create_draft(ol, d)
    with pytest.raises(ValueError, match="No encontré"):
        ag.create_draft(ol, {**d, "hilo_asunto": "otro asunto"})


def test_outlook_agent_solo_envia_correo_de_acceso():
    """Excepciones (12/12 y 14/12): enviar_invitacion, enviar_formulario_gd y create_draft solo con enviar=True
    (Diego 14/12: el usuario aprueba el correo en el chat y lo envía con el botón)."""
    import ast
    src = (ROOT / "deploy/windows/outlook_agent.py").read_text(encoding="utf-8")
    llamadas = [(f.name, n) for f in ast.walk(ast.parse(src)) if isinstance(f, ast.FunctionDef)
                for n in ast.walk(f) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "Send"]
    assert [nombre for nombre, _ in llamadas] == ["create_draft", "enviar_invitacion", "enviar_formulario_gd"]
    assert src.count(".Send(") == 3
    assert "mail.Send()\n        return f\"enviado" in src and 'd.get("enviar") and d.get("aprobado")' in src
