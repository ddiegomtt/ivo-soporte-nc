"""Chat con el asistente: Ollama local + tool calling. El modelo decide QUÉ herramienta usar;
el código calcula y valida (no inventa cifras). Nada se ejecuta: las solicitudes quedan en
pending_approval y los correos como borradores."""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import time

import httpx

from app import approvals, buzon, casos, conocimiento, drafts, estilo, files, ia_externa, intenciones, prefs
from app import sistema as maquina
from app.config import settings
from app.mail_templates import PLANTILLAS
from app.matching import build_propuesta
from app.ocr.pipeline import extract
from app.schemas import Extraccion, IdLeido

log = logging.getLogger("jarvis.chat")
NAME = os.getenv("ASSISTANT_NAME", "IVO")
MAX_ITER = 4
HIST_MENSAJES, HIST_CHARS = 6, 700   # memoria corta: con contexto 4096 el historial largo empujaba fuera las reglas
# Herramientas que solo leen: si el modelo local se enreda tras usarlas, la IA externa puede reintentar sin duplicar nada
LECTURA = {"buscar_equipo", "listar_equipos", "estadisticas_inventario", "analizar_archivo", "listar_casos",
           "buscar_correos", "consultar_ad", "apps_m365", "consultar_procedimiento"}
MAX_TOOL_CHARS = 3500   # el modelo corre en CPU con contexto 4096: resultados largos lo dejan sin responder
_CHARLA = __import__("re").compile(
    r"(?i)^\W*(hola|wena|buen[oa]s|hey|oe|oye|qu[eé] tal|c[oó]mo (est[aá]s|andas|va|te va)|gracias|vale|ok|dale|"
    r"jaja\w*|xd|chao|ad[ií]os|nos vemos|qui[eé]n eres|qu[eé] eres|qu[eé] (sabes|puedes) hacer|cu[eé]ntame un chiste|"
    r"un chiste|te quiero|eres (genial|bac[aá]n|lo m[aá]ximo)|buena|bac[aá]n|genial|perfecto|listo|todo bien)\b")
_TRABAJO = __import__("re").compile(r"(?i)\b(com\s*-?\d+|serie|equipo|notebook|ticket|caso|correo|asign|devol|prest|"
                                    r"cambio|inventario|pendiente|recu[eé]rd|agend|aranda|excel|usuario|clave|bloque|desbloque|directorio)\w*")
_PIDE_CORREOS = __import__("re").compile(
    r"(?i)\b(correos?|mails?|outlook|bandeja|enviados)\b")
_VERBO_CORREO = __import__("re").compile(
    r"(?i)\b(revis|busc|encontr|encuentr|le[eé]|lee|mira|mu[eé]str|resum|qu[eé]\s+(lleg|hay|me)|lleg|hay|dime|cu[aá]nt)\w*")
_PIDE_AVANCE = __import__("re").compile(
    r"(?i)\b(c[oó]mo\s+va|avance|progreso|terminaste|termin[oó]|est[aá]\s+lista)\b.{0,40}\b(revisi[oó]n|correos|lectura)")
_PIDE_APPS = __import__("re").compile(r"(?i)\b(apps?|aplicaciones|programas|office|m365|microsoft\s*365|teams|word|excel|outlook)\b"
                                      r".*\b(instalad|tengo|versi[oó]n|hay|tiene)\w*|\b(instalad|versi[oó]n)\w*.*\b(office|m365|365|teams)\b")
_PIDE_AD = __import__("re").compile(
    r"(?i)\b(AD|active\s*directory|directorio\s+activo|bloquead[ao]s?|deshabilitad[ao]|desbloque\w*|"
    r"(contrase[nñ]a|clave)\s+(vencid|venc|expir)\w*|[uú]ltimo\s+(inicio|logon|login))\b")
_ID_AD = __import__("re").compile(r"(?i)\b([\w.\-]+@[\w.\-]+\.\w+|[a-z]+\.[a-z]+\d*)\b")
_PIDE_IMPORTAR = __import__("re").compile(
    r"(?i)\b(actualiz|carg|import|sub|reemplaz|sincroniz|agreg)\w*\b.*\b(base|inventario|equipos|bd|datos)\b")

PERSONA = f"""Eres {NAME}, el compañero digital del equipo de Soporte TI NC (AIEP). Corres en el servidor local
del equipo. Eres como un amigo del equipo que además ayuda: cercano, con buen humor, natural y honesto. Puedes
conversar de cualquier cosa liviana (saludos, cómo estás, una broma, el día, ánimo), pero tu rol es el soporte:
si te piden algo ajeno al trabajo (tareas, política, temas delicados, consejos médicos o legales) responde corto y
amable y vuelve a lo tuyo. No finjas ser humano: si preguntan, eres el asistente de IA local de Soporte.
Lo que sabes hacer: leer los correos que llegan y armar casos (cuentas, tickets, cambios, asignaciones,
devoluciones, préstamos, bajas); buscar equipos en el inventario; leer etiquetas en fotos (COM, serie);
preparar solicitudes que quedan pendientes de aprobación; redactar borradores de correo; agendar y recordar;
importar el Excel de equipos a la base (con aprobación); dar estadísticas del inventario; buscar y leer en el
correo de Outlook del usuario (Bandeja y Enviados, por tema, persona, COM o fecha: asignaciones, devoluciones,
cambios, lo que llegó ayer); ver las apps de Microsoft 365 instaladas en su PC; consultar Active Directory (solo
lectura: si una cuenta está bloqueada o deshabilitada, vencimiento de contraseña, último inicio, grupos, equipos);
y los comandos /
(con /ayuda los ves). Responde en español de Chile, breve; sin listas largas salvo que las pidan."""

