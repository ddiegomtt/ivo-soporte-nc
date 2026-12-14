"""v0.23.3: análisis grande de correos («gestiones no hechas del último mes») en segundo plano, por lotes que se
guardan en el servidor, reanudables, y sin que la búsqueda corta bloquee al agente."""
import json
from datetime import date, datetime

import httpx

from app import assistant, buzon, notify
from app.classifier import reglas_para_agente
from tests.test_core import con  # noqa: F401
from tests.test_v05 import _load_outlook_agent
from tests.test_v15 import YO
from tests.test_v205 import NS, Item, Items

PEDIDO = ("revisa los correos del último mes, revisando el cuerpo, haz una lista de todas las gestiones no hechas: "
          "asignaciones, devoluciones, etc.")


class ItemHilo(Item):
    def __init__(self, cuando, asunto, cuerpo="", de="ana@aiep.cl", hilo=""):
        super().__init__(cuando, asunto, cuerpo, de)
        self.ConversationID = hilo


class Carpeta:
    Folders = []

    def __init__(self, nombre, items): self.Name, self.Items = nombre, Items(items)


class NS2:
    def __init__(self, entrada, enviados): self.c = {6: Carpeta("Bandeja", entrada), 5: Carpeta("Enviados", enviados)}
    def GetDefaultFolder(self, n): return self.c[n]  # noqa: N802


def _correr(gen):
    pasos = []
    try:
        while True:
            pasos.append(next(gen))
    except StopIteration as e:
        return [p for p in pasos if p], e.value


def test_pedido_de_diego_responde_al_instante_y_va_en_segundo_plano(con):  # noqa: F811
    ctx = assistant.Ctx(con, YO, frozenset({"chat"}), "windows")
    r = assistant.chat(ctx, PEDIDO, [], client=object())           # sin modelo ni espera: client no se usa
    assert r["acciones"][0]["herramienta"] == "revision_correos" and "gestiones sin cerrar" in r["respuesta"]
    q = buzon.pendientes(con, YO)[0]
    assert q["modo"] == "barrido" and q["cierre"] and (date.fromisoformat(q["hasta"]) - date.fromisoformat(q["desde"])).days == 30
    # «gestiones pendientes» sin período: último mes; no se confunde con los casos pendientes
    con.execute("DELETE FROM busquedas_correo")
    r = assistant.chat(ctx, "dame las gestiones pendientes de mis correos", [], client=object())
    assert r["acciones"][0]["herramienta"] == "revision_correos"
    assert not buzon.pide_pendientes("correos de ayer") and buzon.pide_pendientes("devoluciones pendientes en el correo")


def test_barrido_detecta_gestiones_sin_cierre_y_no_lee_lo_citado():
    ag = _load_outlook_agent()
    entrada = [ItemHilo(datetime(2026, 12, 1, 9), "Asignación de equipo para Pedro", "favor asignar notebook", hilo="A"),
               ItemHilo(datetime(2026, 12, 2, 9), "Devolución notebook Luis", "devuelve el equipo", "luis@aiep.cl", "B"),
               ItemHilo(datetime(2026, 12, 3, 9), "Préstamo de notebook", "necesito un préstamo de equipo", hilo="C"),
               ItemHilo(datetime(2026, 12, 4, 9), "RE: Préstamo de notebook",
                        "gracias\n\nDe: Diego\nEl equipo fue entregado conforme", hilo="C")]   # lo citado no cierra
    enviados = [ItemHilo(datetime(2026, 12, 5, 9), "RE: Asignación de equipo para Pedro",
                         "Hola, el equipo quedó entregado a Pedro.\n\nDe: Ana\nfavor asignar", "diego@aiep.cl", "A"),
                ItemHilo(datetime(2026, 12, 5, 10), "Asignación COM 55 (aviso)", "asignar equipo", "diego@aiep.cl", "D")]
    q = {"modo": "barrido", "desde": "2026-11-28", "hasta": "2026-12-10", "carpeta": "todos",
         "reglas": reglas_para_agente(), "cierre": buzon.CIERRE}
    lotes, fin = _correr(ag.barrido(NS2(entrada, enviados), q, cada=2))
    ges = {g["conv"]: g["tipo"] for p in lotes for g in p["lote"]["gestiones"]}
    cierres = {c for p in lotes for c in p["lote"]["cierres"]}
    assert ges == {"A": "asignacion", "B": "devolucion", "C": "prestamo"}    # lo enviado (D) no es un pedido
    assert cierres == {"A"} and "segundos" in fin
    assert "favor asignar" not in json.dumps(lotes)                        # ningún cuerpo sale del PC


