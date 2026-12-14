"""Clasifica correos entrantes en casos de soporte. Reglas deterministas primero; el LLM local
solo opina cuando las reglas no deciden. Nada sale del servidor."""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass

import httpx

from app.config import settings

log = logging.getLogger("jarvis.classifier")
TIPOS = ("cuenta", "ticket", "cambio", "asignacion", "devolucion", "prestamo", "baja", "otro")
ETIQUETA = {"cuenta": "Cuenta / acceso", "ticket": "Ticket", "cambio": "Solicitud de cambio",
            "asignacion": "Asignación de equipo", "devolucion": "Devolución", "prestamo": "Préstamo",
            "baja": "Baja / daño / robo", "otro": "Otro"}
# Qué pide el correo, aparte de su procedimiento: ¿hay que hacer algo, responder, dar estado, cerrar o nada?
NATURALEZAS = ("requerimiento", "consulta", "seguimiento", "resuelto", "informativo")
ACCION = {"requerimiento": "Atender", "consulta": "Responder la consulta", "seguimiento": "Dar el estado",
          "resuelto": "Confirmar y cerrar", "informativo": "Nada que hacer"}


def _n(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return " ".join(s.lower().split())


# (tipo, peso, regex sobre texto normalizado sin tildes)
REGLAS: list[tuple[str, int, re.Pattern]] = [(t, w, re.compile(r)) for t, w, r in [
    ("cuenta", 3, r"desbloque|cuenta bloquead|usuario bloquead|restablec\w* (la )?(clave|contrasena)|reset(eo)? de (clave|contrasena)"),
    ("cuenta", 2, r"contrasena|olvide (mi )?clave|no puedo (ingresar|entrar|acceder)|autenticador|\bmfa\b|doble factor"),
    ("cuenta", 2, r"(crear|creacion|habilitar|alta|deshabilitar) (de )?(una )?(cuenta|correo|usuario)"),
    ("ticket", 3, r"aranda|mesadeayuda|mesa de ayuda"),
    ("ticket", 2, r"(caso|ticket|requerimiento|incidente)\s*(n[o°ro.]*\s*|#\s*)?\d{4,}"),
    ("ticket", 1, r"se (le )?ha asignado|nuevo (caso|ticket|requerimiento)"),
    ("cambio", 3, r"solicitud de cambio|control de cambio|\brfc\b|cambio de equipo|reemplazo de equipo"),
    ("asignacion", 3, r"asignacion de equipo|entrega de equipo|nuevo ingreso|ingreso de colaborador|guia de despacho"),
    ("asignacion", 1, r"asignar (un )?(equipo|notebook|computador)|necesita (un )?(equipo|notebook)"),
    ("devolucion", 3, r"devolucion|desvinculacion|termino de contrato|finiquito"),
    ("prestamo", 3, r"prestamo|prestar (un )?(equipo|notebook)|equipo en prestamo"),
    ("baja", 3, r"dar de baja|informe (de )?baja|\brobo\b|hurto|siniestro|equipo danado|dano (del|en el) equipo"),
]]
_URGENTE = re.compile(r"urgente|lo antes posible|\basap\b|para hoy|inmediat")
_TICKET_N = re.compile(r"(?:caso|ticket|requerimiento|incidente)\s*(?:n[o°ro.]*\s*|#\s*)?(\d{4,})")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_NOISE = re.compile(r"newsletter|no-?reply.*(promo|marketing)|webinar|boletin|unsubscribe|desuscrib")
# Lo citado (De:/From:/-----Original) es del correo anterior: la naturaleza se decide solo con lo nuevo
_CITA = re.compile(r"^\s*(de|from)\s*:\s|^-+\s*(mensaje original|original message)", re.M | re.I)
_INFORMATIVO = re.compile(r"comunicado|para (su|tu) (conocimiento|informacion)|\bfyi\b|les (informo|informamos|comunico|comunicamos) que"
                          r"|se informa (a|que)|mantenci[o]n programada|ventana de manten|corte (de|del) servicio|encuesta"
                          r"|fuera de la oficina|respuesta automatica|estare de vacaciones|invitacion:|aceptado:|rechazado:")
_RESUELTO = re.compile(r"ya (se )?(resolvio|soluciono|funciona|quedo|pude\b)|quedo (resuelto|solucionado|"
                       r"listo|ok|operativo|funcionando)|(problema|caso|ticket|requerimiento|incidente|solicitud)( n\W*\d+)? (fue |ha sido )?"
                       r"(resuelt|solucionad|cerrad|atendid|finalizad)|se puede cerrar|dar por cerrad|ya (lo|la) (recibi|tengo)"
                       r"|ya tengo (el|mi) (equipo|notebook|acceso)|todo (ok|bien|listo)\b"
                       r"|equipo (fue )?(recibido|entregado) conforme|recibi conforme|ya esta (listo|resuelto|solucionado)")
_SEGUIMIENTO = re.compile(r"alguna novedad|hay novedad|novedades (sobre|de|del|con)|en que (va|estado esta|quedo)|como va (mi|la|el|esto)"
                          r"|seguimiento|insisto|reitero|recuerdo (mi|la) solicitud|sigo esperando|aun no (me )?(llega|ha llegado|"
                          r"tengo|responden|recibo)|todavia no (me )?(llega|tengo|responden|recibo)|tuvieron (respuesta|novedad)"
                          r"|pudieron (revisar|ver)|me (puedes|podrias) (dar|indicar) (el )?estado")
_REQ = re.compile(r"\bsolicit(o|amos|a)\b|\bnecesit(o|amos|a)\b|\brequier(o|e)\b|requerimos|se requiere|(por )?favor (de )?\w+(ar|er|ir)\b"
                  r"|agradecer(e|ia)(mos)? (que )?\w+|podri(a|as|an) (dejar|tener|ayudar|asignar|preparar|gestionar|desbloquear|crear|habilitar|"
                  r"prestar|retirar|enviar|instalar|revisar|cambiar|restablecer|dar de baja|generar|configurar|entregar)"
                  r"|(puedes|pueden|podrias) (por favor )?(asignar|preparar|gestionar|desbloquear|crear|habilitar|prestar|retirar|"
                  r"instalar|restablecer|generar|configurar|entregar)|no (me )?(funciona|enciende|carga|prende|imprime|conecta)"
                  r"|no puedo (ingresar|entrar|acceder|imprimir|conectar)|se (cayo|bloqueo)|esta bloquead|se le ha asignado"
                  r"|nuevo (caso|ticket|requerimiento)|autoriz(o|ado)\b|se adjunta (el )?(formulario|ficha)|para gestionar")
_CONSULTA = re.compile(r"^\W*(consulta|pregunta|duda)\b|tengo una (consulta|pregunta|duda)|una (consulta|pregunta)|(como|donde) (se )?"
                       r"(hace|hago|solicita|solicito|pide|pido|puedo|debo|tramita)|cual(es)? (es|son) (el|la|los|las)"
                       r"|que (necesito|se necesita|debo|documentos|pasos|requisitos|datos)|(sabes|saben|sabe) si|me (puedes|podrias|"
                       r"pueden|podrian) (indicar|confirmar|decir|informar|aclarar|orientar)|es posible|se puede\b|cuanto (demora|tarda)"
                       r"|quien (tiene|ve|es el responsable|debe)|(esta|estan) (asignad|disponible)|corresponde que")


@dataclass
class Clasificacion:
    tipo: str
    prioridad: str
    confianza: float
    ticket_ref: str | None
    fuente: str              # reglas | llm | ninguna
    naturaleza: str = "requerimiento"

    @property
    def relevante(self) -> bool:
        """¿Merece caso nuevo? Un tema de soporte que pide algo (no un aviso ni un «ya quedó»)."""
        return self.tipo != "otro" and self.naturaleza not in ("informativo", "resuelto")


def solo_nuevo(cuerpo: str) -> str:
    """Lo que escribió el remitente, sin el hilo citado debajo."""
    m = _CITA.search(cuerpo or "")
    return (cuerpo or "")[:m.start()] if m else (cuerpo or "")


def naturaleza(asunto: str, cuerpo: str, tipo: str) -> str:
    """Requerimiento real, consulta (sobre un requerimiento, sin pedir hacerlo), seguimiento, ya resuelto o informativo.
    Decide con el asunto y lo nuevo del cuerpo (sin la cita): una respuesta «ya funciona» no es el pedido original."""
    a, b = _n(asunto), _n(solo_nuevo(cuerpo))[:1500]
    t = f"{a}\n{b}"
    req, con = len(_REQ.findall(t)), len(_CONSULTA.findall(t))
    if _INFORMATIVO.search(t) and not req and not con:
        return "informativo"
    if (m := _RESUELTO.search(b)) and not _REQ.search(b[m.end():]):     # «ya funciona, pero ahora necesito…» sigue
        return "resuelto"
    if _SEGUIMIENTO.search(t):
        return "seguimiento"
    if con > req:
        return "consulta"
    if req or tipo != "otro":
        return "requerimiento"
    return "informativo"


def por_reglas(asunto: str, cuerpo: str) -> Clasificacion:
    a, c = _n(asunto), _n(cuerpo)[:4000]
    texto = f"{a}\n{c}"
    if _NOISE.search(texto):
        return Clasificacion("otro", "baja", 0.9, None, "reglas", "informativo")
    puntos: dict[str, int] = {}
    for tipo, peso, rx in REGLAS:
        if rx.search(a):
            puntos[tipo] = puntos.get(tipo, 0) + peso * 2      # el asunto pesa doble
        elif rx.search(c):
            puntos[tipo] = puntos.get(tipo, 0) + peso
    m = _TICKET_N.search(texto)
    ticket = m.group(1) if m else None
    if not puntos:
        nat = naturaleza(asunto, cuerpo, "otro")
        return Clasificacion("otro", "baja" if nat == "consulta" else "normal", 0.0, ticket, "ninguna", nat)
    orden = sorted(puntos.items(), key=lambda kv: kv[1], reverse=True)
    tipo, pts = orden[0]
    # Un aviso de Aranda sobre una cuenta bloqueada sigue siendo "cuenta": el ticket queda como referencia
    if tipo == "ticket" and len(orden) > 1 and orden[1][1] >= 3:
        tipo, pts = orden[1]
    segundo = orden[1][1] if len(orden) > 1 and orden[1][0] != tipo else 0
    conf = min(0.95, 0.45 + 0.1 * pts - 0.05 * segundo)
    prioridad = "urgente" if _URGENTE.search(texto) else ("alta" if tipo in ("cuenta", "baja") else "normal")
    nat = naturaleza(asunto, cuerpo, tipo)
    if nat == "consulta" and prioridad == "normal":
        prioridad = "baja"
    return Clasificacion(tipo, prioridad, round(max(conf, 0.3), 2), ticket, "reglas", nat)


PROMPT = """Clasifica este correo recibido por Soporte TI. Responde SOLO JSON:
{"tipo": uno de %s, "naturaleza": uno de %s, "prioridad": "baja|normal|alta|urgente"}
tipo "otro" si no es una tarea de soporte (difusión, personal).
naturaleza: requerimiento = pide que Soporte HAGA algo o reporta una falla; consulta = pregunta cómo, si se puede,
qué se necesita o el estado de un equipo, sin pedir que se haga; seguimiento = pregunta por algo ya pedido;
resuelto = avisa que ya quedó; informativo = no pide nada.
Ejemplos:
- "¿Me podrías asignar un notebook para Juan que entra el lunes?" -> {"tipo":"asignacion","naturaleza":"requerimiento"}
- "¿Qué necesito para pedir un préstamo de notebook?" -> {"tipo":"prestamo","naturaleza":"consulta"}
- "Hola, ¿hay novedades de la devolución que envié el martes?" -> {"tipo":"devolucion","naturaleza":"seguimiento"}
- "Gracias, ya pude ingresar con la clave nueva" -> {"tipo":"cuenta","naturaleza":"resuelto"}
- "Comunicado: mantención programada del sábado" -> {"tipo":"otro","naturaleza":"informativo"}
Asunto: %s
Cuerpo: %s"""


def por_llm(asunto: str, cuerpo: str, client: httpx.Client | None = None) -> Clasificacion | None:
    own = client is None
    client = client or httpx.Client(timeout=90)
    try:
        r = client.post(f"{settings.ollama_url}/api/generate", json={
            "model": settings.llm_model, "prompt": PROMPT % (list(TIPOS), list(NATURALEZAS), asunto[:300],
                                                             solo_nuevo(cuerpo)[:1500]),
            "format": "json", "stream": False, "think": False, "options": {"temperature": 0, "num_predict": 200}})
        r.raise_for_status()
        j = json.loads(r.json().get("response", "{}"))
        tipo = j.get("tipo") if j.get("tipo") in TIPOS else "otro"
        pr = j.get("prioridad") if j.get("prioridad") in ("baja", "normal", "alta", "urgente") else "normal"
        nat = j.get("naturaleza") if j.get("naturaleza") in NATURALEZAS else naturaleza(asunto, cuerpo, tipo)
        return Clasificacion(tipo, pr, 0.6, None, "llm", nat)
    except (httpx.HTTPError, ValueError) as e:
        log.warning("clasificador LLM no disponible: %s", e)
        return None
    finally:
        if own:
            client.close()


def clasificar(asunto: str, cuerpo: str, client: httpx.Client | None = None) -> Clasificacion:
    c = por_reglas(asunto, cuerpo)
    if c.fuente == "ninguna" and settings.classifier_llm:
        llm = por_llm(asunto, cuerpo, client)
        if llm:
            llm.ticket_ref = c.ticket_ref
            return llm
    return c


def correo_afectado(remitente: str, cuerpo: str) -> str:
    """El afectado suele ser el remitente; si el correo es de un sistema, el primer correo del cuerpo."""
    if remitente and not re.search(r"no-?reply|aranda|mesadeayuda|notific", remitente, re.I):
        return remitente.lower()
    m = _EMAIL.search(cuerpo or "")
    return m.group(0).lower() if m else (remitente or "").lower()


def reglas_para_agente() -> dict:
    """Las mismas reglas, en JSON, para que el agente Outlook del PC clasifique con el cuerpo completo
    y solo devuelva tipo y extracto corto (fuente única: este archivo)."""
    return {"v": 1, "reglas": [[t, w, rx.pattern] for t, w, rx in REGLAS], "urgente": _URGENTE.pattern,
            "ticket": _TICKET_N.pattern, "ruido": _NOISE.pattern, "max_cuerpo": 4000,
            "naturaleza": {"cita": _CITA.pattern, "informativo": _INFORMATIVO.pattern, "resuelto": _RESUELTO.pattern,
                           "seguimiento": _SEGUIMIENTO.pattern, "req": _REQ.pattern, "consulta": _CONSULTA.pattern}}