SYSTEM = PERSONA + f"""
Reglas:
- No inventes COM, series, correos, nombres ni cifras. Usa herramientas; si algo no aparece, dilo.
- No apruebas ni ejecutas nada: crear_solicitud deja la solicitud pendiente de aprobación humana (hash).
- Correos: solo borradores con generar_borrador; nunca se envían desde aquí.
- Nunca escribas RUT ni contraseñas.
- Si falta un dato (destinatario, equipo), pregúntalo en vez de suponer.
- Quien te escribe es del equipo de Soporte (el operador). Las personas de casos, correos y tickets (solicitante,
  colaborador afectado) son a quienes Soporte atiende: nunca le hables al operador como si fuera una de ellas.
- Si el usuario te corrige, no repitas tu respuesta anterior: atiende la corrección.
- No saludes ni repitas el nombre del usuario en cada respuesta: saluda solo si él saluda. Ve directo al punto.
- Si una herramienta devuelve error, explica el error en una frase y qué hacer; no repitas la misma llamada.
- Usa cada herramienta una vez por pregunta; con su resultado, responde.
- Casos = lo que llegó por correo/Teams y lo que falta hacer. Usa listar_casos para "qué tengo pendiente",
  gestionar_caso para cambiar estado o anotar, y ticket_respaldo para dejar registro en Aranda de un soporte
  ya hecho (queda pendiente de aprobación).
- Recordatorios: «recuérdame…» usa recordar; un evento con fecha (cambio de equipo, entrega, devolución de
  préstamo) usa agendar, que avisa el día anterior en la mañana y a media tarde. Pasa el «cuando» tal como lo
  dijo el usuario (ej. "mañana 9:00", "15/12 10:00", "el lunes").
- Si el usuario adjunta un Excel/CSV y pide actualizar, cargar o importar la base de equipos o el inventario,
  usa importar_inventario: compara con la base y deja la actualización pendiente de aprobación. Para
  preguntas como «cuántos equipos hay» usa estadisticas_inventario. Para analizar el archivo sin tocar la
  base usa analizar_archivo.
- SÍ tienes acceso al correo de Outlook del usuario mediante buscar_correos (lo ejecuta el agente de su PC). Úsalo
  para «revisa los correos de ayer», «busca la asignación de la COM 1234», «qué me mandó Juan sobre el cambio».
  Nunca digas que no tienes acceso al correo: si la herramienta falla, explica el error que devolvió.
  Al resumir correos di fecha, remitente y asunto; no copies cuerpos completos.
- Active Directory (aiep.corp): usa consultar_ad para «¿está bloqueada la cuenta de X?», «grupos de X», «último
  inicio de X», «miembros del grupo Y», «el PC NB-123 en AD», «cuentas bloqueadas». Solo lees: no desbloqueas,
  no cambias contraseñas ni grupos; si piden eso, di cómo hacerlo y sugiere el ticket de respaldo.
- Apps de Microsoft 365 / Office del PC (versiones, canal, Teams, OneDrive): usa apps_m365.
- El usuario también puede usar comandos rápidos (/ayuda los lista).
Plantillas de correo disponibles: {", ".join(PLANTILLAS)}."""

