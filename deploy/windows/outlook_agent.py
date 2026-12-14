"""Agente Outlook (PC Windows del usuario): crea BORRADORES en su propio Outlook.

Excepciones al «nunca envía» (decisiones de Diego): el correo de acceso a IVO (12/12: a UN destinatario, sin
CC/CCO, sin hilo y con el enlace de invitación) y el formulario de datos de la GD tras el «Autorizado» (14/12:
en el hilo, al colaborador, todo interno y sin datos por completar). Solo si vienen marcados por el servidor;
cualquier otra cosa queda como borrador o se rechaza.

- Usa el Outlook de escritorio ya iniciado con la cuenta M365 del PC (COM, sin Entra ni Graph).
- Pide al servidor sus borradores pendientes (GET /agent/borradores, X-API-Key del usuario).
- Si la plantilla responde en hilo (respuesta AF, datos GD): busca el último correo de la
  Bandeja con ese asunto y hace "Responder a todos", sin cambiar el asunto (regla de la guía).
- Conserva la firma (abre el Inspector antes de insertar el cuerpo) y guarda en Borradores.
- Informa el resultado (POST /agent/borradores/{id}/ack).
- Tiempo real: escucha el evento ItemAdd de la Bandeja de entrada y envía cada correo nuevo al
  servidor local (POST /agent/correos), que lo clasifica (cuenta, ticket, cambio...) y avisa.
  Al iniciar, recupera lo que llegó mientras el PC estuvo apagado (desde la última marca).
  Solo lee: no mueve, no marca como leído, no borra.

Uso:  set JARVIS_URL=https://ivo.lan & set JARVIS_KEY=<clave de diego>
      python outlook_agent.py            (tiempo real + borradores)
      python outlook_agent.py --once     (una pasada, p.ej. tarea programada)
      python outlook_agent.py --no-inbox (solo borradores)
Requisitos: pip install pywin32 httpx
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clasificador_pc  # noqa: E402
from acceso import cabeceras

try:                      # pywin32 lo necesita para leer fechas de Outlook (ReceivedTime); PyInstaller no lo ve solo
    import win32timezone  # noqa: F401
except ImportError:       # pruebas en Linux
    pass

SERVER = os.getenv("JARVIS_URL", "https://ivo.lan")
VERIFY = os.getenv("JARVIS_CA", True)
POLL = int(os.getenv("OUTLOOK_POLL_SECONDS", "30"))
OL_MAIL, OL_INBOX, OL_MAILITEM_CLASS = 0, 6, 43
PR_INTERNET_MESSAGE_ID = "http://schemas.microsoft.com/mapi/proptag/0x1035001F"
STATE = Path(os.getenv("LOCALAPPDATA", ".")) / "IVO" / "outlook_state.json"
CATCHUP_MAX = timedelta(days=int(os.getenv("OUTLOOK_CATCHUP_DAYS", "2")))
BODY_MAX = 4000
_BODY = re.compile(r"<body[^>]*>", re.I)


def _insert_html(original: str, cuerpo: str) -> str:
    """Inserta el cuerpo al inicio del <body>, antes de la firma / hilo citado."""
    m = _BODY.search(original or "")
    if not m:
        return cuerpo + (original or "")
    return original[:m.end()] + cuerpo + original[m.end():]


def _find_thread(ns, asunto: str):
    inbox = ns.GetDefaultFolder(OL_INBOX)
    base = re.sub(r"^\s*((RE|RV|FW|FWD)\s*:\s*)+", "", asunto, flags=re.I).replace("'", "''")
    items = inbox.Items.Restrict(f"@SQL=\"urn:schemas:httpmail:subject\" like '%{base}%'")
    items.Sort("[ReceivedTime]", True)
    return items.GetFirst() if items.Count else None


def _add_missing(mail, field: str, addrs: list[str]) -> None:
    actual = (getattr(mail, field) or "").lower()
    faltan = [a for a in addrs if a.lower() not in actual]
    if faltan:
        setattr(mail, field, "; ".join(filter(None, [getattr(mail, field)] + faltan)))


def create_draft(outlook, d: dict) -> str:
    """Crea el borrador y lo guarda. No existe ninguna ruta que llame al envío."""
    ns = outlook.GetNamespace("MAPI")
    mail = None
    if d.get("responder_en_hilo"):
        if not d.get("hilo_asunto"):
            if not d.get("asunto"):
                raise ValueError("La plantilla responde en hilo y no se indicó el asunto del hilo")
        else:
            original = _find_thread(ns, d["hilo_asunto"])
            if original is None:
                raise ValueError(f"No encontré en la Bandeja un correo con asunto '{d['hilo_asunto']}'")
            mail = original.ReplyAll()
            _add_missing(mail, "CC", d.get("cc", []))
    if mail is None:
        mail = outlook.CreateItem(OL_MAIL)
        mail.To = "; ".join(d.get("para", []))
        mail.CC = "; ".join(d.get("cc", []))
        mail.Subject = d.get("asunto", "")
    mail.GetInspector                      # fuerza a Outlook a cargar la firma predeterminada
    mail.HTMLBody = _insert_html(mail.HTMLBody, d["cuerpo_html"])
    mail.Save()                            # queda en Borradores; el envío lo hace una persona
    return f"borrador guardado ({'respuesta' if d.get('responder_en_hilo') and d.get('hilo_asunto') else 'nuevo'})"


ENVIABLES = frozenset({"invitacion_ivo"})
_CORREO = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def enviar_invitacion(outlook, d: dict) -> str:
    """Envía el correo de acceso a IVO. Única ruta del agente que envía; valida todo antes de hacerlo."""
    para = d.get("para") or []
    if d.get("plantilla") not in ENVIABLES or not d.get("enviar"):
        raise ValueError("Solo el correo de acceso a IVO se envía automáticamente")
    if len(para) != 1 or not _CORREO.match(para[0]) or d.get("cc") or d.get("responder_en_hilo"):
        raise ValueError("El correo de acceso debe ir a un único destinatario, sin copias")
    if "?invitacion=" not in d.get("cuerpo_html", ""):
        raise ValueError("El correo de acceso no trae el enlace de invitación")
    mail = outlook.CreateItem(OL_MAIL)
    mail.To, mail.CC, mail.BCC = para[0], "", ""
    mail.Subject = d.get("asunto", "")
    mail.GetInspector                      # firma predeterminada
    mail.HTMLBody = _insert_html(mail.HTMLBody, d["cuerpo_html"])
    mail.Send()
    return f"correo de acceso enviado a {para[0]}"


_INTERNO = re.compile(r"@aiep\.cl$", re.I)


def enviar_formulario_gd(outlook, d: dict) -> str:
    """Segunda excepción (Diego, 14/12): el formulario de datos de la GD, tras el «Autorizado», se envía solo.
    Responder a todos en el hilo de la autorización: el colaborador en Para, el resto del hilo en CC; todo interno."""
    para = d.get("para") or []
    if d.get("plantilla") != "datos_gd" or not d.get("enviar") or not d.get("hilo_asunto"):
        raise ValueError("Solo el formulario de GD en el hilo de la autorización se envía automáticamente")
    if len(para) != 1 or not _CORREO.match(para[0]) or not _INTERNO.search(para[0]):
        raise ValueError("El formulario de GD va a un único colaborador con correo institucional")
    if "[COMPLETAR" in d.get("cuerpo_html", "") or "REVISAR Y BORRAR" in d.get("cuerpo_html", ""):
        raise ValueError("El formulario tiene datos por completar: queda como borrador")
    original = _find_thread(outlook.GetNamespace("MAPI"), d["hilo_asunto"])
    if original is None:
        raise ValueError(f"No encontré en la Bandeja un correo con asunto '{d['hilo_asunto']}'")
    mail = original.ReplyAll()
    otros = [a.strip() for a in f"{mail.To};{mail.CC}".split(";") if a.strip() and para[0].lower() not in a.lower()]
    mail.To, mail.CC = para[0], "; ".join(otros)
    _add_missing(mail, "CC", d.get("cc", []))
    if any(not _INTERNO.search(re.sub(r".*<|>.*", "", a).strip()) for a in mail.CC.split(";") if "@" in a):
        raise ValueError("El hilo tiene destinatarios externos: queda como borrador")
    mail.GetInspector
    mail.HTMLBody = _insert_html(mail.HTMLBody, d["cuerpo_html"])
    mail.Send()
    return f"formulario de GD enviado a {para[0]}"


def procesar(outlook, d: dict) -> str:
    """Correo de acceso y formulario de GD marcados por el servidor → se envían. Todo lo demás → borrador."""
    if d.get("enviar"):
        return (enviar_formulario_gd if d.get("plantilla") == "datos_gd" else enviar_invitacion)(outlook, d)
    return create_draft(outlook, d)


# --- Lectura de la Bandeja (solo lectura) -------------------------------------------
def _smtp(item) -> str:
    try:
        if item.SenderEmailType == "EX":
            u = item.Sender.GetExchangeUser()
            if u is not None:
                return u.PrimarySmtpAddress
    except Exception:  # noqa: BLE001
        pass
    return item.SenderEmailAddress or ""


def mail_to_dict(item) -> dict | None:
    if getattr(item, "Class", None) != OL_MAILITEM_CLASS:
        return None                                   # invitaciones, informes de entrega, etc.
    try:
        mid = item.PropertyAccessor.GetProperty(PR_INTERNET_MESSAGE_ID)
    except Exception:  # noqa: BLE001
        mid = ""
    return {"message_id": mid or f"entry:{item.EntryID}", "asunto": item.Subject or "",
            "remitente": _smtp(item), "cuerpo": (item.Body or "")[:BODY_MAX],
            "conversacion": getattr(item, "ConversationID", "") or "", "recibido": str(item.ReceivedTime)}


# --- Búsqueda a pedido del chat (solo lectura) ----------------------------------------
OL_SENT = 5
_CAMPOS = ("urn:schemas:httpmail:subject", "urn:schemas:httpmail:textdescription",
           "urn:schemas:httpmail:fromname", "urn:schemas:httpmail:fromemail", "urn:schemas:httpmail:displayto")


def _carpetas(ns, cual: str, prof: int = 2):
    """Bandeja de entrada (y sus subcarpetas) y/o Enviados."""
    def bajar(f, n):
        yield f
        if n > 0:
            try:
                for sub in f.Folders:
                    yield from bajar(sub, n - 1)
            except Exception:  # noqa: BLE001
                return
    if cual in ("todos", "entrada"):
        yield from bajar(ns.GetDefaultFolder(OL_INBOX), prof)
    if cual in ("todos", "enviados"):
        yield ns.GetDefaultFolder(OL_SENT)


def _dasl(terminos: list[str], todos: bool) -> str:
    def uno(t):
        t = t.replace("'", "''").replace("%", "")
        return "(" + " OR ".join(f'"{c}" like \'%{t}%\'' for c in _CAMPOS) + ")"
    return "@SQL=" + (" AND " if todos else " OR ").join(uno(t) for t in terminos)


BUSQUEDA_MAX_SEG = float(os.getenv("OUTLOOK_BUSQUEDA_SEG", "75"))   # el chat espera ~3 min; lo que pase de esto va en segundo plano


def buscar_correos(ns, q: dict, max_seg: float = BUSQUEDA_MAX_SEG) -> tuple[list[dict], bool]:
    """Busca por fecha (Jet) y palabras (DASL) sin mover ni marcar nada. Devuelve (lo más reciente primero, parcial).
    Tope de correos para TODAS las carpetas juntas y de tiempo: el agente no queda bloqueado minutos leyendo
    cuerpos (mientras lee no atiende al servidor y el chat cree que se desconectó)."""
    desde = datetime.fromisoformat(q["desde"]) if q.get("desde") else datetime.now() - timedelta(days=120)
    hasta = (datetime.fromisoformat(q["hasta"]) + timedelta(days=1)) if q.get("hasta") else None
    terminos = [t for t in (q.get("texto") or "").split() if len(t) > 1][:6]
    maximo = int(q.get("max") or 15)
    reglas = q.get("reglas")                         # resumen: se clasifica aquí, con el cuerpo completo
    limite = time.monotonic() + max_seg
    out: list[tuple] = []
    parcial = False
    for intento in ((True, False) if len(terminos) > 1 else (True,)):
        out.clear()
        for f in _carpetas(ns, q.get("carpeta") or "todos"):
            if len(out) >= maximo or parcial:
                break
            try:
                items = f.Items
                items.Sort("[ReceivedTime]", True)
                filtro = f"[ReceivedTime] >= '{desde:%d/%m/%Y} 00:00'"
                if hasta:
                    filtro += f" AND [ReceivedTime] < '{hasta:%d/%m/%Y} 00:00'"
                items = items.Restrict(filtro)
                if terminos:
                    items = items.Restrict(_dasl(terminos, intento))
                for it in items:
                    if len(out) >= maximo:
                        break
                    if time.monotonic() > limite:
                        parcial = True
                        break
                    try:
                        if getattr(it, "Class", None) != OL_MAILITEM_CLASS:
                            continue
                        rec = it.ReceivedTime
                        cuerpo = it.Body or ""
                        d = {"fecha": f"{rec:%Y-%m-%d %H:%M}", "carpeta": f.Name, "de": f"{it.SenderName} <{_smtp(it)}>",
                             "para": (it.To or "")[:200], "asunto": it.Subject or "",
                             "extracto": cuerpo[:300 if reglas else 900], "adjuntos": it.Attachments.Count}
                        if reglas:
                            d.update(clasificador_pc.clasificar(d["asunto"], cuerpo, reglas))
                        out.append((str(rec)[:19], d))
                    except Exception as e:  # noqa: BLE001  un correo dañado no corta la búsqueda
                        print("correo omitido en búsqueda:", e)
            except Exception as e:  # noqa: BLE001  una carpeta rara no corta la búsqueda
                print("carpeta omitida:", getattr(f, "Name", "?"), e)
        if out:
            break
    out.sort(key=lambda x: x[0], reverse=True)
    return [d for _, d in out[:maximo]], parcial


# --- Revisión de períodos largos en segundo plano, por lotes semanales -------------------
LOTE_DIAS = 7
GESTIONES = ("asignacion", "devolucion", "cambio", "prestamo", "baja", "cuenta")
# Respaldo: el servidor manda el patrón completo en cada revisión (q["cierre"]).
CIERRE = (r"\b(fue|ha sido|queda|quedo) (entregad|devuelt|recibid|asignad|habilitad|desbloquead|resuelt|realizad)\w*|"
          r"\bse (entrego|hizo entrega|realizo|efectuo|recibio|cierra|cerro)\b|\b(recibid[oa]|recepcion|entregad[oa]) conforme\b")
# Lo citado de mensajes anteriores no cuenta para el cierre: se corta en «De:», «-----Mensaje original», «El … escribió:»
_CITA = re.compile(r"(?im)^\s*(de|from|enviado el|sent)\s*:\s|^\s*-{2,}\s*(mensaje original|original message)|^\s*el .{5,160} escribi[oó]:")


def _lotes(desde: date, hasta: date, dias: int = LOTE_DIAS) -> list[tuple[date, date, str]]:
    """Ventanas [ini, fin) de `dias` días, de la más reciente a la más antigua: lo útil llega primero."""
    out, fin = [], hasta + timedelta(days=1)
    while fin > desde:
        ini = max(desde, fin - timedelta(days=dias))
        out.append((ini, fin, f"{ini:%Y-%m-%d}"))
        fin = ini
    return out


def _sin_cita(cuerpo: str) -> str:
    m = _CITA.search(cuerpo or "")
    return (cuerpo[:m.start()] if m else cuerpo or "")[:1500]


def _hilo(it, asunto: str) -> str:
    try:
        conv = it.ConversationID or ""
    except Exception:  # noqa: BLE001
        conv = ""
    return conv or "asunto:" + clasificador_pc._n(re.sub(r"^\s*((re|rv|fw|fwd)\s*:\s*)+", "", asunto, flags=re.I))[:150]


def _lote(carpetas, ini: date, fin: date, clave: str, terminos, reglas, cierre, cada: int, cuenta: list):
    """Sub-generador: lee un lote (todas las carpetas), cede None cada `cada` correos y devuelve el lote armado.
    Solo salen del PC conteos, el asunto/remitente/fecha de las gestiones y el ID del hilo."""
    lote = {"clave": clave, "total": 0, "urgentes": 0, "omitidos": 0, "tipos": {}, "remitentes": {}, "destacados": [],
            "gestiones": {}, "cierres": set()}
    for f, enviado in carpetas:
        try:
            items = f.Items.Restrict(f"[ReceivedTime] >= '{ini:%d/%m/%Y} 00:00' AND [ReceivedTime] < '{fin:%d/%m/%Y} 00:00'")
            if terminos:
                items = items.Restrict(_dasl(terminos, True))
        except Exception as e:  # noqa: BLE001  una carpeta rara (sin filtro posible) se salta; el resto del lote sigue
            print("carpeta omitida en revisión:", getattr(f, "Name", "?"), e)
            continue
        for it in items:                      # si Outlook falla a mitad de la lectura, se reintenta el lote completo
            cuenta[0] += 1
            if cuenta[0] % cada == 0:
                yield None
            try:
                if getattr(it, "Class", None) != OL_MAILITEM_CLASS:
                    continue
                asunto, cuerpo = it.Subject or "", it.Body or ""
                c = clasificador_pc.clasificar(asunto, cuerpo, reglas) if reglas else {"tipo": "otro", "prioridad": "normal"}
                de = _smtp(it).lower()
                fecha = f"{it.ReceivedTime:%Y-%m-%d %H:%M}"
                hilo = _hilo(it, asunto)
                propio = clasificador_pc._n(_sin_cita(cuerpo))
            except Exception:  # noqa: BLE001  correo dañado o protegido
                lote["omitidos"] += 1
                continue
            lote["total"] += 1
            lote["tipos"][c["tipo"]] = lote["tipos"].get(c["tipo"], 0) + 1
            lote["urgentes"] += c["prioridad"] == "urgente"
            lote["remitentes"][de] = lote["remitentes"].get(de, 0) + 1
            if cierre.search(propio):
                lote["cierres"].add(hilo)
            d = {"fecha": fecha, "de": f"{it.SenderName} <{de}>", "asunto": asunto[:150], **c}
            if c["tipo"] in GESTIONES and not enviado:             # el pedido llega a la Bandeja; lo enviado solo cierra
                if hilo not in lote["gestiones"] or fecha < lote["gestiones"][hilo]["fecha"]:
                    lote["gestiones"][hilo] = d | {"conv": hilo}
            if c["tipo"] != "otro" or c["prioridad"] == "urgente":
                lote["destacados"] = sorted(lote["destacados"] + [d], key=lambda x: (x["prioridad"] == "urgente", x["fecha"]),
                                            reverse=True)[:15]
    lote["remitentes"] = dict(sorted(lote["remitentes"].items(), key=lambda kv: -kv[1])[:30])
    lote["gestiones"] = list(lote["gestiones"].values())[:400]
    lote["cierres"] = sorted(lote["cierres"])[:2000]
    return lote


def barrido(ns, q: dict, cada: int = 200, intentos: int = 2):
    """Generador: recorre por lotes semanales (más reciente primero), clasifica con las reglas del servidor y detecta
    gestiones sin mensaje de cierre en su hilo. Cede None cada `cada` correos (el agente sigue atendiendo lo demás) y
    {"avance", "lote"} al cerrar cada lote, que el servidor guarda: si el agente se reinicia, el servidor vuelve a
    ofrecer la revisión con `hechos` y se salta lo ya guardado. Un lote que falla `intentos` veces se informa con su
    error y la revisión sigue. Devuelve (StopIteration.value) {"segundos": n}."""
    desde = date.fromisoformat(q["desde"])
    hasta = date.fromisoformat(q["hasta"]) if q.get("hasta") else date.today()
    terminos = [t for t in (q.get("texto") or "").split() if len(t) > 1][:6]
    reglas, cierre = q.get("reglas"), re.compile(q.get("cierre") or CIERRE)
    lotes, hechos = _lotes(desde, hasta), set(q.get("hechos") or [])
    cual = q.get("carpeta") or "todos"
    carpetas = ([(f, False) for f in _carpetas(ns, "entrada")] if cual in ("todos", "entrada") else []) + \
               ([(f, True) for f in _carpetas(ns, "enviados")] if cual in ("todos", "enviados") else [])
    t0, cuenta, correos = time.monotonic(), [0], 0
    for i, (ini, fin, clave) in enumerate(lotes):
        if clave in hechos:
            continue
        for intento in range(intentos):
            try:
                lote = yield from _lote(carpetas, ini, fin, clave, terminos, reglas, cierre, cada, cuenta)
                break
            except Exception as e:  # noqa: BLE001  Outlook ocupado, carpeta que se movió, COM desconectado
                print(f"lote {clave} falló (intento {intento + 1}):", e)
                lote = {"clave": clave, "error": f"{type(e).__name__}: {e}"[:160]}
        correos += lote.get("total", 0)
        yield {"avance": {"lote": clave, "lotes_listos": i + 1, "lotes": len(lotes), "correos": correos}, "lote": lote}
    return {"segundos": int(time.monotonic() - t0)}


BARRIDOS: list[dict] = []          # a lo más uno a la vez (el servidor no inicia otro mientras corre)
LATIDO_SEG = 30


def avanzar_barrido(client: httpx.Client, segundos: float = 1.0) -> None:
    """Avanza la revisión en curso durante `segundos`. Cada lote listo se envía al servidor (si falla la red, se
    reintenta antes de leer más: nada se pierde) y cada 30 s va un latido para que el servidor sepa que sigue viva."""
    if not BARRIDOS:
        return
    b = BARRIDOS[0]
    if b.get("por_enviar"):
        try:
            client.post(f"/agent/busquedas/{b['id']}/progreso", json=b["por_enviar"]).raise_for_status()
            b["por_enviar"], b["latido"] = None, time.monotonic()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:            # el servidor ya no la tiene (vencida o reemplazada)
                BARRIDOS.pop(0)
            print("lote rechazado:", e)
            return
        except httpx.HTTPError as e:
            print("lote no enviado, se reintenta:", e)
            return
    if "final" not in b:
        fin = time.monotonic() + segundos
        try:
            while time.monotonic() < fin:
                paso = next(b["gen"])
                if paso:
                    b["por_enviar"], b["avance"] = paso, paso["avance"]
                    return avanzar_barrido(client, max(0.0, fin - time.monotonic()))
            if time.monotonic() - b.get("latido", 0) > LATIDO_SEG:
                try:
                    client.post(f"/agent/busquedas/{b['id']}/progreso", json={"avance": b.get("avance") or {}})
                    b["latido"] = time.monotonic()
                except httpx.HTTPError as e:
                    print("latido no enviado:", e)
            return
        except StopIteration as e:
            b["final"] = {"resumen": e.value}
        except Exception as e:  # noqa: BLE001
            b["final"] = {"error": f"la revisión se detuvo: {e}"[:300]}
    try:
        client.post(f"/agent/busquedas/{b['id']}", json=b["final"]).raise_for_status()
        BARRIDOS.pop(0)
        print(f"revisión {b['id']} terminada")
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            BARRIDOS.pop(0)
        print("resultado de la revisión rechazado:", e)
    except httpx.HTTPError as e:
        print("resultado de la revisión no enviado, se reintenta:", e)


def atender_busquedas(client: httpx.Client, ns) -> int:
    pend = client.get("/agent/busquedas").raise_for_status().json()
    for q in pend:
        if q.get("modo") == "barrido":
            if BARRIDOS and BARRIDOS[0]["id"] == q["id"]:    # ya la estoy leyendo (el servidor la reofreció)
                continue
            BARRIDOS[:] = [{"id": q["id"], "gen": barrido(ns, q), "latido": time.monotonic()}]
            print(f"revisión {q['id']}: {q.get('desde')} a {q.get('hasta') or 'hoy'}"
                  + (f", retomada ({len(q['hechos'])} lotes ya listos)" if q.get("hechos") else ""))
            continue
        try:
            res, parcial = buscar_correos(ns, q)
            body = {"resultados": res, "parcial": parcial}
        except Exception as e:  # noqa: BLE001
            body = {"resultados": [], "error": str(e)[:300]}
        client.post(f"/agent/busquedas/{q['id']}", json=body).raise_for_status()
        print(f"búsqueda {q['id']}: {len(body['resultados'])} correo(s)")
    return len(pend)


def _load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st), encoding="utf-8")


def send_mail(client: httpx.Client, item) -> dict | None:
    d = mail_to_dict(item)
    if not d:
        return None
    r = client.post("/agent/correos", json=d).raise_for_status().json()
    if r.get("accion") in ("creado", "actualizado"):
        print(f"{r['accion'].upper():11} {r.get('tipo', ''):10} {d['asunto'][:60]}")
    return r


def catch_up(client: httpx.Client, ns, desde: datetime) -> int:
    """Correos que llegaron mientras el agente no corría (el servidor deduplica por Message-ID)."""
    items = ns.GetDefaultFolder(OL_INBOX).Items
    items.Sort("[ReceivedTime]", False)
    found = items.Restrict(f"[ReceivedTime] >= '{desde:%d/%m/%Y %H:%M}'")
    n = 0
    for it in list(found):
        if send_mail(client, it):
            n += 1
    return n


class InboxEvents:
    """Handler COM: Outlook llama OnItemAdd en cuanto un correo entra a la Bandeja."""
    queue: list = []

    def OnItemAdd(self, item):  # noqa: N802  (nombre del evento COM)
        try:
            InboxEvents.queue.append(item.EntryID)
        except Exception:  # noqa: BLE001
            pass


def run_once(client: httpx.Client, outlook) -> int:
    pend = client.get("/agent/borradores").raise_for_status().json()
    for d in pend:
        try:
            ok, detalle = True, procesar(outlook, d)
        except Exception as e:  # noqa: BLE001  se informa al servidor y sigue con el resto
            ok, detalle = False, str(e)[:300]
        client.post(f"/agent/borradores/{d['id']}/ack", json={"ok": ok, "detalle": detalle}).raise_for_status()
        print(("OK  " if ok else "ERR ") + d["id"], detalle)
    return len(pend)


SIN_SERVIDOR_SEG = 300            # tanto sin poder hablar con el servidor → se rehace la conexión desde cero


class ServidorPerdido(Exception):
    """Muchos minutos sin servidor: se relee agentes.json (URL o clave nuevas) y se abre una conexión limpia."""


def recargar_config() -> None:
    """La app de IVO reescribe %APPDATA%\\IVO\\agentes.json al cambiar de servidor o de clave: se lee en cada
    reconexión para no quedar pegado a un servidor viejo (migración a otra IP, otra URL)."""
    global SERVER
    f = Path(os.getenv("APPDATA", "")) / "IVO" / "agentes.json"
    try:
        datos = json.loads(f.read_text("utf-8"))
    except (OSError, ValueError):
        return
    for k in ("JARVIS_URL", "JARVIS_KEY", "JARVIS_ACCESS"):
        if isinstance(datos.get(k), str):
            os.environ[k] = datos[k]
    SERVER = os.environ.get("JARVIS_URL", SERVER)


def latido(outlook: str = "ok") -> dict[str, str]:
    """Cabecera que el servidor guarda con cada consulta: el chat responde «¿está conectado el agente de Outlook?»."""
    v = f"pc={os.getenv('COMPUTERNAME', '?')};outlook={outlook.replace(';', ',')}"
    return {"X-IVO-Agente": " ".join(v.encode("ascii", "ignore").decode().split())[:200]}   # cabecera: solo ASCII


def _cliente(outlook: str = "ok", timeout: float = 30) -> httpx.Client:
    return httpx.Client(base_url=SERVER, headers=cabeceras(os.environ["JARVIS_KEY"]) | latido(outlook), verify=VERIFY,
                        timeout=httpx.Timeout(timeout, connect=10))


def _run() -> None:
    import pythoncom
    import win32com.client

    recargar_config()
    pythoncom.CoInitialize()
    outlook = win32com.client.Dispatch("Outlook.Application")
    ns = outlook.GetNamespace("MAPI")
    ns.GetDefaultFolder(OL_INBOX)                                       # falla aquí si Outlook no responde
    inbox_on = "--no-inbox" not in sys.argv
    st = _load_state()
    ultimo_ok = time.monotonic()
    print(f"conectado a {SERVER} y a Outlook")
    with _cliente() as client:
        events = None
        if inbox_on:
            desde = max(datetime.fromisoformat(st["ultimo"]) - timedelta(minutes=10) if st.get("ultimo") else datetime.now() - timedelta(hours=8),
                        datetime.now() - CATCHUP_MAX)
            try:
                print("recuperados:", catch_up(client, ns, desde))
            except httpx.HTTPError as e:
                print("servidor no disponible:", e)
            inbox_items = ns.GetDefaultFolder(OL_INBOX).Items          # mantener la referencia viva
            events = win32com.client.DispatchWithEvents(inbox_items, InboxEvents)
        next_poll = next_busq = next_aviso = 0.0
        while True:
            pythoncom.PumpWaitingMessages()                             # entrega los eventos ItemAdd
            while InboxEvents.queue:
                eid = InboxEvents.queue.pop(0)
                try:
                    send_mail(client, ns.GetItemFromID(eid))
                    st["ultimo"] = datetime.now().isoformat(timespec="seconds")
                    _save_state(st)
                except httpx.HTTPError as e:
                    print("servidor no disponible, se reintenta:", e)
                    InboxEvents.queue.insert(0, eid)
                    time.sleep(5)
                    break
                except Exception as e:  # noqa: BLE001
                    print("correo omitido:", e)
            if inbox_on and time.monotonic() >= next_busq:
                try:
                    atender_busquedas(client, ns)                       # el chat espera: se revisa cada 2 s (y es el latido)
                    ultimo_ok = time.monotonic()
                except httpx.HTTPError as e:
                    if time.monotonic() >= next_aviso:                  # 401/403 o servidor caído: queda en el registro
                        print("búsquedas: servidor no disponible o clave rechazada:", e)
                        next_aviso = time.monotonic() + 300
                    if time.monotonic() - ultimo_ok > SIN_SERVIDOR_SEG:
                        raise ServidorPerdido(f"{int(SIN_SERVIDOR_SEG / 60)} min sin servidor ({e})") from e
                next_busq = time.monotonic() + 2
            if BARRIDOS:
                avanzar_barrido(client)                                 # por tramos de 1 s: el resto sigue respondiendo
            if time.monotonic() >= next_poll:
                try:
                    run_once(client, outlook)
                    if inbox_on:
                        st["ultimo"] = datetime.now().isoformat(timespec="seconds")
                        _save_state(st)
                except httpx.HTTPError as e:
                    print("servidor no disponible:", e)
                next_poll = time.monotonic() + POLL
            if "--once" in sys.argv:
                break
            if not BARRIDOS:
                time.sleep(0.5)
        del events


def _motivo_sin_outlook(e: Exception) -> str:
    return ("no pude abrir Outlook clásico en este PC (" + f"{type(e).__name__}: {e}"[:160] + "). Abre Outlook clásico; "
            "el Outlook nuevo (olk.exe) no permite que otros programas lean el correo.")


def esperar_sin_outlook(segundos: float, motivo: str) -> None:
    """Mientras Outlook no responde, el chat no queda esperando: cada búsqueda se contesta con la causa."""
    fin = time.monotonic() + segundos
    try:
        recargar_config()
        with _cliente(motivo[:150], 15) as c:
            while time.monotonic() < fin:
                for q in c.get("/agent/busquedas").raise_for_status().json():
                    c.post(f"/agent/busquedas/{q['id']}", json={"resultados": [], "error": motivo})
                time.sleep(2)
    except (httpx.HTTPError, KeyError) as e:
        print("sin servidor mientras Outlook no responde:", e)
        time.sleep(max(0.0, fin - time.monotonic()))


def main() -> None:
    """Siempre vivo: si Outlook se cierra, se reinicia o COM se desconecta, vuelve a conectarse solo.
    (Dispatch abre Outlook en segundo plano si no está abierto.) La tarea programada lo relanza si el
    proceso muere; esto cubre las caídas dentro del proceso."""
    espera = 10
    while True:
        try:
            _run()
            if "--once" in sys.argv:
                return
        except KeyboardInterrupt:
            return
        except ServidorPerdido as e:                 # Outlook está bien: solo se reconecta (DNS, IP o clave nuevas)
            print(f"{e}; reconecto en 10 s")
            time.sleep(10)
        except Exception as e:  # noqa: BLE001  (pywintypes.com_error, Outlook cerrado, etc.)
            print(f"conexión con Outlook perdida ({type(e).__name__}: {e}); reintento en {espera} s")
            esperar_sin_outlook(espera, _motivo_sin_outlook(e))
            espera = min(espera * 2, 300)
        else:
            espera = 10


if __name__ == "__main__":
    main()
