"""Plantillas de correo de la Guía de procedimientos Soporte TI NC – Activos.

Reglas de la guía aplicadas:
- CC fijo en todo correo con AF: Activo.Fijo@aiep.cl y SoporteNC@aiep.cl.
- Respuestas a AF van en el MISMO hilo (reply), nunca se cambia el asunto.
- Nunca RUT ni contraseñas: se bloquea el borrador si aparecen.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from jinja2 import Environment, StrictUndefined

from app.security import contains_forbidden_pii

AF_TO = ["claudia.marchant@aiep.cl", "Jose.Adames@aiep.cl"]
AF_CC = ["Activo.Fijo@aiep.cl", "SoporteNC@aiep.cl"]
AUT_CC = ["SoporteNC@aiep.cl", "ServiciosTI@aiep.cl", "Rodrigo.Villalobos.V@aiep.cl"]   # copia real de las autorizaciones
# Aviso para quien revisa el borrador (como los borradores de dic 2026): se borra antes de enviar
_NOTA = ("{% if nota_revision %}<div style='background:#FEF3C7;border-left:4px solid #D97706;padding:8px 12px'>"
         "<b>[REVISAR Y BORRAR ESTA NOTA ANTES DE ENVIAR]</b> {{ nota_revision }}</div>{% endif %}")
_env = Environment(undefined=StrictUndefined, autoescape=True, trim_blocks=True, lstrip_blocks=True)

_TABLA_EQUIPOS = """
<table border="1" cellpadding="4" style="border-collapse:collapse;font-family:Calibri,sans-serif;font-size:11pt">
<tr><th>COM</th><th>N° SERIE</th><th>MARCA</th><th>MODELO</th><th>COLABORADOR</th><th>CORREO</th><th>CARGO</th></tr>
{% for e in equipos %}<tr><td>{{ e.af }}</td><td>{{ e.serie }}</td><td>{{ e.marca }}</td><td>{{ e.modelo }}</td>
<td>{{ e.colaborador }}</td><td>{{ e.correo }}</td><td>{{ e.cargo }}</td></tr>{% endfor %}
</table>"""


@dataclass
class Plantilla:
    asunto: str
    cuerpo: str
    para: list[str] = field(default_factory=list)
    cc: list[str] = field(default_factory=list)
    responder_en_hilo: bool = False
    requeridos: tuple[str, ...] = ()


PLANTILLAS: dict[str, Plantilla] = {
    # Proc. 4 y 5
    "devolucion": Plantilla(
        asunto="{% if equipos|length == 1 %}Devolución equipo {{ equipos[0].colaborador }}"
               "{% else %}Devolución de equipos de los siguientes colaboradores{% endif %}",
        cuerpo="<p>Estimados, se deja constancia de devolución en Soporte TI NC del siguiente "
               "{{ 'equipo' if equipos|length == 1 else 'listado de equipos' }}:</p>" + _TABLA_EQUIPOS +
               "<p>Fecha de recepción: {{ fecha }}</p>",
        para=AF_TO, cc=AF_CC, requeridos=("equipos",)),
    # Proc. 6
    "respuesta_af": Plantilla(
        asunto="",
        cuerpo="{% if devuelto %}<p>Estimada {{ destinatario_nombre }}, revisando nuestros registros, el equipo "
               "{{ af }} (Serie {{ serie }}) fue devuelto por {{ colaborador }} el {{ fecha_devolucion }}.</p>"
               "{% else %}<p>Estimada {{ destinatario_nombre }}, el equipo {{ af }} no consta como recibido en "
               "Soporte NC. Se consultó a {{ consultado_a }} el {{ fecha }}.</p>{% endif %}",
        responder_en_hilo=True, requeridos=("af", "destinatario_nombre", "hilo_asunto")),
    # Proc. 2
    "autorizacion": Plantilla(
        asunto="Autorización {{ 'entrega' if tipo == 'entrega' else 'para asignación/cambio' }} de equipo {{ colaborador }}",
        cuerpo="<p>Favor su autorización para {{ 'entrega' if tipo == 'entrega' else 'asignación/cambio' }} "
               "de equipo a:</p><table border='1' cellpadding='4' style='border-collapse:collapse'>"
               "<tr><th>Colaborador</th><th>Cargo</th><th>Equipo</th><th>Motivo</th></tr>"
               "<tr><td>{{ colaborador }}</td><td>{{ cargo }}</td><td>{{ equipo }}</td><td>{{ motivo }}</td></tr></table>",
        para=["Michael.Arce@aiep.cl"], cc=["SoporteNC@aiep.cl"], requeridos=("colaborador", "equipo", "motivo")),
    # Proc. 2, como se usa en los correos (dic 2026): tabla nombre | cargo; responde Michael Arce «Autorizado.»
    "autorizacion_entrega": Plantilla(
        asunto="Autorización entrega de equipo {{ colaborador }}",
        cuerpo=_NOTA + "<p>Favor su autorización para entrega de equipo a:</p>"
               "<table border='1' cellpadding='4' style='border-collapse:collapse'>"
               "<tr><td>{{ colaborador }}</td><td>{{ cargo }}</td></tr></table>",
        para=["Michael.Arce@aiep.cl"], cc=AUT_CC, requeridos=("colaborador",)),
    "autorizacion_lote": Plantilla(
        asunto="Autorización entrega de equipos {{ filas|length }} colaboradores",
        cuerpo=_NOTA + "<p>Favor su autorización para entrega de equipo a:</p>"
               "<table border='1' cellpadding='4' style='border-collapse:collapse'>"
               "{% for f in filas %}<tr><td>{{ f.nombre }}</td><td>{{ f.cargo }}</td></tr>{% endfor %}</table>",
        para=["Michael.Arce@aiep.cl"], cc=AUT_CC, requeridos=("filas",)),
    # Proc. 3: solicitud de datos para GD (formato usado en correos reales; el RUT lo escribe el colaborador)
    "datos_gd": Plantilla(
        asunto="Datos para guía de despacho equipo {{ equipo.af }}",
        cuerpo=_NOTA + "<p>Estimado/a, favor completar los siguientes datos para solicitar a Activo Fijo la emisión "
               "de la guía de despacho del equipo asignado:</p>"
               "<table border='1' cellpadding='4' style='border-collapse:collapse'>"
               "{% for k in ['Nombre y Apellido','Rut','Cargo del Responsable','Jefatura Directa','Sede','Correo Electrónico',"
               "'Tipo de contrato','Dirección Particular del Responsable','Comuna','Ciudad','Teléfono',"
               "'Centro de Costo (solo en caso de despacho)'] %}<tr><td>{{ k }}: {{ datos.get(k, '') }}</td></tr>{% endfor %}"
               "<tr><td>Descripción de Activos: {{ equipo.marca }} {{ equipo.modelo }}</td></tr>"
               "<tr><td>Serie: {{ equipo.serie }}</td></tr><tr><td>Número de Etiqueta AF: {{ equipo.af }}</td></tr>"
               "<tr><td>Accesorios: {{ accesorios }}</td></tr></table>"
               "<p>Para solicitar a Activo Fijo la emisión de la guía de despacho del equipo asignado.</p>"
               "<p>Agradecemos su atención y quedamos a disposición para cualquier consulta adicional.</p>",
        responder_en_hilo=True, requeridos=("equipo",)),
    # Proc. 8
    "informe_baja": Plantilla(
        asunto="Informe baja equipo de {{ equipos[0].colaborador }}",
        cuerpo=_TABLA_EQUIPOS + "<p>Descripción del daño: {{ danio }}</p><p>Concepto propuesto: {{ concepto }}</p>",
        para=AF_TO, cc=AF_CC, requeridos=("equipos", "danio", "concepto")),
    # Proc. 13
    "prestamo": Plantilla(
        asunto="Préstamo equipo {{ motivo_corto }} - {{ area }}",
        cuerpo="<p>Buen día,</p><p>Según lo conversado, se realiza préstamo de equipo a {{ area }}, a cargo de "
               "{{ responsable }}, {{ motivo }}. Se formalizará la asignación según los procesos normales, "
               "solicitando datos y subiendo ticket para generar GD.</p>"
               "<table border='1' cellpadding='4' style='border-collapse:collapse'>"
               "<tr><td>Descripción del Activo: {{ equipo.marca }} {{ equipo.modelo }}</td></tr>"
               "<tr><td>Serie: {{ equipo.serie }}</td></tr><tr><td>Número de Etiqueta AF: {{ equipo.af }}</td></tr></table>",
        para=["Michael.Arce@aiep.cl", "Activo.Fijo@aiep.cl"], cc=["SoporteNC@aiep.cl"],
        requeridos=("equipo", "area", "responsable", "motivo")),
    # Acceso a IVO: el enlace es de un solo uso y vence; nunca se envía la contraseña por correo
    "invitacion_ivo": Plantilla(
        asunto="{{ 'Restablece tu acceso a IVO' if tipo == 'restablecer' else 'Tu acceso a IVO, el asistente de Soporte TI' }}",
        cuerpo="<p>Hola {{ nombre or para }},</p>"
               "<p>{% if tipo == 'restablecer' %}Se pidió restablecer tu acceso a IVO.{% else %}"
               "Se te habilitó el acceso a IVO, el asistente de Soporte TI NC.{% endif %} "
               "Abre este enlace desde la red interna o la VPN para crear tu contraseña y activar la "
               "verificación en dos pasos:</p>"
               "<p><a href='{{ url }}'>{{ url }}</a></p>"
               "<p>El enlace sirve una sola vez y vence en {{ horas }} horas. Para la verificación en dos pasos "
               "necesitarás Duo Mobile, Google Authenticator, Microsoft Authenticator o Contraseñas de Apple.</p>"
               "<p>Si no esperabas este correo, ignóralo y avisa a Soporte TI.</p>",
        cc=[], requeridos=("para", "url")),
}


class TemplateError(ValueError):
    pass


def catalogo() -> list[dict]:
    return [{"plantilla": k, "requeridos": list(p.requeridos), "responder_en_hilo": p.responder_en_hilo,
             "para": p.para, "cc": p.cc} for k, p in PLANTILLAS.items()]


def _lista(v) -> list[str]:
    if not v:
        return []
    return [x.strip() for x in (v.split(",") if isinstance(v, str) else v) if x and x.strip()]


def render(nombre: str, datos: dict) -> dict:
    if nombre not in PLANTILLAS:
        raise TemplateError(f"Plantilla desconocida: {nombre}. Disponibles: {', '.join(PLANTILLAS)}")
    p = PLANTILLAS[nombre]
    faltan = [k for k in p.requeridos if not datos.get(k)]
    if faltan:
        raise TemplateError(f"Faltan datos: {', '.join(faltan)}")
    ctx = {"fecha": date.today().strftime("%d-%m-%Y"), "motivo_corto": "", "accesorios": "AC ADAPTER",
           "datos": {}, "tipo": "asignacion", "cargo": "", "devuelto": False, "serie": "", "colaborador": "",
           "fecha_devolucion": "", "consultado_a": "jefatura", "nota_revision": "", **datos}
    try:
        asunto = _env.from_string(p.asunto).render(**ctx) if p.asunto else ""
        cuerpo = _env.from_string(p.cuerpo).render(**ctx)
    except Exception as e:  # StrictUndefined -> dato faltante
        raise TemplateError(f"Dato faltante en plantilla: {e}") from e
    if contains_forbidden_pii(asunto + cuerpo):
        raise TemplateError("El borrador contiene RUT o contraseña: prohibido por la guía AF.")
    return {"plantilla": nombre, "asunto": asunto, "cuerpo_html": cuerpo,
            "para": _lista(datos.get("para")) or p.para, "cc": _lista(datos.get("cc")) or p.cc,
            "responder_en_hilo": p.responder_en_hilo, "hilo_asunto": datos.get("hilo_asunto", "")}