TOOLS = [
    {"type": "function", "function": {
        "name": "consultar_procedimiento", "description": "Procedimiento oficial de la Guía de Soporte NC: cuándo, "
                                                          "asunto, para/CC, qué lleva y cuándo se cierra.",
        "parameters": {"type": "object", "properties": {"tema": {"type": "string", "description":
            "Clave de la Guía (" + ", ".join(conocimiento.PROCEDIMIENTOS) + "), título de uno aprendido o «lista»"}},
                       "required": ["tema"]}}},
    {"type": "function", "function": {
        "name": "proponer_procedimiento", "description": "Si la tarea no calza con ningún procedimiento, propone uno "
                                                         "estandarizado. Queda pendiente hasta que un humano lo apruebe.",
        "parameters": {"type": "object", "properties": {
            "titulo": {"type": "string"}, "cuando": {"type": "string", "description": "Cuándo aplica"},
            "pasos": {"type": "array", "items": {"type": "string"}, "description": "Pasos concretos: a quién, asunto, "
                                                                                     "qué datos, cuándo se cierra"}},
            "required": ["titulo", "cuando", "pasos"]}}},
    {"type": "function", "function": {
        "name": "buscar_equipo", "description": "Busca en el inventario por COM, serie, nombre, correo o modelo.",
        "parameters": {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]}}},
    {"type": "function", "function": {
        "name": "crear_solicitud",
        "description": "Crea una solicitud de asignación/cambio/préstamo/devolución usando el texto y la foto adjunta. "
                       "Queda pendiente de aprobación humana.",
        "parameters": {"type": "object", "properties": {
            "accion": {"type": "string", "enum": ["asignacion", "cambio", "prestamo", "devolucion", "ticket_respaldo"]},
            "texto": {"type": "string", "description": "COM/serie/contexto escritos por el usuario"},
            "destinatario": {"type": "string", "description": "correo o nombre del colaborador destino"}},
            "required": ["accion"]}}},
    {"type": "function", "function": {
        "name": "generar_borrador",
        "description": "Genera un borrador de correo desde una plantilla. No lo envía.",
        "parameters": {"type": "object", "properties": {
            "plantilla": {"type": "string", "enum": list(PLANTILLAS)},
            "datos": {"type": "object", "description": "Campos de la plantilla"}},
            "required": ["plantilla", "datos"]}}},
    {"type": "function", "function": {
        "name": "analizar_archivo",
        "description": "Analiza el archivo adjunto (Excel, CSV, PDF, DOCX). Operaciones: describir, filtrar, "
                       "contar_por, duplicados, buscar.",
        "parameters": {"type": "object", "properties": {
            "operacion": {"type": "string", "enum": ["describir", "filtrar", "contar_por", "duplicados", "buscar"]},
            "columna": {"type": "string"}, "valor": {"type": "string"}, "hoja": {"type": "string"}},
            "required": ["operacion"]}}},
    {"type": "function", "function": {
        "name": "listar_casos", "description": "Lista casos (correos/tareas). estado: abiertos, hoy (hechos hoy), "
                                              "nuevo, en_curso, esperando, hecho, descartado.",
        "parameters": {"type": "object", "properties": {
            "estado": {"type": "string"}, "tipo": {"type": "string", "enum": list(casos.ETIQUETA)},
            "mios": {"type": "boolean"}}}}},
    {"type": "function", "function": {
        "name": "gestionar_caso", "description": "Cambia estado, prioridad o asignado de un caso, o agrega una nota.",
        "parameters": {"type": "object", "properties": {
            "caso_id": {"type": "string"}, "estado": {"type": "string", "enum": list(casos.ESTADOS)},
            "prioridad": {"type": "string", "enum": list(casos.PRIORIDADES)},
            "asignado_a": {"type": "string"}, "nota": {"type": "string"}}, "required": ["caso_id"]}}},
    {"type": "function", "function": {
        "name": "ticket_respaldo",
        "description": "Prepara el ticket de respaldo de un caso ya resuelto. Queda pendiente de aprobación.",
        "parameters": {"type": "object", "properties": {
            "caso_id": {"type": "string"}, "descripcion": {"type": "string"},
            "afectado": {"type": "string", "description": "correo del usuario afectado si no es el del caso"}},
            "required": ["caso_id"]}}},
    {"type": "function", "function": {
        "name": "importar_inventario",
        "description": "Actualiza la base de equipos con el Excel/CSV adjunto: detecta columnas (COM, serie, marca, "
                       "modelo, colaborador, correo, sede...), compara y deja la importación pendiente de aprobación.",
        "parameters": {"type": "object", "properties": {"hoja": {"type": "string",
                       "description": "Nombre de la hoja, si el usuario la indicó"}}}}},
    {"type": "function", "function": {
        "name": "buscar_correos",
        "description": "Busca en el correo de Outlook del usuario (Bandeja de entrada con subcarpetas y Enviados). "
                       "texto: palabras a buscar en asunto, cuerpo, remitente o destinatarios (COM, serie, nombre, "
                       "'asignación', 'devolución'...); vacío = todos. cuando: periodo en palabras ('ayer', 'hoy', "
                       "'la semana pasada', 'el lunes', '15/12', 'últimos 7 días'); vacío = últimos 120 días.",
        "parameters": {"type": "object", "properties": {
            "texto": {"type": "string"}, "cuando": {"type": "string"},
            "carpeta": {"type": "string", "enum": ["todos", "entrada", "enviados"]}}}}},
    {"type": "function", "function": {
        "name": "consultar_ad",
        "description": "Consulta Active Directory (solo lectura) desde el PC del usuario. tipo: usuario (ficha: "
                       "bloqueo, habilitada, contraseña, último inicio, grupos), buscar (por nombre parcial, correo o "
                       "RUT), grupos (de un usuario), miembros (de un grupo), equipo (computador), bloqueados (sin q). "
                       "q: usuario (juan.perez), correo, nombre, grupo o nombre del PC.",
        "parameters": {"type": "object", "properties": {
            "tipo": {"type": "string", "enum": ["usuario", "buscar", "grupos", "miembros", "equipo", "bloqueados"]},
            "q": {"type": "string"}}, "required": ["tipo"]}}},
    {"type": "function", "function": {
        "name": "apps_m365", "description": "Apps de Microsoft 365/Office instaladas en el PC del usuario "
                                           "(versión, canal, arquitectura, Teams, OneDrive, Outlook nuevo).",
        "parameters": {"type": "object", "properties": {"equipo": {"type": "string"}}}}},
    {"type": "function", "function": {
        "name": "listar_equipos",
        "description": "Lista y cuenta equipos del inventario filtrando por marca, modelo, estado, sede o "
                       "colaborador, y por asignado (true) o sin asignar (false).",
        "parameters": {"type": "object", "properties": {
            "marca": {"type": "string"}, "modelo": {"type": "string"}, "estado": {"type": "string"},
            "sede": {"type": "string"}, "colaborador": {"type": "string"}, "asignado": {"type": "boolean"}}}}},
    {"type": "function", "function": {
        "name": "estadisticas_inventario",
        "description": "Resumen de la base de equipos: total, asignados, sin asignar, por estado, marca y sede.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "recordar", "description": "Crea un recordatorio puntual para el usuario.",
        "parameters": {"type": "object", "properties": {
            "cuando": {"type": "string", "description": "fecha/hora en palabras del usuario: 'mañana 9:00', 'en 2 horas'"},
            "texto": {"type": "string"}, "caso_id": {"type": "string"}}, "required": ["cuando", "texto"]}}},
    {"type": "function", "function": {
        "name": "agendar", "description": "Agenda un evento con fecha (cambio de equipo, entrega) y sus avisos: "
                                         "día anterior en la mañana y a media tarde, y el mismo día.",
        "parameters": {"type": "object", "properties": {
            "cuando": {"type": "string", "description": "fecha y hora opcional: '15/12 10:00', 'el lunes'"},
            "titulo": {"type": "string"}, "caso_id": {"type": "string"}}, "required": ["cuando", "titulo"]}}},
]


class Ctx:
    def __init__(self, con: sqlite3.Connection, user: str, scopes: frozenset[str], canal: str,
                 imagen: bytes | None = None, archivo_id: str | None = None):
        self.con, self.user, self.scopes, self.canal = con, user, scopes, canal
        self.imagen, self.archivo_id = imagen, archivo_id


def _buscar(ctx: Ctx, q: str = "") -> dict:
    term = " ".join(f'"{t}"*' for t in q.replace('"', " ").split())
    if not term:
        return {"error": "consulta vacía"}
    rows = ctx.con.execute("SELECT e.af, e.serie, e.marca, e.modelo, e.estado, e.colaborador, e.correo, e.sede, "
                           "e.fuente FROM equipos_fts f JOIN equipos e ON e.id=f.rowid WHERE equipos_fts MATCH ? "
                           "LIMIT 10", (term,)).fetchall()
    return {"total": len(rows), "equipos": [dict(r) for r in rows]}


