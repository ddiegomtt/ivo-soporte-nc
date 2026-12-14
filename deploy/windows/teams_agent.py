"""Agente Teams del nodo Windows: usa la cuenta M365 YA INICIADA en el PC (Windows WAM / SSO).

Sin cuenta de servicio y sin bot registrado. Cada técnico (Diego, Jean) lo corre en SU PC y conversa
con el asistente en su chat "consigo mismo" de Teams (id 48:notes).

Cómo distingue sus respuestas de lo que escribes tú (ambas salen con tu nombre):
  1. Toda respuesta empieza con el marcador ASSISTANT_TAG (ej. "✦ IVO:").
  2. Guarda los ids de los mensajes que envió y nunca los procesa.
Límites: Teams no notifica mensajes propios (no suena), no hay avatar ni botones; latencia = TEAMS_POLL_SECONDS.

Requisitos (Windows 11): pip install "msal[broker]>=1.31" httpx
Variables: JARVIS_URL, JARVIS_API_KEY (la del técnico), GRAPH_CLIENT_ID, GRAPH_TENANT_ID, ASSISTANT_NAME.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import httpx
import msal
from acceso import cabeceras

GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = ["Chat.ReadWrite", "ChatMessage.Send", "User.Read"]
SELF_CHAT = "48:notes"
NAME = os.getenv("ASSISTANT_NAME", "IVO")
TAG = f"✦ {NAME}:"
API = os.getenv("JARVIS_URL", "https://ivo.lan")
API_KEY = os.environ["JARVIS_API_KEY"]
VERIFY = os.getenv("JARVIS_CA", True)
STATE = Path(os.getenv("LOCALAPPDATA", ".")) / "IVO" / "teams_state.json"
POLL = int(os.getenv("TEAMS_POLL_SECONDS", "10"))

VERBOS = {"asignar": "asignacion", "cambiar": "cambio", "prestar": "prestamo", "devolver": "devolucion"}


def token() -> str:
    app = msal.PublicClientApplication(
        os.environ["GRAPH_CLIENT_ID"],
        authority=f"https://login.microsoftonline.com/{os.environ['GRAPH_TENANT_ID']}",
        enable_broker_on_windows=True,           # usa la cuenta de Windows (WAM): sin contraseña ni device code
    )
    accts = app.get_accounts()
    res = app.acquire_token_silent(SCOPES, account=accts[0]) if accts else None
    if not res:  # primera vez: WAM muestra el selector con la cuenta ya iniciada en Windows
        res = app.acquire_token_interactive(SCOPES, parent_window_handle=app.CONSOLE_WINDOW_HANDLE)
    if "access_token" not in res:
        raise RuntimeError(res.get("error_description", "sin token"))
    return res["access_token"]


def load_state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {"since": None, "sent": []}


def save_state(s: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    s["sent"] = s["sent"][-500:]
    STATE.write_text(json.dumps(s))


def plain(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "").replace("&nbsp;", " ")).strip()


def say(g: httpx.Client, st: dict, text: str) -> None:
    r = g.post(f"{GRAPH}/chats/{SELF_CHAT}/messages",
               json={"body": {"contentType": "text", "content": f"{TAG} {text}"}})
    if r.status_code < 300:
        st["sent"].append(r.json()["id"])


def images(g: httpx.Client, msg: dict) -> list[bytes]:
    out = []
    for hid in re.findall(r'/hostedContents/([^/"]+)/\$value', msg["body"].get("content", "")):
        r = g.get(f"{GRAPH}/chats/{SELF_CHAT}/messages/{msg['id']}/hostedContents/{hid}/$value")
        if r.status_code == 200:
            out.append(r.content)
    return out


def fmt(s: dict) -> str:
    if s["estado"] == "needs_clarification":
        q = " ".join(f"• {x}" for x in s["propuesta"]["preguntas"])
        return f"Solicitud {s['id']} necesita aclaración. {s['resumen']} {q}"
    return f"Solicitud {s['id']} lista para aprobar. {s['resumen']} Responde: aprobar {s['id']} {s['payload_hash'][:8]}"


def handle(g: httpx.Client, core: httpx.Client, st: dict, msg: dict) -> None:
    text = plain(msg["body"].get("content", ""))
    if text.startswith(TAG) or msg["id"] in st["sent"]:
        return                                            # es una respuesta del asistente
    low = text.lower()
    if m := re.match(r"(aprobar|rechazar)\s+(\w+)\s+([0-9a-f]{8})\s*(.*)", low):
        r = core.post(f"/v1/solicitudes/{m[2]}/decision",
                      json={"aprobar": m[1] == "aprobar", "hash_prefix": m[3], "motivo": m[4]})
        j = r.json()
        return say(g, st, f"Hecho: {', '.join(j.get('encoladas', [])) or j.get('estado')}." if r.is_success
                   else f"No se pudo: {j.get('detail')}")
    if low.startswith(("buscar ", "¿dónde", "donde")):
        q = text.split(" ", 1)[1] if " " in text else text
        rows = core.get("/v1/equipos", params={"q": q}).json()[:5]
        return say(g, st, " | ".join(f"{r['af']} {r['serie']} {r['modelo']} → {r['colaborador'] or r['estado']}" for r in rows)
                   or "Sin coincidencias.")
    verbo = next((v for v in VERBOS if low.startswith(v)), None)
    imgs = images(g, msg)
    if not verbo and not imgs:
        return say(g, st, "Puedo: asignar/cambiar/prestar/devolver (con foto o COM/serie), buscar <texto>, "
                          "aprobar <id> <hash>. Envíame una foto de la etiqueta para leerla.")
    if not verbo:  # solo foto: lectura
        j = core.post("/v1/ocr", files={"imagen": ("img.jpg", imgs[0])}).json()
        ids = ", ".join(f"{i['value']} ({i['kind']}, {i['confidence']:.2f})" for i in j["ids"]) or "nada legible"
        return say(g, st, f"Leí: {ids}. {' '.join(j['warnings'])}")
    resto = text[len(verbo):].strip()
    em = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", resto)
    dest = em.group(0) if em else re.sub(r"^(a|para)\s+", "", resto.split(",")[0], flags=re.I)
    files = {"imagen": ("img.jpg", imgs[0])} if imgs else None
    r = core.post("/v1/solicitudes", data={"accion": VERBOS[verbo], "canal": "teams", "texto": resto,
                                           "destinatario": dest}, files=files)
    say(g, st, fmt(r.json()) if r.is_success else f"No se pudo: {r.text[:200]}")


def main() -> None:
    st = load_state()
    core = httpx.Client(base_url=API, headers=cabeceras(API_KEY), verify=VERIFY, timeout=120)
    if st["since"] is None:  # primer arranque: no procesar el historial del chat
        st["since"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        save_state(st)
    while True:
        try:
            with httpx.Client(headers={"Authorization": f"Bearer {token()}"}, timeout=30) as g:
                params = {"$top": 20, "$orderby": "lastModifiedDateTime desc"}
                if st["since"]:
                    params["$filter"] = f"lastModifiedDateTime gt {st['since']}"
                msgs = g.get(f"{GRAPH}/chats/{SELF_CHAT}/messages", params=params).json().get("value", [])
                for msg in sorted(msgs, key=lambda x: x["lastModifiedDateTime"]):
                    if msg.get("messageType") == "message" and not msg.get("deletedDateTime"):
                        handle(g, core, st, msg)
                if msgs:
                    st["since"] = max(x["lastModifiedDateTime"] for x in msgs)
                save_state(st)
        except Exception as e:  # noqa: BLE001
            print("ciclo falló:", type(e).__name__)
        time.sleep(POLL)


if __name__ == "__main__":
    main()
