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
from datetime import datetime, timedelta
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clasificador_pc  # noqa: E402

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


def buscar_correos(ns, q: dict) -> list[dict]:
    """Busca por fecha (Jet) y palabras (DASL) sin mover ni marcar nada. Devuelve lo más reciente primero."""
    desde = datetime.fromisoformat(q["desde"]) if q.get("desde") else datetime.now() - timedelta(days=120)
    hasta = (datetime.fromisoformat(q["hasta"]) + timedelta(days=1)) if q.get("hasta") else None
    terminos = [t for t in (q.get("texto") or "").split() if len(t) > 1][:6]
    maximo = int(q.get("max") or 15)
    reglas = q.get("reglas")                         # resumen: se clasifica aquí, con el cuerpo completo
    out: list[tuple] = []
    for intento in ((True, False) if len(terminos) > 1 else (True,)):
        out.clear()
        for f in _carpetas(ns, q.get("carpeta") or "todos"):
            try:
                items = f.Items
                items.Sort("[ReceivedTime]", True)
                filtro = f"[ReceivedTime] >= '{desde:%d/%m/%Y} 00:00'"
                if hasta:
                    filtro += f" AND [ReceivedTime] < '{hasta:%d/%m/%Y} 00:00'"
                items = items.Restrict(filtro)
                if terminos:
                    items = items.Restrict(_dasl(terminos, intento))
                n = 0
                for it in items:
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
                        continue
                    n += 1
                    if n >= maximo:
                        break
            except Exception as e:  # noqa: BLE001  una carpeta rara no corta la búsqueda
                print("carpeta omitida:", getattr(f, "Name", "?"), e)
        if out:
            break
    out.sort(key=lambda x: x[0], reverse=True)
    return [d for _, d in out[:maximo]]


def atender_busquedas(client: httpx.Client, ns) -> int:
    pend = client.get("/agent/busquedas").raise_for_status().json()
    for q in pend:
        try:
            body = {"resultados": buscar_correos(ns, q)}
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


def _run() -> None:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    outlook = win32com.client.Dispatch("Outlook.Application")
    ns = outlook.GetNamespace("MAPI")
    inbox_on = "--no-inbox" not in sys.argv
    st = _load_state()
    with httpx.Client(base_url=SERVER, headers={"X-API-Key": os.environ["JARVIS_KEY"]},
                      verify=VERIFY, timeout=30) as client:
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
        next_poll = next_busq = 0.0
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
                    atender_busquedas(client, ns)                       # el chat espera: se revisa cada 2 s
                except httpx.HTTPError:
                    pass
                next_busq = time.monotonic() + 2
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
            time.sleep(0.5)
        del events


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
        except Exception as e:  # noqa: BLE001  (pywintypes.com_error, Outlook cerrado, etc.)
            print(f"conexión con Outlook perdida ({type(e).__name__}); reintento en {espera} s")
            time.sleep(espera)
            espera = min(espera * 2, 300)
        else:
            espera = 10


if __name__ == "__main__":
    main()