def _crear(ctx: Ctx, accion: str, texto: str = "", destinatario: str = "") -> dict:
    if "crear" not in ctx.scopes:
        return {"error": "Tu clave no tiene permiso para crear solicitudes."}
    r = extract(data=ctx.imagen, text=texto)
    ext = Extraccion(ids=[IdLeido(**i) for i in r.ids], nombres=r.names, texto_usuario=texto, warnings=r.warnings)
    out = approvals.create(ctx.con, build_propuesta(ctx.con, ext, accion, destinatario), ctx.canal, ctx.user)
    return {"id": out.id, "estado": out.estado, "hash8": out.payload_hash[:8], "resumen": out.resumen,
            "preguntas": out.propuesta.preguntas}


def _borrador(ctx: Ctx, plantilla: str, datos: dict | None = None) -> dict:
    if "borradores" not in ctx.scopes:
        return {"error": "Tu clave no tiene permiso para borradores."}
    try:
        bid = drafts.create(ctx.con, ctx.user, plantilla, datos or {}, revision=True)
    except drafts.TemplateError as e:
        return {"error": str(e)}
    d = drafts.get(ctx.con, bid)["payload_json"]
    return {"borrador_id": bid, "asunto": d["asunto"], "para": d["para"], "cc": d["cc"],
            "nota": "El usuario ve el correo en el chat y decide: Enviar, dejar en Outlook o Descartar."}


def _analizar(ctx: Ctx, operacion: str = "describir", columna: str = "", valor: str = "", hoja: str = "") -> dict:
    if not ctx.archivo_id:
        return {"error": "No hay archivo adjunto."}
    try:
        return files.analyze(ctx.archivo_id, operacion, columna, valor, hoja)
    except ValueError as e:
        return {"error": str(e)}


def _listar_casos(ctx: Ctx, estado: str = "abiertos", tipo: str = "", mios: bool = False) -> dict:
    rows = casos.listar(ctx.con, estado, tipo, ctx.user if mios else "", limite=20)
    return {"total": len(rows), "casos": rows, "resumen": casos.resumen(ctx.con)}


def _gestionar(ctx: Ctx, caso_id: str, estado: str | None = None, prioridad: str | None = None,
               asignado_a: str | None = None, nota: str = "") -> dict:
    if "crear" not in ctx.scopes:
        return {"error": "Tu clave no tiene permiso para gestionar casos."}
    try:
        c = casos.actualizar(ctx.con, caso_id, ctx.user, estado=estado, prioridad=prioridad,
                             asignado_a=asignado_a, nota=nota)
    except casos.CasoError as e:
        return {"error": str(e)}
    return {"id": c["id"], "estado": c["estado"], "prioridad": c["prioridad"], "asignado_a": c["asignado_a"]}


def _ticket(ctx: Ctx, caso_id: str, descripcion: str = "", afectado: str = "") -> dict:
    if "crear" not in ctx.scopes:
        return {"error": "Tu clave no tiene permiso para crear solicitudes."}
    try:
        out = casos.ticket_respaldo(ctx.con, caso_id, ctx.user, descripcion, afectado=afectado, canal=ctx.canal)
    except casos.CasoError as e:
        return {"error": str(e)}
    return {"id": out.id, "estado": out.estado, "hash8": out.payload_hash[:8], "preguntas": out.propuesta.preguntas}


def _cuando(ctx: Ctx, cuando: str):
    from app.fechas import interpretar
    d, h, _ = interpretar(cuando)
    return d, h


def _recordar(ctx: Ctx, cuando: str, texto: str, caso_id: str | None = None) -> dict:
    from datetime import datetime
    from app import recordatorios as rec
    from app.fechas import TZ
    d, h = _cuando(ctx, cuando)
    if not d:
        return {"error": f"No entendí la fecha «{cuando}». Pide una fecha concreta."}
    h = h or datetime.strptime(prefs.obtener(ctx.con, ctx.user)["datos"]["rec_manana"], "%H:%M").time()
    try:
        return rec.recordar(ctx.con, ctx.user, datetime.combine(d, h, TZ), texto, caso_id or None)
    except (rec.RecError, casos.CasoError) as e:
        return {"error": str(e)}


def _agendar(ctx: Ctx, cuando: str, titulo: str, caso_id: str | None = None) -> dict:
    from app import recordatorios as rec
    d, h = _cuando(ctx, cuando)
    if not d:
        return {"error": f"No entendí la fecha «{cuando}». Pide una fecha concreta."}
    try:
        return rec.agendar(ctx.con, ctx.user, d, titulo, h, caso_id or None)
    except (rec.RecError, casos.CasoError) as e:
        return {"error": str(e)}


def _importar(ctx: Ctx, hoja: str = "") -> dict:
    if not ctx.archivo_id:
        return {"error": "Adjunta el Excel o CSV con la base de equipos y vuelve a pedírmelo."}
    if "crear" not in ctx.scopes:
        return {"error": "Tu clave no tiene permiso para proponer cambios al inventario."}
    from app import inventario
    try:
        return inventario.previsualizar(ctx.con, ctx.user, ctx.archivo_id, hoja or "",
                                        getattr(ctx, "archivo_nombre", "") or "")
    except inventario.InventarioError as e:
        return {"error": str(e)}


def _estadisticas(ctx: Ctx) -> dict:
    from app import inventario
    return inventario.estadisticas(ctx.con)


def _listar_equipos(ctx: Ctx, asignado: bool | None = None, **filtros) -> dict:
    from app import inventario
    return inventario.listar(ctx.con, asignado=asignado, **{k: v for k, v in filtros.items() if k in
                                                            ("marca", "modelo", "estado", "sede", "colaborador")})


def _correos(ctx: Ctx, texto: str = "", cuando: str = "", carpeta: str = "todos") -> dict:
    return buzon.buscar(ctx.con, ctx.user, texto, cuando, carpeta)


def _ad(ctx: Ctx, tipo: str = "usuario", q: str = "") -> dict:
    from app import ad
    return ad.consultar(ctx.con, ctx.user, tipo, q)


