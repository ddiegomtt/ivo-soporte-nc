"""Procedimientos de Soporte TI NC con Activo Fijo (Guía de procedimientos estandarizados, dic 2026).

Las preguntas «¿cómo hago una devolución?» se responden desde aquí, sin modelo: respuesta exacta y al instante.
Para cambiar un procedimiento se edita esta tabla."""
from __future__ import annotations

import re
import unicodedata

COPIA = "Activo.Fijo@aiep.cl y SoporteNC@aiep.cl"
REGLAS = ("Copia fija en todo correo con AF: " + COPIA + ". Responde siempre en el mismo hilo (correo de arrastre). "
          "Nunca pegues contraseñas ni RUT en correos o Teams.")

# clave: (título, palabras que lo identifican, disparador, asunto, para/cc, formato, cierre)
PROCEDIMIENTOS = {
    "habilitacion": ("Habilitación de nuevo colaborador", r"habilita\w*|nuevo colaborador|ingreso",
                     "Ingreso aprobado", "Ticket Aranda TI «Habilitación Nuevo Colaborador»",
                     "Aviso de Aranda a la jefatura; la jefatura reenvía a SoporteNC pidiendo notebook",
                     "Nombre, cargo, jefatura, sede y correo creado", "Ticket cerrado y Guía de despacho (proc. 3)"),
    "autorizacion": ("Autorización de entrega o cambio de equipo", r"autoriz\w*|cambio de equipo|cambio",
                     "Solicitud de equipo nuevo o cambio",
                     "«Autorización entrega de equipo X» / «Autorización para asignación/cambio de equipo»",
                     "Diego o Jean a la jefatura o a Michael Arce", "Texto breve: colaborador, equipo y motivo",
                     "OK por escrito en el hilo"),
    "despacho": ("Guía de despacho (GD) / asignación", r"gu[ií]a de despacho|\bgd\b|asign\w*|entreg\w*",
                 "Entrega de equipo", "Ticket Aranda Administración (Aranda genera «Requerimiento N° NNNNNN asignado»)",
                 "Usuario afectado = colaborador; asignado a José Adames",
                 "Nombre, cargo del responsable, jefatura, sede, correo, tipo de contrato, dirección, comuna, ciudad, "
                 "teléfono, descripción del activo, serie, N° etiqueta AF y accesorios", "AF responde «requerimiento atendido»"),
    "devolucion": ("Devolución de equipo", r"devoluci\w*|devolv\w*|devuelv\w*",
                   "El equipo llega a Soporte NC", "«Devolución equipo <Nombre completo>»",
                   "Para: Claudia Marchant y José Adames. CC: " + COPIA,
                   "Tabla: COM, N° SERIE, MARCA, MODELO, COLABORADOR, CORREO, CARGO y fecha de recepción",
                   "AF responde «Información actualizada»"),
    "devolucion_multiple": ("Devolución múltiple o de activos incrementales", r"m[uú]ltiple|varios equipos|incremental\w*|accesorios",
                            "Varios equipos o accesorios",
                            "«Activos Incrementales (DEVOLUCION ACTIVOS: ...)» / «Devolución de equipos de los siguientes colaboradores»",
                            "Igual que la devolución: Claudia y José, CC " + COPIA, "Una fila por activo",
                            "AF responde «Información actualizada»"),
    "consulta_af": ("Respuesta a consultas de AF", r"consulta\w* de af|validaci[oó]n de bienes|bienes asignados|consulta colaboradores",
                    "AF pregunta si un equipo fue devuelto o si el usuario tiene más de uno",
                    "El mismo que mandó AF («Recuperabilidad de activos», «Validación de bienes asignados»…): no lo cambies",
                    "Responder a todos en el hilo", "Si lo tenemos: COM + serie + fecha. Si no: «no consta en Soporte»",
                    "AF actualiza y cierra"),
    "regularizacion": ("Regularización de asignación", r"regulariz\w*", "AF detecta usuarios con equipo no informado",
                       "«Regularización asignación de equipos»", "Claudia a Diego/Jean",
                       "Lista: documento, nombre, cargo y sede", "Soporte envía una GD (proc. 3) por cada uno"),
    "baja_dano": ("Informe de baja por daño", r"\bda[nñ](o|ad)\w*|baja por|informe de baja|roto|irrecuperable",
                  "Equipo dañado o irrecuperable", "«Informe baja equipo de X»",
                  "Jean a AF; AF pide OK a Michael Arce",
                  "COM, serie, marca, modelo, colaborador, correo, cargo, descripción del daño y concepto (ej. «Daño a colaborador»)",
                  "AF emite la baja"),
    "bajas_corte": ("Solicitud de bajas TI (por corte)", r"bajas?\b|corte",
                    "Cierre mensual o inventario", "«Solicitud de bajas TI» / «Solicitud de bajas Corte dd/mm/aaaa»",
                    "AF a la Dir. Nacional de Personas y jefaturas",
                    "Tabla: sede, código AF, descripción, colaborador, GD y estado", "OK por escrito; «Baja emitida en sistema»"),
    "recuperabilidad": ("Recuperabilidad de colaborador desvinculado", r"recuperab\w*|desvincul\w*|ex colaborador",
                        "Ex colaborador no devolvió el equipo", "«Recuperabilidad de activos»",
                        "AF a la jefatura; Soporte valida", "Tabla de AF",
                        "Equipo en Soporte, o baja por pérdida con OK de VRE"),
    "traspaso": ("Traspaso desde región a NC", r"traspas\w*|regi[oó]n|despacho notebook",
                 "Un equipo de sede va a NC", "«Traspasos X a NC» / «Despacho notebook <sede> - NC»",
                 "Jefe Zonal TI a Soporte NC y AF", "Traspaso en sistema + GD firmada", "AF responde «Traspaso realizado»"),
    "venta": ("Venta de equipo", r"vent\w*|compra\w*", "El colaborador compra su equipo", "«Venta Equipo X»",
              "AF con Tesorería y Cuentas Corrientes; Soporte formatea", "Valor y factura",
              "Entrega tras la factura y el formateo"),
    "prestamo": ("Préstamo de equipo provisorio", r"pr[eé]stamo\w*|prest\w*|provisori\w*",
                 "Falla o falta de equipo", "«Solicitud préstamo equipo provisorio»",
                 "Michael Arce instruye a SoporteNC", "T14s con cuenta local, asignado al solicitante",
                 "Se devuelve con el procedimiento de devolución"),
}

