"""Panel de IVO (ventana Panel de la app de Windows): todo lo pendiente en una sola consulta.
Pendientes con su antigüedad, tiempos del equipo, agenda, equipos por asignar y solicitudes por aprobar."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.casos import ABIERTOS

TZ = ZoneInfo("America/Santiago")
POR_ASIGNAR = ("asignacion", "prestamo", "cambio")
# Estados del inventario que significan "en bodega, listo para entregar"
LIBRE = ("%disponib%", "%bodega%", "%stock%", "%sin asignar%", "%libre%")


def _horas(utc: str | None, ahora: datetime) -> float | None:
    if not utc:
        return None
    try:
        t = datetime.fromisoformat(utc.replace(" ", "T")).replace(tzinfo=ZoneInfo("UTC"))
    except ValueError:
        return None
    return round((ahora - t).total_seconds() / 3600, 1)


def _local(utc: str) -> str:
    try:
        return datetime.fromisoformat(utc.replace(" ", "T")).replace(tzinfo=ZoneInfo("UTC")).astimezone(TZ).isoformat(
            timespec="minutes")
    except ValueError:
        return utc


def resumen(con: sqlite3.Connection, usuario: str, ahora: datetime | None = None) -> dict:
    ahora = ahora or datetime.now(ZoneInfo("UTC"))
    hoy = ahora.astimezone(TZ).date()

    pend = [dict(r) for r in con.execute(
        f"SELECT id, tipo, titulo, solicitante, estado, prioridad, asignado_a, ticket_ref, creado_en, actualizado_en "
        f"FROM casos WHERE estado IN {ABIERTOS} ORDER BY CASE prioridad WHEN 'urgente' THEN 0 WHEN 'alta' THEN 1 "
        f"WHEN 'normal' THEN 2 ELSE 3 END, creado_en LIMIT 200")]
    for c in pend:
        c["horas"] = _horas(c["creado_en"], ahora)
        c["sin_mover_h"] = _horas(c["actualizado_en"], ahora)

    cerrados = con.execute("SELECT creado_en, cerrado_en FROM casos WHERE estado='hecho' AND cerrado_en >= "
                           "datetime('now','-30 day')").fetchall()
    duraciones = []
    for r in cerrados:
        a, b = _horas(r["creado_en"], ahora), _horas(r["cerrado_en"], ahora)
        if a is not None and b is not None:
            duraciones.append(round(a - b, 1))
    duraciones.sort()
    tiempos = {
        "abiertos": len(pend),
        "mios": sum(1 for c in pend if (c["asignado_a"] or "").lower() == usuario.lower()),
        "sin_asignar": sum(1 for c in pend if not c["asignado_a"]),
        "urgentes": sum(1 for c in pend if c["prioridad"] in ("urgente", "alta")),
        "mas_48h": sum(1 for c in pend if (c["horas"] or 0) >= 48),
        "hechos_hoy": con.execute("SELECT count(*) FROM casos WHERE estado='hecho' AND date(cerrado_en)=date('now')"
                                  ).fetchone()[0],
        "hechos_semana": con.execute("SELECT count(*) FROM casos WHERE estado='hecho' AND cerrado_en >= "
                                     "datetime('now','-7 day')").fetchone()[0],
        "mediana_cierre_h": duraciones[len(duraciones) // 2] if duraciones else None,
    }

    fin = (hoy + timedelta(days=14)).isoformat()
    eventos = [dict(r) for r in con.execute(
        "SELECT id, usuario, caso_id, titulo, fecha, hora FROM eventos WHERE estado='agendado' AND fecha BETWEEN ? AND ? "
        "ORDER BY fecha, coalesce(hora,'99:99') LIMIT 60", (hoy.isoformat(), fin))]
    recs = [{**dict(r), "cuando": _local(r["cuando"])} for r in con.execute(
        "SELECT id, texto, cuando, caso_id FROM recordatorios WHERE usuario=? AND estado='pendiente' AND tipo='manual' "
        "ORDER BY cuando LIMIT 30", (usuario,))]

    por_asignar = [c for c in pend if c["tipo"] in POR_ASIGNAR]
    cond = " OR ".join("lower(coalesce(estado,'')) LIKE ?" for _ in LIBRE)
    libres = [dict(r) for r in con.execute(
        f"SELECT id, af, serie, marca, modelo, estado, ubicacion, sede FROM equipos WHERE ({cond}) "
        f"ORDER BY marca, modelo LIMIT 60", LIBRE)]
    n_libres = con.execute(f"SELECT count(*) FROM equipos WHERE {cond}", LIBRE).fetchone()[0]

    aprobar = [dict(r) for r in con.execute(
        "SELECT id, accion, solicitante, canal, payload_hash, creado_en FROM solicitudes WHERE estado='pending_approval' "
        "ORDER BY creado_en LIMIT 50")]
    for s in aprobar:
        s["horas"] = _horas(s["creado_en"], ahora)

    return {"tiempos": tiempos, "pendientes": pend, "agenda": {"eventos": eventos, "recordatorios": recs},
            "por_asignar": {"casos": por_asignar, "equipos": libres, "equipos_total": n_libres},
            "aprobar": aprobar}