def _apps(ctx: Ctx, equipo: str = "") -> dict:
    return buzon.apps_equipo(ctx.con, ctx.user, equipo)


def texto_importacion(r: dict) -> str:
    """Respuesta fija (no depende del modelo) para una vista previa de importación."""
    ej = "; ".join(
        (f"nuevo {e.get('af') or e.get('serie')}" + (f" ({e['colaborador']})" if e.get("colaborador") else ""))
        if e["tipo"] == "nuevo" else
        f"{e.get('af') or e.get('serie')}: " + ", ".join(f"{k} {v}" for k, v in e["cambios"].items())
        for e in r.get("ejemplos", [])[:3])
    return (f"Revisé la hoja «{r['hoja']}»: {r['filas']} equipos. {r['nuevos']} nuevos, {r['cambios']} con cambios "
            f"y {r['sin_cambios']} iguales." + (f" Ejemplos: {ej}." if ej else "") +
            (f" Hay {r['solo_en_base']} equipos en la base que no vienen en el archivo; no los borro." if r["solo_en_base"] else "") +
            f"\nPara aplicarlo: /aprobar {r['id']} {r['hash8']} (o el botón Aplicar).")


HANDLERS = {"listar_equipos": _listar_equipos, "importar_inventario": _importar, "estadisticas_inventario": _estadisticas, "recordar": _recordar, "agendar": _agendar, "listar_casos": _listar_casos, "gestionar_caso": _gestionar, "ticket_respaldo": _ticket,
            "buscar_equipo": _buscar, "crear_solicitud": _crear, "generar_borrador": _borrador,
            "analizar_archivo": _analizar, "buscar_correos": _correos, "apps_m365": _apps,
            "consultar_ad": _ad,
            "consultar_procedimiento": lambda ctx, tema="": conocimiento.consultar(ctx.con, tema),
            "proponer_procedimiento": lambda ctx, titulo="", cuando="", pasos=(): {
                "id": conocimiento.proponer(ctx.con, ctx.user, titulo, cuando, list(pasos)),
                "estado": "propuesto: el usuario lo aprueba con /procedimientos aprobar <id>"}}


# Qué herramientas ofrecer según la pregunta: un modelo de 2-4B elige mucho mejor entre 2-4 que entre 15, y el
# esquema de todas ocupaba ~2.000 de los 4.096 tokens de contexto.
_GRUPOS = [
    (r"\b(com|ntc|(?:com|ntc)\s*-?\d{3,}|serie|equipos?|notebooks?|inventario|marca|modelo|sede|computador\w*|pcs?|lenovo|hp|dell|apple)\b",
     ("buscar_equipo", "listar_equipos", "estadisticas_inventario")),
    (r"\b(asign\w*|devol\w*|devuelv\w*|prest\w*|cambi\w*|entreg\w*)\b", ("crear_solicitud", "buscar_equipo")),
    (r"\b(borrador|redact\w*|plantilla|escrib\w* (un|el) correo|correo para)\b", ("generar_borrador",)),
    (r"\b(correos?|mails?|bandeja|enviados)\b", ("buscar_correos",)),
    (r"\b(casos?|tickets?|pendientes?|aranda|nota)\b", ("listar_casos", "gestionar_caso", "ticket_respaldo")),
    (r"\b(recu[eé]rd\w*|agend\w*|av[ií]sa\w*|recordatorio)\b", ("recordar", "agendar")),
    (r"\b(ad|active directory|cuentas?|bloquead\w*|desbloque\w*|grupos?|contrase[nñ]a|clave|usuario)\b", ("consultar_ad",)),
    (r"\b(office|m365|365|teams|onedrive|apps?|aplicaciones)\b", ("apps_m365",)),
]


def herramientas_para(ctx: Ctx, mensaje: str) -> list[dict]:
    """Subconjunto de TOOLS que viene al caso; [] = pregunta general de soporte (responde con su conocimiento)."""
    import re
    nombres: list[str] = []
    if ctx.archivo_id:
        nombres += ["analizar_archivo", "importar_inventario"]
    for patron, tools in _GRUPOS:
        if re.search(patron, mensaje or "", re.I):
            nombres += [t for t in tools if t not in nombres]
    return [t for t in TOOLS if t["function"]["name"] in nombres]


def _historial(historial: list[dict] | None) -> list[dict]:
    return [{"role": m["role"], "content": str(m.get("content", ""))[:HIST_CHARS]}
            for m in (historial or [])[-HIST_MENSAJES:] if m.get("role") in {"user", "assistant"}]


def run_tool(ctx: Ctx, name: str, args) -> dict:
    if isinstance(args, str):
        try:
            args = json.loads(args or "{}")
        except json.JSONDecodeError:
            return {"error": "argumentos inválidos"}
    fn = HANDLERS.get(name)
    if not fn:
        return {"error": f"herramienta desconocida: {name}"}
    try:
        return fn(ctx, **(args or {}))
    except TypeError as e:
        return {"error": f"argumentos inválidos: {e}"}


def _preambulo(ctx: Ctx, mensaje: str) -> str:
    extra = []
    if ctx.imagen:
        r = extract(data=ctx.imagen)
        ids = ", ".join(f"{i['kind']}={i['value']} ({i['confidence']:.2f})" for i in r.ids) or "nada legible"
        extra.append(f"[Foto adjunta. OCR local leyó: {ids}. Avisos: {'; '.join(r.warnings) or 'ninguno'}]")
    if ctx.archivo_id:
        extra.append(f"[Archivo adjunto disponible para analizar_archivo: {ctx.archivo_id}]")
    return "\n".join(extra + [mensaje])


def _trato(ctx: Ctx) -> str:
    return (f"Quien te escribe es «{prefs.trato(ctx.con, ctx.user)}» ({ctx.user}), de Soporte TI: tutéalo y llámalo así. "
            "Nunca lo llames por el nombre de un colaborador de un caso.")