_PREGUNTA = re.compile(
    r"\b(c[oó]mo (hago|se hace|se hacen|hacer|es el|es la|funciona|se gestiona|se tramita|proceder|debo|tengo que)|"
    r"procedimiento|proceso|pasos|qu[eé] hago|qu[eé] debo|a qui[eé]n|con copia|qu[eé] asunto|formato|plantilla de|"
    r"qui[eé]n cierra)\b", re.I)


# «inicia el proceso de asignación» pide hacerlo, no explicarlo
_ORDEN = re.compile(r"(^|[.\n]\s*)(inicia|comienza|empieza|parte|ejecuta|haz|hace|genera|crea|prepara|envia|arma|redacta|"
                    r"gestiona|tramita|procesa|asigna)\w*\b")


def _norm(t: str) -> str:
    return unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()


def buscar(pregunta: str) -> str | None:
    """Clave del procedimiento que pide la pregunta, o None si no pregunta por un procedimiento."""
    # la lista pegada (nombre | cargo …) no cuenta: «Daniela» hacía match con «daño»
    pregunta = "\n".join(l for l in (pregunta or "").splitlines() if "|" not in l)
    if not _PREGUNTA.search(pregunta) or _ORDEN.search(_norm(pregunta)):
        return None
    p = _norm(pregunta)
    # el orden importa: lo específico (devolución múltiple, baja por daño) antes que lo general
    for clave in ("devolucion_multiple", "baja_dano", "consulta_af", "regularizacion", "recuperabilidad", "traspaso",
                  "venta", "prestamo", "habilitacion", "devolucion", "autorizacion", "despacho", "bajas_corte"):
        if re.search(_norm(PROCEDIMIENTOS[clave][1]), p):
            return clave
    return None


def texto(clave: str) -> str:
    t, _, disp, asunto, para, formato, cierre = PROCEDIMIENTOS[clave]
    return (f"**{t}** (Guía de procedimientos de Soporte NC)\n"
            f"- Cuándo: {disp}.\n- Asunto: {asunto}.\n- Para / CC: {para}.\n- Qué va: {formato}.\n"
            f"- Se cierra cuando: {cierre}.\n{REGLAS}")


# --- Procedimientos que Ivo aprende (los propone la IA externa; valen cuando un humano los aprueba) -------------
def proponer(con, usuario: str, titulo: str, cuando: str, pasos: list[str] | str) -> str:
    import uuid
    pasos = "\n".join(pasos) if isinstance(pasos, list) else str(pasos or "")
    if not (titulo or "").strip() or not pasos.strip():
        raise ValueError("Falta título o pasos")
    pid = uuid.uuid4().hex[:6]
    con.execute("INSERT INTO procedimientos(id, titulo, cuando, pasos, propuesto_por) VALUES (?,?,?,?,?)",
                (pid, titulo.strip()[:120], (cuando or "")[:300], pasos[:3000], usuario))
    return pid


def decidir(con, pid: str, usuario: str, aprobar: bool) -> bool:
    cur = con.execute("UPDATE procedimientos SET estado=?, aprobado_por=? WHERE id=? AND estado='propuesto'",
                      ("aprobado" if aprobar else "descartado", usuario, pid))
    return cur.rowcount == 1


def aprendidos(con, estado: str = "aprobado") -> list[dict]:
    return [dict(r) for r in con.execute("SELECT * FROM procedimientos WHERE estado=? ORDER BY creado_en", (estado,))]


def consultar(con, tema: str) -> dict:
    """Para la IA externa: Guía oficial, luego lo aprobado; «lista» devuelve todos los temas."""
    if tema in PROCEDIMIENTOS:
        return {"texto": texto(tema)}
    propios = aprendidos(con)
    if _norm(tema) in ("lista", "todos", ""):
        return {"guia": {k: v[0] for k, v in PROCEDIMIENTOS.items()}, "aprendidos": [p["titulo"] for p in propios]}
    palabras = set(_norm(tema).split())
    for p in propios:
        if palabras and palabras <= set(_norm(p["titulo"]).split()) | set(_norm(p["cuando"] or "").split()):
            return {"texto": f"**{p['titulo']}** (procedimiento de Ivo, aprobado por {p['aprobado_por']})\n"
                             f"- Cuándo: {p['cuando']}\n{p['pasos']}\n{REGLAS}"}
    return {"no_existe": True, "nota": "No hay procedimiento. Resuelve con las herramientas y propón uno con "
                                       "proponer_procedimiento para que quede como estándar."}
