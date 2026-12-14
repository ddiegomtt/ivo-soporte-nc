"""v0.20.5: revisar correos de meses o un año: el PC recorre mes a mes en segundo plano y avisa al terminar."""
import re
from datetime import date, datetime

from app import assistant, buzon, notify
from app.classifier import reglas_para_agente
from tests.test_core import con  # noqa: F401
from tests.test_v05 import _load_outlook_agent
from tests.test_v15 import YO

HOY = date(2026, 12, 14)


def test_rango_periodos_largos():
    assert buzon.rango("lee todos los correos de aquí a un año atrás", HOY) == (date(2025, 12, 14), HOY)
    assert buzon.rango("correos del último año", HOY) == (date(2025, 12, 14), HOY)
    assert buzon.rango("revisa los últimos 6 meses", HOY) == (date(2026, 6, 17), HOY)
    assert buzon.rango("correos del año pasado", HOY) == (date(2025, 1, 1), date(2025, 12, 31))
    assert buzon.rango("ayer", HOY) == (date(2026, 12, 13),) * 2           # lo corto sigue igual
    assert buzon.es_largo(date(2025, 12, 14), HOY) and not buzon.es_largo(date(2026, 12, 7), HOY)
    assert buzon.terminos("lee todos los correos de aquí a un año atrás") == ""


class Item:
    Class, SenderEmailType = 43, "SMTP"

    def __init__(self, cuando, asunto, cuerpo="", de="ana@aiep.cl"):
        self.ReceivedTime, self.Subject, self.Body = cuando, asunto, cuerpo
        self.SenderName, self.SenderEmailAddress = de.split("@")[0], de


class Items(list):
    def Restrict(self, f):  # noqa: N802
        if not f.startswith("[ReceivedTime]"):
            return self
        ini, fin = (datetime.strptime(x, "%d/%m/%Y") for x in re.findall(r"'(\d\d/\d\d/\d{4}) 00:00'", f))
        return Items(i for i in self if ini <= i.ReceivedTime < fin)


class Carpeta:
    Name, Folders = "Bandeja", []

    def __init__(self, items): self.Items = Items(items)


class NS:
    def __init__(self, items): self.f = Carpeta(items)
    def GetDefaultFolder(self, n): return self.f  # noqa: N802


def test_barrido_en_el_pc_cede_avanza_y_solo_devuelve_conteos():
    ag = _load_outlook_agent()
    correos = [Item(datetime(2026, 1, 5, 9), "Asignación de equipo COM 1234", "favor asignar notebook"),
               Item(datetime(2026, 3, 2, 10), "Devolución notebook", "devuelve el equipo", "luis@aiep.cl"),
               Item(datetime(2026, 3, 9, 11), "Almuerzo viernes", "x" * 5000)] * 150
    q = {"modo": "barrido", "desde": "2026-01-01", "hasta": "2026-03-31", "carpeta": "entrada", "reglas": reglas_para_agente()}
    gen, pasos = ag.barrido(NS(correos), q, cada=100), []
    try:
        while True:
            pasos.append(next(gen))
    except StopIteration as e:
        fin = e.value
    assert None in pasos and "segundos" in fin                         # cede el control mientras lee
    lotes = [p["lote"] for p in pasos if p]
    assert [l["clave"] for l in lotes][:2] == ["2026-03-25", "2026-03-18"] and len(lotes) == 13   # semanas, recientes primero
    assert sum(l["total"] for l in lotes) == 450
    assert {"asignacion": 150} in [l["tipos"] for l in lotes]
    assert "x" * 100 not in str(lotes)                                   # nada del cuerpo sale del PC
def test_revision_larga_desde_el_chat_avance_y_aviso(con):  # noqa: F811
    ctx = assistant.Ctx(con, YO, frozenset({"chat"}), "windows")
    r = assistant.chat(ctx, "lee todos los correos de aquí a un año atrás", [], client=object())
    assert r["acciones"][0]["herramienta"] == "revision_correos" and "Te aviso al terminar" in r["respuesta"]
    r2 = assistant.chat(ctx, "revisa mis correos del último año", [], client=object())
    assert "Ya tengo una revisión" in r2["respuesta"]                  # no lanza dos a la vez

    q = buzon.pendientes(con, YO)[0]
    assert q["modo"] == "barrido" and q["reglas"] and q["texto"] == ""
    assert buzon.progreso(con, YO, q["id"], {"mes": "2026-11", "meses_listos": 2, "meses": 13, "correos": 812})
    r = assistant.chat(ctx, "¿cómo va la revisión de correos?", [], client=object())
    assert "2 de 13 meses" in r["respuesta"] and "812" in r["respuesta"]

    ultimo = notify.ultimo_id(con)
    resumen = {"meses": {"2026-11": {"total": 500, "urgentes": 2, "tipos": {"asignacion": 40, "otro": 460, "raro": 1}}},
               "total": 500, "omitidos": 0, "segundos": 300, "remitentes": [["ana@aiep.cl", 90]],
               "destacados": [{"fecha": "2026-11-20 10:00", "de": "Ana <ana@aiep.cl>", "asunto": "Asignación COM 9",
                               "tipo": "asignacion", "prioridad": "urgente"}]}
    assert buzon.responder(con, YO, q["id"], [], resumen=resumen)
    aviso = notify.pendientes(con, YO, ultimo)
    assert aviso[0]["titulo"] == "Revisión de correos lista" and "500 correos" in aviso[0]["cuerpo"]
    t = assistant.chat(ctx, "¿terminaste de revisar los correos?", [], client=object())["respuesta"]
    assert "Asignaciones 40" in t and "nov 2026: 500" in t and "Asignación COM 9" in t and "raro" not in t


def test_revision_con_agente_antiguo_o_detenida(con):  # noqa: F811
    est = buzon.iniciar_revision(con, YO, "", date(2025, 12, 14), HOY)
    buzon.pendientes(con, YO)
    buzon.responder(con, YO, est["id"], [{"asunto": "x"}])               # agente viejo: lista sin resumen
    assert "versión antigua" in buzon.texto_revision(buzon.estado_revision(con, YO))
    est = buzon.iniciar_revision(con, YO, "", date(2025, 12, 14), HOY)
    buzon.pendientes(con, YO)
    con.execute("UPDATE busquedas_correo SET resultado='{\"ts\": 0}' WHERE id=?", (est["id"],))
    assert buzon.estado_revision(con, YO)["estado"] == "detenida"
    r = buzon.iniciar_revision(con, YO, "", date(2025, 12, 14), HOY)
    assert r["id"] == est["id"] and r["retomada"]                       # la misma: sigue desde lo guardado
    assert buzon.pendientes(con, YO)[0]["id"] == est["id"]
    con.execute("UPDATE busquedas_correo SET resultado='{\"ts\": 0}' WHERE id=?", (est["id"],))
    assert buzon.iniciar_revision(con, YO, "", date(2026, 6, 1), HOY)["id"] != est["id"]   # otro período: nueva