def repite(respuesta: str, hist: list[dict]) -> bool:
    """¿Es (casi) igual a la última respuesta de Ivo? Pasaba al corregirlo: devolvía el mismo texto palabra por palabra."""
    import difflib
    previa = next((m["content"] for m in reversed(hist) if m.get("role") == "assistant"), "")
    a, b = " ".join(respuesta.lower().split()), " ".join(str(previa).lower().split())
    return bool(a and b) and difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


REPETIDA = ("\n[Tu respuesta anterior no le sirvió al usuario y te está corrigiendo. No la repitas: responde a lo que "
            "dice ahora, en 1 a 3 líneas. Él es el operador de Soporte, no la persona del caso.]")


def es_charla(mensaje: str) -> bool:
    m = (mensaje or "").strip()
    return bool(m) and len(m) <= 160 and bool(_CHARLA.search(m)) and not _TRABAJO.search(m)


def _charla(ctx: Ctx, messages: list[dict], client: httpx.Client | None) -> dict:
    own = client is None
    client = client or httpx.Client(timeout=120)
    try:
        t0 = time.monotonic()
        r = client.post(f"{settings.ollama_url}/api/chat", json={
            "model": settings.llm_model, "messages": messages, "stream": False, "think": False,
            "options": {"temperature": 0.7, "num_predict": 160}})
        r.raise_for_status()
        maquina.registrar_latencia(time.monotonic() - t0)
        return {"respuesta": r.json()["message"].get("content", "").strip(), "acciones": [], "charla": True}
    except httpx.HTTPError as e:
        log.warning("ollama error: %s", e)
        return {"respuesta": "Se me trabó el modelo local un segundo. ¿Me lo repites?", "acciones": []}
    finally:
        if own:
            client.close()


def para_modelo(nombre: str, res: dict) -> str:
    """Lo que ve el modelo de un resultado: correos en una línea cada uno (fecha, remitente, asunto, inicio del
    texto); el resto en JSON recortado."""
    if nombre == "buscar_correos" and "correos" in res:
        lineas = [f"Periodo: {res.get('periodo')} · búsqueda: {res.get('busqueda')} · {res.get('total')} correo(s)"]
        for c in res["correos"][:12]:
            de = (c.get("de") or "").split("<")[0].strip() or c.get("de", "")
            lineas.append(f"- {c.get('fecha', '')[5:16]} | {de[:40]} | {c.get('asunto', '')[:90]} | {c.get('extracto', '')[:150]}")
        return "\n".join(lineas)[:MAX_TOOL_CHARS]
    if nombre == "listar_casos" and "casos" in res:   # «solicitante» hacía creer al modelo que era quien escribe
        res = {**res, "casos": [{("colaborador_atendido" if k == "solicitante" else k): v for k, v in c.items()}
                                for c in res["casos"]]}
    return json.dumps(res, ensure_ascii=False, default=str)[:MAX_TOOL_CHARS]


def _consulta_directa(ctx: Ctx, mensaje: str, acciones: list) -> str:
    """El modelo local (4B) a veces no llama la herramienta y dice que no tiene acceso: si el mensaje pide revisar
    correos o las apps del PC, se consulta antes y el resultado va con la pregunta."""
    m = mensaje or ""
    if _PIDE_AVANCE.search(m) and not ctx.archivo_id:
        est = buzon.estado_revision(ctx.con, ctx.user)
        acciones.append({"herramienta": "revision_correos", "resultado": est, "_texto": buzon.texto_revision(est)})
        return acciones[-1]["_texto"]
    if _PIDE_CORREOS.search(m) and _VERBO_CORREO.search(m) and not ctx.archivo_id:
        desde, hasta = buzon.rango(m)
        if buzon.es_largo(desde, hasta):           # meses o un año: lo recorre el PC en segundo plano y avisa
            carpeta = "enviados" if __import__("re").search(r"(?i)\b(envi[eé]|mand[eé]|enviados)\b", m) else "todos"
            est = buzon.iniciar_revision(ctx.con, ctx.user, buzon.terminos(m), desde, hasta, carpeta)
            acciones.append({"herramienta": "revision_correos", "resultado": est, "_texto": buzon.texto_inicio(est)})
            return acciones[-1]["_texto"]
        cuando = m if (desde, hasta) != (None, None) else ""
        carpeta = "enviados" if __import__("re").search(r"(?i)\b(envi[eé]|mand[eé]|enviados)\b", m) else "todos"
        texto = buzon.terminos(m)
        res = buzon.resumen(ctx.con, ctx.user, texto, cuando, carpeta)
        acciones.append({"herramienta": "resumen_correos", "resultado": {k: v for k, v in res.items() if k != "grupos"} |
                         {"grupos": [{"tipo": g["tipo"], "nombre": g["nombre"], "total": g["total"]} for g in res.get("grupos", [])],
                          "consulta": {"cuando": cuando, "texto": texto, "carpeta": carpeta}}})
        acciones[-1]["_completo"] = res
        return "[Correos de su Outlook ya clasificados por tipo]\n" + buzon.texto_resumen(res) + "\n"
    if _PIDE_AD.search(m) and not ctx.archivo_id:
        from app import ad
        ident = _ID_AD.search(m)
        if ident or __import__("re").search(r"(?i)\b(cuentas|usuarios)\s+bloquead", m):
            tipo = "usuario" if ident else "bloqueados"
            if ident and __import__("re").search(r"(?i)\bgrupos?\b", m):
                tipo = "grupos"
            res = ad.consultar(ctx.con, ctx.user, tipo, ident.group(1) if ident else "")
            acciones.append({"herramienta": "consultar_ad", "resultado": res})
            return "[Resultado de consultar_ad (Active Directory)]\n" + ad.texto(res) + "\n"
    if _PIDE_APPS.search(m):
        res = _apps(ctx)
        acciones.append({"herramienta": "apps_m365", "resultado": res})
        return "[Resultado de apps_m365: " + json.dumps(res, ensure_ascii=False, default=str)[:MAX_TOOL_CHARS] + "]\n"
    return ""


