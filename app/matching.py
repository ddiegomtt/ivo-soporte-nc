"""Cruce de la extracción contra el inventario. Regla: si algo no cuadra, se pregunta; nunca se inventa."""
from __future__ import annotations

import re
import sqlite3
import unicodedata

from app.config import settings
from app.schemas import Accion, ColaboradorRef, EquipoRef, Extraccion, Operacion, Propuesta

try:
    from rapidfuzz import fuzz, process
except ImportError:  # pragma: no cover
    fuzz = process = None


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return " ".join(s.upper().split())


def find_equipo(con: sqlite3.Connection, af: str | None, serie: str | None) -> list[sqlite3.Row]:
    rows: dict[int, sqlite3.Row] = {}
    if af:
        for r in con.execute("SELECT * FROM equipos WHERE upper(af)=?", (af.upper(),)):
            rows[r["id"]] = r
    if serie:
        for r in con.execute("SELECT * FROM equipos WHERE upper(serie)=?", (serie.upper(),)):
            rows[r["id"]] = r
    return list(rows.values())


def find_colaborador(con: sqlite3.Connection, texto: str) -> list[ColaboradorRef]:
    texto = texto.strip()
    if not texto:
        return []
    em = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", texto)
    if em:
        r = con.execute("SELECT * FROM colaboradores WHERE lower(correo)=?", (em.group(0).lower(),)).fetchone()
        return [ColaboradorRef(nombre=r["nombre"], correo=r["correo"], cargo=r["cargo"], sede=r["sede"])] if r else []
    rows = con.execute("SELECT * FROM colaboradores WHERE vigente=1").fetchall()
    if not rows or process is None:
        return []
    choices = {i: _norm(r["nombre"]) for i, r in enumerate(rows)}
    hits = process.extract(_norm(texto), choices, scorer=fuzz.token_set_ratio, limit=3, score_cutoff=85)
    return [ColaboradorRef(nombre=rows[i]["nombre"], correo=rows[i]["correo"], cargo=rows[i]["cargo"],
                           sede=rows[i]["sede"], score=s / 100) for _, s, i in hits]


def _best(ids, kind):
    c = sorted((i for i in ids if i.kind == kind), key=lambda i: i.confidence, reverse=True)
    return c


def build_propuesta(con: sqlite3.Connection, ext: Extraccion, accion: Accion, destinatario: str = "") -> Propuesta:
    p = Propuesta(accion=accion, evidencia=ext)
    afs, series = _best(ext.ids, "af"), _best(ext.ids, "serial")

    # 1) Identificadores: exactamente uno de cada tipo leído, o el usuario aclara
    if len({i.value for i in afs}) > 1:
        p.problemas.append("Se leyeron varios códigos AF: " + ", ".join(i.value for i in afs))
        p.preguntas.append("¿Cuál es el código AF correcto?")
    if len({i.value for i in series}) > 1:
        p.problemas.append("Se leyeron varias series: " + ", ".join(i.value for i in series))
        p.preguntas.append("¿Cuál es la serie correcta?")
    af = afs[0] if afs else None
    sn = series[0] if series else None
    if not af and not sn:
        p.problemas.append("No hay código AF ni serie legible.")
        p.preguntas.append("Envía una foto más cercana de la etiqueta AF o escribe el COM/serie.")
        return p
    for i in filter(None, (af, sn)):
        if i.confidence < settings.min_auto_confidence:
            p.problemas.append(f"Lectura dudosa de {i.value} (confianza {i.confidence:.2f}).")
            p.preguntas.append(f"¿Confirmas que es {i.value}?")

    # 2) Cruce contra inventario
    rows = find_equipo(con, af.value if af else None, sn.value if sn else None)
    if not rows:
        p.problemas.append("El equipo no existe en el inventario importado.")
        p.preguntas.append("¿Es un equipo nuevo? Indica fuente (OC/factura) para registrarlo.")
    elif len(rows) > 1:
        p.problemas.append("AF y serie apuntan a filas distintas del inventario (posible error de registro).")
        p.preguntas.append("Revisa la etiqueta: el COM y la serie no corresponden al mismo equipo.")
    else:
        r = rows[0]
        if af and r["af"] and r["af"].upper() != af.value:
            p.problemas.append(f"La serie corresponde al AF {r['af']}, no a {af.value}.")
        if sn and r["serie"] and r["serie"].upper() != sn.value:
            p.problemas.append(f"El AF corresponde a la serie {r['serie']}, no a {sn.value}.")
        p.equipo = EquipoRef(af=r["af"], serie=r["serie"], marca=r["marca"], modelo=r["modelo"],
                             estado=r["estado"], colaborador_actual=r["colaborador"], correo_actual=r["correo"],
                             fuente=r["fuente"], fila=r["fila"])

    # 3) Colaborador destino (texto del mensaje > nombre leído en la imagen)
    if accion in ("asignacion", "cambio", "prestamo"):
        texto = destinatario or (ext.nombres[0] if ext.nombres else "")
        cands = find_colaborador(con, texto)
        if not cands:
            p.problemas.append("No se identificó al colaborador destino.")
            p.preguntas.append("¿A quién se asigna? Indica correo institucional.")
        elif len(cands) > 1 and cands[0].score - cands[1].score < 0.05:
            p.problemas.append("Colaborador ambiguo: " + "; ".join(f"{c.nombre} <{c.correo}>" for c in cands))
            p.preguntas.append("¿Cuál de ellos es?")
        else:
            p.colaborador = cands[0]

    # 4) Reglas de la guía
    e, c = p.equipo, p.colaborador
    if e and c and e.correo_actual and e.correo_actual.lower() != (c.correo or "").lower():
        p.problemas.append(f"El equipo figura asignado a {e.colaborador_actual}. "
                           "Se debe registrar su devolución (proc. 4) en la misma operación.")
    if e and (e.estado or "").upper() in {"BAJA", "FUERA DE POLITICA", "DAÑADO"}:
        p.problemas.append(f"Estado del equipo: {e.estado}. No se puede asignar sin revisión.")

    # 5) Operaciones propuestas (solo se ejecutan tras aprobación)
    if e and c:
        p.operaciones.append(Operacion(
            tipo="excel_update", destino=f"{e.fuente}#fila{e.fila}",
            datos={"ESTADO": "EN USO", "COLABORADOR": c.nombre.upper(), "CORREO": c.correo, "CARGO": c.cargo},
            verificar={k: v for k, v in {"COM": e.af, "N° SERIE": e.serie}.items() if v}))
        p.operaciones.append(Operacion(
            tipo="ticket_handoff", destino="aranda",
            datos={"categoria": "Administración / Guía de despacho", "afectado": c.correo,
                   "descripcion": f"Asignación {accion}: {e.marca} {e.modelo}, serie {e.serie}, AF {e.af} a {c.nombre}."}))
        p.operaciones.append(Operacion(
            tipo="borrador_correo", destino="plantilla:datos_gd",
            datos={"para": [c.correo] if c.correo else [],
                   "equipo": {"af": e.af or "", "serie": e.serie or "", "marca": e.marca or "", "modelo": e.modelo or ""},
                   "datos": {"Nombre y Apellido": c.nombre, "Cargo del Responsable": c.cargo or "",
                             "Sede": c.sede or "", "Correo Electrónico": c.correo or ""}}))
    return p
