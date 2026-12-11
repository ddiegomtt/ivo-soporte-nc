"""Recordatorios: manuales (/recordar), de agenda (/agendar: día anterior mañana y media tarde, y el mismo día)
y de pendientes olvidados (casos sin movimiento, solicitudes sin aprobar). Salen como aviso en la burbuja
(stream) y como push al celular, con el mismo `notify.publicar` (tipo "recordatorio" u "olvido")."""
from __future__ import annotations

import logging
import sqlite3
import threading
import uuid
from datetime import date, datetime, time, timedelta, timezone

from app import casos, db, notify, prefs
from app.fechas import TZ, ahora, legible
from app.security import redact_secrets

log = logging.getLogger("jarvis.recordatorios")

OLVIDO_DEFAULT_H = 48
HORARIO = (8, 19)          # olvidos solo en horario laboral, lunes a viernes


class RecError(ValueError):
    pass


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _local(utc: str) -> datetime:
    return datetime.fromisoformat(utc).replace(tzinfo=timezone.utc).astimezone(TZ)


def _hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def _texto(t: str) -> str:
    t = redact_secrets(" ".join(str(t).split()))[:200]
    if not t:
        raise RecError("Falta el texto del recordatorio")
    return t


def _caso_ok(con, caso_id: str | None) -> str | None:
    if caso_id:
        casos.obtener(con, caso_id)                 # CasoError si no existe
    return caso_id or None


def recordar(con: sqlite3.Connection, usuario: str, cuando: datetime, texto: str, caso_id: str | None = None,
             *, base: datetime | None = None) -> dict:
    base = base or ahora()
    if cuando.tzinfo is None:
        cuando = cuando.replace(tzinfo=TZ)
    if cuando <= base:
        raise RecError("Esa hora ya pasó")
    rid = uuid.uuid4().hex[:10]
    con.execute("INSERT INTO recordatorios(id, usuario, caso_id, texto, cuando, tipo) VALUES (?,?,?,?,?, 'manual')",
                (rid, usuario, _caso_ok(con, caso_id), _texto(texto), _utc(cuando)))
    if caso_id:
        casos.evento(con, caso_id, usuario, "recordatorio", f"{legible(cuando.isoformat())}: {texto[:80]}")
    return {"id": rid, "cuando": cuando.isoformat(timespec="minutes"), "legible": legible(cuando.isoformat())}


def agendar(con: sqlite3.Connection, usuario: str, fecha: date, titulo: str, hora: time | None = None,
            caso_id: str | None = None, *, base: datetime | None = None) -> dict:
    """Agenda un evento (ej. cambio de equipo) y crea sus recordatorios según las preferencias:
    día anterior a la hora de la mañana y de media tarde, y el mismo día en la mañana."""
    base = base or ahora()
    titulo = _texto(titulo)
    p = prefs.obtener(con, usuario)["datos"]
    momento = datetime.combine(fecha, hora or time(23, 59), TZ)
    if momento <= base:
        raise RecError("La fecha del evento ya pasó")
    eid = uuid.uuid4().hex[:10]
    with db.tx(con):
        con.execute("INSERT INTO eventos(id, usuario, caso_id, titulo, fecha, hora) VALUES (?,?,?,?,?,?)",
                    (eid, usuario, _caso_ok(con, caso_id), titulo, fecha.isoformat(),
                     hora.strftime("%H:%M") if hora else None))
        planes = [(fecha - timedelta(days=1), _hhmm(p["rec_manana"])), (fecha - timedelta(days=1), _hhmm(p["rec_tarde"]))]
        if p["rec_mismo_dia"]:
            planes.append((fecha, _hhmm(p["rec_manana"])))
        creados = []
        for d, h in planes:
            dt = datetime.combine(d, h, TZ)
            if dt <= base or (hora and dt >= momento):
                continue
            texto = f"{titulo} · {fecha:%d/%m}{' ' + hora.strftime('%H:%M') if hora else ''}"
            rid = uuid.uuid4().hex[:10]
            con.execute("INSERT INTO recordatorios(id, usuario, caso_id, evento_id, texto, cuando, tipo) "
                        "VALUES (?,?,?,?,?,?, 'evento')", (rid, usuario, caso_id or None, eid, texto, _utc(dt)))
            creados.append(legible(dt.isoformat()))
        if caso_id:
            casos.evento(con, caso_id, usuario, "agendado",
                         f"{fecha:%d/%m}{' ' + hora.strftime('%H:%M') if hora else ''}: {titulo}")
    return {"id": eid, "fecha": fecha.isoformat(), "hora": hora.strftime("%H:%M") if hora else None,
            "titulo": titulo, "recordatorios": creados}


def proximos(con: sqlite3.Connection, usuario: str, limite: int = 30) -> list[dict]:
    rows = con.execute("SELECT r.id, r.texto, r.cuando, r.tipo, r.caso_id, r.evento_id FROM recordatorios r "
                       "WHERE r.usuario=? AND r.estado='pendiente' ORDER BY r.cuando LIMIT ?", (usuario, limite))
    out = []
    for r in rows:
        loc = _local(r["cuando"])
        out.append({**dict(r), "cuando": loc.isoformat(timespec="minutes"), "legible": legible(loc.isoformat())})
    return out