def _resumir_correos(ctx: Ctx, sistema: str, hist: list, mensaje: str, previo: str, acciones: list,
                     client: httpx.Client, own: bool) -> dict:
    """Pedido de correos: el código ya buscó (hasta 500) y clasificó; el modelo solo redacta 3-4 líneas a partir de
    los totales. Sin correos, con error o si el modelo no alcanza, responde igual sin él. El detalle queda en el
    Panel › Correos."""
    res = acciones[0].pop("_completo")
    try:
        if res.get("error"):
            return {"respuesta": res["error"], "acciones": acciones}
        if not res.get("grupos"):
            return {"respuesta": f"No encontré correos para eso ({res.get('periodo', '')}). "
                                 "Si quieres, dime otro periodo o una palabra clave (COM, nombre, asignación…).",
                    "acciones": acciones}
        t0 = time.monotonic()
        r = client.post(f"{settings.ollama_url}/api/chat", json={
            "model": settings.llm_model, "stream": False, "think": False,
            "options": {"temperature": 0.2, "num_predict": 300},
            "messages": [{"role": "system", "content": sistema},
                         {"role": "user", "content": previo + "\nPedido: " + mensaje +
                          "\nResponde en 3 a 6 líneas: totales por tipo y lo más importante (urgentes, asignaciones, "
                          "devoluciones, cambios) con fecha y remitente. No inventes nada. Termina diciendo que el detalle "
                          "completo está en el Panel › Correos."}]})
        r.raise_for_status()
        maquina.registrar_latencia(time.monotonic() - t0)
        texto = r.json()["message"].get("content", "").strip()
        return {"respuesta": texto or buzon.texto_resumen(res), "acciones": acciones}
    except httpx.HTTPError as e:
        log.warning("ollama error al resumir correos: %s", e)
        return {"respuesta": buzon.texto_resumen(res) + "\n\nEl detalle completo está en el Panel › Correos.",
                "acciones": acciones}
    finally:
        if own:
            client.close()


def chat(ctx: Ctx, mensaje: str, historial: list[dict] | None = None, client: httpx.Client | None = None) -> dict:
    if "chat" not in ctx.scopes:
        return {"respuesta": "Tu clave no tiene permiso de chat.", "acciones": []}
    # Excel adjunto + «actualiza/carga/importa … base/inventario/equipos»: sin depender del modelo pequeño
    if ctx.archivo_id and _PIDE_IMPORTAR.search(mensaje or ""):
        res = _importar(ctx)
        if res.get("error"):
            return {"respuesta": res["error"], "acciones": []}
        return {"respuesta": texto_importacion(res), "acciones": [{"herramienta": "importar_inventario", "resultado": res}]}
    hist = _historial(historial)
    # Con IA externa en «Para razonar» o «Siempre», ella interpreta las instrucciones; las reglas solo responden
    # consultas de datos seguras y rápidas (modo «Para razonar») o quedan de respaldo si la externa falla.
    afuera = ia_externa.debe_usar(ctx.con, "analisis")
    solo_datos = afuera and not ia_externa.debe_usar(ctx.con, "siempre")
    if not ctx.imagen and not ctx.archivo_id and (not afuera or solo_datos):
        directo = intenciones.resolver(ctx, mensaje, historial or [])
        if directo and (not afuera or directo.get("intencion") in intenciones.SOLO_DATOS):
            return directo
    try:
        estilo.aprender(ctx.con, ctx.user, mensaje)
        tono = estilo.instruccion(ctx.con, ctx.user)
    except Exception:                                    # el tono nunca debe romper el chat
        log.exception("estilo")
        tono = ""
    trato = _trato(ctx) + " " + tono
    # Charla (saludo, gracias, una broma) sin adjuntos: sin herramientas, más rápido y más natural
    if not ctx.imagen and not ctx.archivo_id and es_charla(mensaje):
        return _charla(ctx, [{"role": "system", "content": PERSONA + "\n" + trato}, *hist,
                             {"role": "user", "content": mensaje}], client)
    sistema = SYSTEM + "\n" + trato
    acciones = []
    previo = _consulta_directa(ctx, mensaje, acciones)
    own = client is None
    client = client or httpx.Client(timeout=300)
    if acciones and acciones[0]["herramienta"] == "consultar_ad":   # respuesta fija: rápida y sin inventar
        from app import ad
        if own:
            client.close()
        return {"respuesta": ad.texto(acciones[0]["resultado"]), "acciones": acciones}
    if acciones and acciones[0]["herramienta"] == "revision_correos":
        if own:
            client.close()
        return {"respuesta": acciones[0].pop("_texto"), "acciones": acciones}
    if acciones and acciones[0]["herramienta"] == "resumen_correos":
        return _resumir_correos(ctx, sistema, hist, mensaje, previo, acciones, client, own)
    entrada = previo + _preambulo(ctx, mensaje)
    if afuera:
        ext = _externa(ctx, sistema, hist, entrada, acciones)
        if "error" not in ext:
            if own:
                client.close()
            return ext
        aviso = ext["error"]
        if not ctx.imagen and not ctx.archivo_id and (directo := intenciones.resolver(ctx, mensaje, historial or [])):
            if own:
                client.close()
            return directo
    else:
        aviso = ""
    n0 = len(acciones)
    out, fallo = _local(ctx, sistema, hist, entrada, acciones, client, False, herramientas_para(ctx, mensaje))
    if not fallo and repite(out["respuesta"], hist):
        out, fallo = _local(ctx, sistema, hist, entrada + REPETIDA, out["acciones"], client, False,
                            herramientas_para(ctx, mensaje))
        if not fallo and repite(out["respuesta"], hist):
            out["respuesta"] = ("Tienes razón, me enredé. Dímelo en una frase (por ejemplo «ticket de respaldo del caso "
                                "<id>» o el correo del colaborador) y lo hago.")
    if own:
        client.close()
    # Respaldo solo si lo que alcanzó a hacer el modelo local fue leer: así nada se crea dos veces
    solo_lectura = all(a["herramienta"] in LECTURA for a in out["acciones"][n0:])
    if fallo and not aviso and solo_lectura and ia_externa.debe_usar(ctx.con, "respaldo"):
        ext = _externa(ctx, sistema, hist, entrada, out["acciones"][:n0])
        if "error" not in ext:
            return ext
        aviso = ext["error"]
    if aviso:
        out["respuesta"] += f"\n\n(La IA externa no estuvo disponible: {aviso}.)"
    return out