def test_lote_que_falla_no_tumba_la_revision_y_se_retoma_con_hechos():
    ag = _load_outlook_agent()

    class Rota(Items):
        def __iter__(self):
            raise OSError("Outlook ocupado")

    class Carp:
        Name, Folders = "Bandeja", []

        def __init__(self): self.Items = self

        def Restrict(self, f):  # noqa: N802
            return Rota() if f.startswith("[ReceivedTime] >= '07/12/2026") else Items([ItemHilo(datetime(2026, 12, 1), "Asignación", "asignar", hilo="A")])

    q = {"modo": "barrido", "desde": "2026-11-30", "hasta": "2026-12-13", "carpeta": "entrada", "reglas": reglas_para_agente()}
    lotes, _ = _correr(ag.barrido(_NSde(Carp()), q))
    assert [p["lote"]["clave"] for p in lotes] == ["2026-12-07", "2026-11-30"]
    assert "Outlook ocupado" in lotes[0]["lote"]["error"] and lotes[1]["lote"]["total"] == 1   # el siguiente lote sigue
    lotes, _ = _correr(ag.barrido(_NSde(Carp()), q | {"hechos": ["2026-11-30"]}))
    assert [p["lote"]["clave"] for p in lotes] == ["2026-12-07"]                              # salta lo ya guardado


def _NSde(carpeta):  # noqa: N802
    class N:
        def GetDefaultFolder(self, n): return carpeta  # noqa: N802
    return N()


def test_servidor_guarda_lotes_reofrece_y_arma_gestiones_pendientes(con):  # noqa: F811
    est = buzon.iniciar_revision(con, YO, "", date(2026, 11, 14), date(2026, 12, 14))
    bid = buzon.pendientes(con, YO)[0]["id"]
    lote = {"clave": "2026-12-07", "total": 40, "urgentes": 1, "omitidos": 0, "tipos": {"asignacion": 2, "otro": 38},
            "remitentes": {"ana@aiep.cl": 30}, "destacados": [],
            "gestiones": [{"conv": "A", "fecha": "2026-12-08 09:00", "de": "Ana <ana@aiep.cl>", "asunto": "Asignación Pedro",
                           "tipo": "asignacion", "prioridad": "normal"},
                          {"conv": "B", "fecha": "2026-12-09 09:00", "de": "Luis <luis@aiep.cl>", "asunto": "Devolución Luis",
                           "tipo": "devolucion", "prioridad": "urgente"},
                          {"conv": "C", "fecha": "2026-12-09 10:00", "de": "Eva <eva@aiep.cl>", "asunto": "Cambio Eva",
                           "tipo": "cambio", "prioridad": "normal"}],
            "cierres": ["A"]}
    aviso = {"avance": {"lote": "2026-12-07", "lotes_listos": 1, "lotes": 5, "correos": 40}, "lote": lote}
    assert buzon.progreso(con, YO, bid, aviso) and buzon.progreso(con, YO, bid, aviso)      # repetido: no suma doble
    assert buzon.progreso(con, YO, bid, {"avance": {}})                                     # latido: no borra el avance
    assert "1 de 5 semanas" in buzon.texto_revision(buzon.estado_revision(con, YO))
    assert buzon.progreso(con, YO, bid, {"lote": {"clave": "2026-11-30", "error": "COM caído"}})
    # el agente se reinició: sin latido, el servidor la vuelve a ofrecer con los lotes hechos
    assert buzon.pendientes(con, YO) == []
    con.execute("UPDATE busquedas_correo SET resultado=json_set(resultado,'$.ts',0) WHERE id=?", (bid,))
    q = buzon.pendientes(con, YO)
    assert q[0]["id"] == bid and q[0]["hechos"] == ["2026-12-07"]
    # un caso hecho en IVO para el hilo C también cuenta como cerrado
    con.execute("INSERT INTO casos(id, tipo, titulo, estado, origen, conversacion) VALUES ('c1','cambio','x','hecho','correo','C')")
    ultimo = notify.ultimo_id(con)
    assert buzon.responder(con, YO, bid, [], resumen={"segundos": 120})
    t = buzon.texto_revision(buzon.estado_revision(con, YO))
    assert "Gestiones sin cerrar: 1" in t and "Devolución Luis" in t and "(urgente)" in t
    assert "Asignación Pedro" not in t and "Cambio Eva" not in t and "30/11" in t                 # semana fallida avisada
    assert "Revisé 40 correos" in t and "dic 2026: 40" in t
    assert notify.pendientes(con, YO, ultimo)[0]["titulo"] == "Revisión de correos lista"
    assert est["periodo"] == "14/11/2026 al 14/12/2026"


