"""v0.16: el PC clasifica los correos del resumen con las reglas del servidor."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy/windows"))

from app import buzon  # noqa: E402
from app.classifier import por_reglas, reglas_para_agente  # noqa: E402

spec = importlib.util.spec_from_file_location("clasificador_pc", ROOT / "deploy/windows/clasificador_pc.py")
cpc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cpc)

CASOS = [
    ("Asignación de equipo nuevo ingreso", "Hola, llega Juan el lunes"),
    ("RE: devolución notebook", "termino de contrato, urgente"),
    ("Caso 123456 Aranda", "cuenta bloqueada, desbloquear por favor"),
    ("Newsletter", "webinar gratis"),
    ("Hola", "¿almorzamos?"),
    ("Robo de equipo", "informe de baja"),
    ("Préstamo", "necesito prestar un notebook para hoy"),
    ("Solicitud de cambio RFC", "cambio de equipo en sede"),
]


def test_pc_igual_que_servidor():
    r = reglas_para_agente()
    for a, c in CASOS:
        s, p = por_reglas(a, c), cpc.clasificar(a, c, r)
        assert (p["tipo"], p["prioridad"], p["ticket"]) == (s.tipo, s.prioridad, s.ticket_ref), a


def test_resumen_usa_tipo_del_pc(monkeypatch):
    vistos = {}

    def falso(con, usuario, texto, cuando, carpeta, espera, maximo, clasificar=False):
        vistos["clasificar"] = clasificar
        return {"periodo": "hoy", "total": 2, "correos": [
            buzon._limpio({"asunto": "Hola", "extracto": "x", "tipo": "devolucion", "prioridad": "urgente", "ticket": "99999"}),
            buzon._limpio({"asunto": "Otro", "extracto": "y", "tipo": "otro", "prioridad": "normal"})]}
    monkeypatch.setattr(buzon, "buscar", falso)
    res = buzon.resumen(None, "diego", cuando="hoy")
    assert vistos["clasificar"] is True and res["clasifico"] == "pc"
    dev = next(g for g in res["grupos"] if g["tipo"] == "devolucion")
    assert dev["correos"][0]["ticket"] == "99999" and res["urgentes"] == 1


def test_limpio_descarta_tipo_invalido():
    c = buzon._limpio({"asunto": "a", "tipo": "hackeo", "ticket": "x;drop"})
    assert "tipo" not in c


def test_agente_antiguo_clasifica_servidor(monkeypatch):
    monkeypatch.setattr(buzon, "buscar", lambda *a, **k: {"periodo": "hoy", "total": 1, "correos": [
        {"asunto": "Devolución de equipo", "extracto": ""}]})
    res = buzon.resumen(None, "diego")
    assert res["clasifico"] == "servidor" and res["grupos"][0]["tipo"] == "devolucion"