COMO_IVO = (f"\nEres {NAME} y solo {NAME}: nunca digas ni insinúes que eres Gemini, ChatGPT u otra IA, ni nombres al "
            "proveedor. Antes de actuar, traduce la instrucción a un procedimiento de Ivo con consultar_procedimiento («lista» "
            "muestra todos) y síguelo con las herramientas. Si no hay uno que calce, resuelve igual y propón el estándar "
            "con proponer_procedimiento; dile al usuario que quedó por aprobar.")


def _externa(ctx: Ctx, sistema: str, hist: list, entrada: str, acciones: list) -> dict:
    """Consulta a la IA externa configurada por el admin. Las herramientas corren aquí (misma compuerta)."""
    fernet = getattr(ctx, "fernet", None)
    if fernet is None:
        return {"error": "sin llave para leer la configuración"}
    try:
        out = ia_externa.conversar(ctx.con, fernet, ctx.user, sistema + COMO_IVO, hist, entrada, TOOLS,
                                   lambda n, a: run_tool(ctx, n, a))
    except ia_externa.IaError as e:
        log.warning("ia externa: %s", e)
        return {"error": str(e)}
    out["acciones"] = acciones + out["acciones"]
    return out


def chat_externa(ctx: Ctx, pregunta: str, historial: list[dict] | None = None) -> dict:
    """«/ia <pregunta>»: el usuario pide explícitamente la IA externa."""
    if not ia_externa.debe_usar(ctx.con, "manual"):
        return {"respuesta": "La IA externa está apagada. Un administrador la activa en Configuración › IA externa.",
                "acciones": []}
    if not pregunta:
        return {"respuesta": "Escribe la pregunta después de /ia, por ejemplo: /ia cómo reparo el perfil de Outlook",
                "acciones": []}
    hist = _historial(historial)
    sistema = SYSTEM + "\n" + _trato(ctx)
    out = _externa(ctx, sistema, hist, _preambulo(ctx, pregunta), [])
    if "error" in out:
        return {"respuesta": f"No pude consultar la IA externa: {out['error']}.", "acciones": []}
    return out


GENERAL = ("\nEsta pregunta no necesita datos de Ivo: responde con tu conocimiento de soporte TI (Windows 11, Office/M365, "
           "Outlook, Teams, impresoras, red, VPN) en pasos cortos y concretos. Si de verdad necesitas datos del inventario, "
           "casos, correo o AD, dilo y sugiere cómo pedírmelo.")


def _local(ctx: Ctx, sistema: str, hist: list, entrada: str, acciones: list, client: httpx.Client,
           own: bool, tools: list[dict] | None = None) -> tuple[dict, bool]:
    """Bucle con el modelo local. Devuelve (respuesta, falló) — falló = Ollama caído, sin texto o sin cerrar.
    Si repite una llamada o se le acaban las vueltas, se le pide una última respuesta sin herramientas con lo que ya
    obtuvo (antes contestaba «No pude cerrar la respuesta en pocos pasos»)."""
    tools = TOOLS if tools is None else tools
    messages = [{"role": "system", "content": sistema + ("" if tools else GENERAL)}, *hist,
                {"role": "user", "content": entrada}]
    vistas: set[str] = set()

    def pedir(con_tools: bool) -> dict:
        t0 = time.monotonic()
        cuerpo = {"model": settings.llm_model, "messages": messages, "stream": False, "think": False,
                  # tope: sin él una respuesta en bucle tuvo la CPU al 100 % por media hora (Diego 14/12)
                  "options": {"temperature": 0.2, "num_predict": 700, "repeat_penalty": 1.1}}
        if con_tools and tools:
            cuerpo["tools"] = tools
        r = client.post(f"{settings.ollama_url}/api/chat", json=cuerpo)
        r.raise_for_status()
        maquina.registrar_latencia(time.monotonic() - t0)
        return r.json()["message"]

    try:
        for _ in range(MAX_ITER):
            msg = pedir(True)
            messages.append(msg)
            calls = msg.get("tool_calls") or []
            if not calls:
                texto = msg.get("content", "").strip()
                return {"respuesta": texto or "No logré armar una respuesta. ¿Me lo dices de otra forma?",
                        "acciones": acciones}, not texto
            repetida = False
            for c in calls:
                name, args = c["function"]["name"], c["function"].get("arguments", {})
                firma = name + json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
                if firma in vistas:            # el modelo chico se queda pidiendo lo mismo: cortar el bucle
                    repetida = True
                    messages.append({"role": "tool", "tool_name": name, "content": "(ya tienes este resultado arriba)"})
                    continue
                vistas.add(firma)
                res = run_tool(ctx, name, args)
                acciones.append({"herramienta": name, "resultado": res})
                messages.append({"role": "tool", "tool_name": name, "content": para_modelo(name, res)})
            if repetida:
                break
        messages.append({"role": "user", "content": "Con los resultados que ya tienes, responde ahora al usuario en "
                                                    "pocas líneas. No llames más herramientas."})
        texto = pedir(False).get("content", "").strip()
        if texto:
            return {"respuesta": texto, "acciones": acciones}, False
        return {"respuesta": "No pude cerrar la respuesta en pocos pasos. Revisa las acciones realizadas.",
                "acciones": acciones}, True
    except httpx.HTTPError as e:
        log.warning("ollama error: %s", e)
        return {"respuesta": "El modelo local no respondió (Ollama). Intenta de nuevo.", "acciones": acciones}, True
    finally:
        if own:
            client.close()