def cancelar(con: sqlite3.Connection, usuario: str, rid: str) -> None:
    """Cancela un recordatorio; si es de un evento, cancela el evento y todos sus recordatorios."""
    r = con.execute("SELECT evento_id FROM recordatorios WHERE id=? AND usuario=?", (rid, usuario)).fetchone()
    if not r:
        r2 = con.execute("SELECT id FROM eventos WHERE id=? AND usuario=?", (rid, usuario)).fetchone()
        if not r2:
            raise RecError("El recordatorio no existe")
        r = {"evento_id": rid}
    if r["evento_id"]:
        con.execute("UPDATE eventos SET estado='cancelado' WHERE id=?", (r["evento_id"],))
        con.execute("UPDATE recordatorios SET estado='cancelado' WHERE evento_id=? AND estado='pendiente'",
                    (r["evento_id"],))
    else:
        con.execute("UPDATE recordatorios SET estado='cancelado' WHERE id=?", (rid,))


# --- Envío -------------------------------------------------------------------------
def _vencidos(con: sqlite3.Connection, ahora_utc: str) -> int:
    n = 0
    for r in con.execute("SELECT * FROM recordatorios WHERE estado='pendiente' AND cuando<=? ORDER BY cuando",
                         (ahora_utc,)).fetchall():
        # Marcar primero: si dos procesos corren el tick, solo uno avisa.
        if con.execute("UPDATE recordatorios SET estado='enviado' WHERE id=? AND estado='pendiente'",
                       (r["id"],)).rowcount:
            titulo = "Recordatorio"
            ev = r["evento_id"] and con.execute("SELECT fecha, hora FROM eventos WHERE id=?", (r["evento_id"],)).fetchone()
            if ev:
                dif = (date.fromisoformat(ev["fecha"]) - _local(ahora_utc).date()).days
                titulo = ("Hoy" if dif == 0 else "Mañana" if dif == 1 else f"En {dif} días") + \
                    (f" a las {ev['hora']}" if ev["hora"] else "")
            notify.publicar(con, titulo, r["texto"], r["caso_id"], usuario=r["usuario"],
                            push_titulo="Tienes un recordatorio", tipo="recordatorio")
            n += 1
    return n


def _olvidos(con: sqlite3.Connection, ahora_loc: datetime) -> int:
    if ahora_loc.weekday() >= 5 or not (HORARIO[0] <= ahora_loc.hour < HORARIO[1]):
        return 0
    dia, n = ahora_loc.date().isoformat(), 0
    umbral = {}

    def horas(usuario):
        if usuario not in umbral:
            umbral[usuario] = int(prefs.obtener(con, usuario)["datos"]["olvido_horas"]) if usuario else OLVIDO_DEFAULT_H
        return umbral[usuario]

    def una_vez(clave):
        return con.execute("INSERT OR IGNORE INTO olvidos_avisados(clave, dia) VALUES (?,?)", (clave, dia)).rowcount

    for c in con.execute(f"SELECT id, tipo, titulo, asignado_a, actualizado_en, "
                         f"(julianday('now')-julianday(actualizado_en))*24 AS h FROM casos "
                         f"WHERE estado IN {casos.ABIERTOS}").fetchall():
        lim = horas(c["asignado_a"])
        if lim and c["h"] >= lim and una_vez(f"caso:{c['id']}"):
            dias = int(c["h"] // 24)
            notify.publicar(con, f"Sin movimiento hace {dias} día{'s' if dias != 1 else ''}", c["titulo"][:140], c["id"],
                            usuario=c["asignado_a"], push_titulo="Tienes un pendiente sin cerrar", tipo="olvido")
            n += 1
    for s in con.execute("SELECT id, solicitante, accion, (julianday('now')-julianday(creado_en))*24 AS h "
                         "FROM solicitudes WHERE estado IN ('pending_approval','needs_clarification')").fetchall():
        lim = horas(s["solicitante"])
        if lim and s["h"] >= lim and una_vez(f"sol:{s['id']}"):
            nombre = "Ticket de respaldo" if s["accion"] == "ticket_respaldo" else f"Solicitud de {s['accion']}"
            notify.publicar(con, f"{nombre} sin aprobar", f"Solicitud {s['id'][:8]} espera aprobación.", None,
                            usuario=s["solicitante"], push_titulo="Tienes un pendiente sin cerrar", tipo="olvido")
            n += 1
    return n


def tick(con: sqlite3.Connection, momento: datetime | None = None) -> int:
    momento = (momento or ahora()).astimezone(TZ)
    return _vencidos(con, _utc(momento)) + _olvidos(con, momento)


def iniciar(path=None, cada: int = 60) -> threading.Event:
    """Hilo del servidor: revisa cada minuto. Usa su propia conexión SQLite."""
    parar = threading.Event()

    def loop():
        con = db.connect(path)
        while not parar.is_set():
            try:
                tick(con)
            except Exception:                         # nunca botar el planificador
                log.exception("tick de recordatorios falló")
            parar.wait(cada)
    threading.Thread(target=loop, name="recordatorios", daemon=True).start()
    return parar