def test_busqueda_corta_tope_global_y_corte_por_tiempo():
    ag = _load_outlook_agent()
    muchos = [Item(datetime(2026, 12, 1, 9, i % 60), f"c{i}") for i in range(50)]

    class Todos(list):
        def Sort(self, *a): pass  # noqa: N802, E704
        def Restrict(self, f): return self  # noqa: N802, E704

    class Carp:
        def __init__(self, items, sub=()): self.Name, self.Items, self.Folders = "Bandeja", Todos(items), list(sub)

    entrada = Carp(muchos, [Carp(muchos)])
    for it in muchos:
        it.To, it.Attachments = "", type("A", (), {"Count": 0})()
    ns = _NSde(entrada)
    res, parcial = ag.buscar_correos(ns, {"desde": "2026-11-30", "max": 30, "carpeta": "entrada"})
    assert len(res) == 30 and not parcial                       # 30 en total, no 30 por carpeta
    res, parcial = ag.buscar_correos(ns, {"desde": "2026-11-30", "max": 30, "carpeta": "entrada"}, max_seg=-1)
    assert res == [] and parcial                                 # no deja al agente bloqueado


def test_agente_envia_lotes_reintenta_y_no_duplica():
    ag = _load_outlook_agent()
    enviados, fallar = [], [True]

    def handler(req):
        if fallar[0] and req.url.path.endswith("/progreso"):
            fallar[0] = False
            raise httpx.ConnectError("sin red")
        enviados.append((req.url.path, json.loads(req.content)))
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(base_url="https://ivo.test", transport=httpx.MockTransport(handler))
    q = {"id": "r1", "modo": "barrido", "desde": "2026-12-01", "hasta": "2026-12-13", "carpeta": "entrada",
         "reglas": reglas_para_agente()}
    ns = NS([Item(datetime(2026, 12, 2, 9), "Asignación de equipo", "asignar")])
    ag.BARRIDOS[:] = []
    ag.atender_busquedas(type("C", (), {"get": lambda s, u: httpx.Response(200, json=[q], request=httpx.Request("GET", u)),
                                        "post": lambda s, *a, **k: None})(), ns)
    ag.atender_busquedas(type("C", (), {"get": lambda s, u: httpx.Response(200, json=[q | {"hechos": []}],
                                                                             request=httpx.Request("GET", u)),
                                        "post": lambda s, *a, **k: None})(), ns)
    for _ in range(20):
        if not ag.BARRIDOS:
            break
        ag.avanzar_barrido(client, 0.05)
    assert ag.BARRIDOS == []
    lotes = [b["lote"]["clave"] for p, b in enviados if p.endswith("/progreso") and "lote" in b]
    assert lotes == ["2026-12-07", "2026-12-01"]                 # el que falló por red se reenvió, sin duplicar
    assert enviados[-1][0] == "/agent/busquedas/r1" and "segundos" in enviados[-1][1]["resumen"]


def test_latido_del_agente_visible_en_el_chat(con):  # noqa: F811
    buzon._VISTO.pop(YO, None)
    ctx = assistant.Ctx(con, YO, frozenset({"chat"}), "windows")
    r = assistant.chat(ctx, "¿está conectado el agente de Outlook?", [], client=object())
    assert r["acciones"][0]["herramienta"] == "estado_agente" and "no se ha conectado" in r["respuesta"]
    buzon.pendientes(con, YO, "pc=PC-DIEGO;outlook=ok")
    r = assistant.chat(ctx, "el agente de outlook funciona?", [], client=object())
    assert "está conectado en PC-DIEGO" in r["respuesta"]
    buzon.pendientes(con, YO, "pc=PC-DIEGO;outlook=no pude abrir Outlook clasico")
    assert buzon.estado_agente(YO)["estado"] == "sin_outlook"
    buzon._VISTO[YO] -= 120
    assert "no se conecta desde" in buzon.texto_agente(buzon.estado_agente(YO))
    # «¿cómo va la revisión de correos?» sigue yendo al avance, no al latido
    assert assistant.chat(ctx, "¿cómo va la revisión de correos?", [], client=object())["acciones"][0]["herramienta"] == "revision_correos"


def test_agente_relee_servidor_nuevo_y_cabecera_ascii(tmp_path, monkeypatch):
    ag = _load_outlook_agent()
    (tmp_path / "IVO").mkdir()
    (tmp_path / "IVO" / "agentes.json").write_text(json.dumps({"JARVIS_URL": "https://10.45.36.61", "JARVIS_KEY": "k2"}))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("JARVIS_KEY", "k1")
    monkeypatch.setenv("COMPUTERNAME", "PC-DIEGO")
    ag.recargar_config()
    assert ag.SERVER == "https://10.45.36.61" and ag.os.environ["JARVIS_KEY"] == "k2"
    h = ag.latido("no pude abrir Outlook clásico; reinténtalo\n")["X-IVO-Agente"]
    assert h.isascii() and h.startswith("pc=PC-DIEGO;outlook=no pude abrir Outlook clsico, reintntalo") and "\n" not in h
    with ag._cliente() as c:
        assert c.headers["X-IVO-Agente"] == "pc=PC-DIEGO;outlook=ok" and c.headers["X-API-Key"] == "k2"
