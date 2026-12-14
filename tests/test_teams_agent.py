import importlib.util
import os
import sys
from pathlib import Path

os.environ.setdefault("JARVIS_API_KEY", "k")
sys.path.insert(0, str(Path(__file__).parents[1] / "deploy/windows"))   # acceso.py
spec = importlib.util.spec_from_file_location("teams_agent", Path(__file__).parents[1] / "deploy/windows/teams_agent.py")
ta = importlib.util.module_from_spec(spec); spec.loader.exec_module(ta)


class R:
    def __init__(self, j, code=200): self._j, self.status_code = j, code
    is_success = property(lambda s: s.status_code < 300)
    text = ""
    def json(self): return self._j


class FakeGraph:
    def __init__(self): self.sent = []
    def post(self, url, json): self.sent.append(json["body"]["content"]); return R({"id": f"m{len(self.sent)}"})
    def get(self, url): return R({}, 404)


class FakeCore:
    def __init__(self): self.calls = []
    def post(self, url, **kw):
        self.calls.append((url, kw))
        if url == "/v1/solicitudes":
            return R({"id": "abc", "estado": "pending_approval", "payload_hash": "deadbeef" * 8,
                      "resumen": "ASIGNACION ...", "propuesta": {"preguntas": []}})
        return R({"encoladas": ["excel_update"]})
    def get(self, url, params=None): return R([])


def msg(i, text): return {"id": i, "body": {"content": text}}


def test_ignores_own_replies_and_routes_commands():
    g, c, st = FakeGraph(), FakeCore(), {"since": None, "sent": []}
    ta.handle(g, c, st, msg("1", f"{ta.TAG} hola"))           # respuesta propia -> ignorada
    assert not g.sent and not c.calls
    ta.handle(g, c, st, msg("2", "asignar a raul.lagos@aiep.cl COM133582010003"))
    assert c.calls[0][0] == "/v1/solicitudes" and c.calls[0][1]["data"]["destinatario"] == "raul.lagos@aiep.cl"
    assert g.sent[-1].startswith(ta.TAG) and "aprobar abc deadbeef" in g.sent[-1]
    ta.handle(g, c, st, msg("m1", "algo"))                     # id enviado por el agente -> ignorado
    ta.handle(g, c, st, msg("3", "aprobar abc deadbeef"))
    assert c.calls[-1][0] == "/v1/solicitudes/abc/decision" and "Hecho" in g.sent[-1]
