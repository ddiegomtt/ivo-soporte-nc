"""SQLite + FTS5. Espejo de solo lectura del inventario + cola de aprobaciones + auditoría."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager, nullcontext
from pathlib import Path

from app.config import settings

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS equipos (
    id INTEGER PRIMARY KEY,
    af TEXT,                 -- COM.../NTC.../OC...NC/32...
    serie TEXT,
    marca TEXT, modelo TEXT, estado TEXT, ubicacion TEXT,
    colaborador TEXT, correo TEXT, cargo TEXT, sede TEXT,
    fuente TEXT NOT NULL,    -- archivo/hoja de origen
    fila INTEGER,            -- fila en el Excel de origen (para escribir de vuelta)
    importado_en TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS ix_equipos_af ON equipos(af);
CREATE INDEX IF NOT EXISTS ix_equipos_serie ON equipos(serie);
CREATE INDEX IF NOT EXISTS ix_equipos_correo ON equipos(correo);

CREATE TABLE IF NOT EXISTS colaboradores (
    correo TEXT PRIMARY KEY, nombre TEXT NOT NULL, cargo TEXT, sede TEXT, vigente INTEGER DEFAULT 1
);

CREATE VIRTUAL TABLE IF NOT EXISTS equipos_fts USING fts5(
    af, serie, marca, modelo, colaborador, correo, content='equipos', content_rowid='id',
    tokenize="unicode61 remove_diacritics 2"
);
CREATE TRIGGER IF NOT EXISTS equipos_ai AFTER INSERT ON equipos BEGIN
  INSERT INTO equipos_fts(rowid, af, serie, marca, modelo, colaborador, correo)
  VALUES (new.id, new.af, new.serie, new.marca, new.modelo, new.colaborador, new.correo);
END;
CREATE TRIGGER IF NOT EXISTS equipos_ad AFTER DELETE ON equipos BEGIN
  INSERT INTO equipos_fts(equipos_fts, rowid, af, serie, marca, modelo, colaborador, correo)
  VALUES ('delete', old.id, old.af, old.serie, old.marca, old.modelo, old.colaborador, old.correo);
END;
CREATE TRIGGER IF NOT EXISTS equipos_au AFTER UPDATE ON equipos BEGIN
  INSERT INTO equipos_fts(equipos_fts, rowid, af, serie, marca, modelo, colaborador, correo)
  VALUES ('delete', old.id, old.af, old.serie, old.marca, old.modelo, old.colaborador, old.correo);
  INSERT INTO equipos_fts(rowid, af, serie, marca, modelo, colaborador, correo)
  VALUES (new.id, new.af, new.serie, new.marca, new.modelo, new.colaborador, new.correo);
END;

-- Importaciones de inventario desde el chat: nacen pendientes de aprobación (payload_hash SHA-256)
CREATE TABLE IF NOT EXISTS importaciones (
    id TEXT PRIMARY KEY, usuario TEXT NOT NULL, archivo TEXT NOT NULL, hoja TEXT, nombre TEXT,
    resumen_json TEXT NOT NULL, payload_hash TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'pending_approval', decidido_por TEXT, decidido_en TEXT,
    creado_en TEXT DEFAULT (datetime('now')));

CREATE TABLE IF NOT EXISTS solicitudes (
    id TEXT PRIMARY KEY,               -- ULID/UUID
    canal TEXT NOT NULL,               -- teams | windows | movil | api
    origen_ref TEXT,                   -- chatId/messageId o id de cliente
    solicitante TEXT NOT NULL,
    accion TEXT NOT NULL,              -- asignacion | cambio | devolucion | prestamo | ticket_respaldo
    payload_json TEXT NOT NULL,        -- JSON canónico
    payload_hash TEXT NOT NULL,        -- SHA-256 del JSON canónico
    estado TEXT NOT NULL DEFAULT 'pending_approval'
        CHECK (estado IN ('needs_clarification','pending_approval','approved','rejected','executed','failed')),
    motivo TEXT,
    creado_en TEXT DEFAULT (datetime('now')),
    resuelto_por TEXT, resuelto_en TEXT,
    ejecutado_en TEXT, resultado TEXT
);
CREATE INDEX IF NOT EXISTS ix_sol_estado ON solicitudes(estado);

CREATE TABLE IF NOT EXISTS auditoria (
    id INTEGER PRIMARY KEY, ts TEXT DEFAULT (datetime('now')),
    usuario TEXT, evento TEXT NOT NULL, solicitud_id TEXT, detalle TEXT
);

CREATE TABLE IF NOT EXISTS excel_acks (
    solicitud_id TEXT, op_index INTEGER, ok INTEGER, detalle TEXT, ts TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (solicitud_id, op_index)
);

CREATE TABLE IF NOT EXISTS ticket_envios (            -- resultado del agente Aranda del PC
    solicitud_id TEXT, op_index INTEGER, ok INTEGER, numero TEXT, detalle TEXT, ts TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (solicitud_id, op_index)
);

CREATE TABLE IF NOT EXISTS borradores (
    id TEXT PRIMARY KEY,
    usuario TEXT NOT NULL,             -- en qué Outlook se crea (agente de ese usuario)
    solicitud_id TEXT,                 -- NULL si se pidió directo desde chat/API
    plantilla TEXT NOT NULL,
    payload_json TEXT NOT NULL,        -- {asunto, cuerpo_html, para, cc, responder_en_hilo, hilo_asunto}
    estado TEXT NOT NULL DEFAULT 'pending' CHECK (estado IN ('pending','created','error')),
    detalle TEXT,
    creado_en TEXT DEFAULT (datetime('now')), actualizado_en TEXT
);
CREATE INDEX IF NOT EXISTS ix_borr_user ON borradores(usuario, estado);

-- Registro de trabajo: lo hecho y lo pendiente (correos, Teams, chat o manual)
CREATE TABLE IF NOT EXISTS casos (
    id TEXT PRIMARY KEY,
    tipo TEXT NOT NULL,                -- cuenta | ticket | cambio | asignacion | devolucion | prestamo | baja | otro
    titulo TEXT NOT NULL,
    detalle TEXT,                      -- extracto del correo (sin contraseñas ni RUT)
    solicitante TEXT,                  -- correo del remitente/afectado
    estado TEXT NOT NULL DEFAULT 'nuevo'
        CHECK (estado IN ('nuevo','en_curso','esperando','hecho','descartado')),
    prioridad TEXT NOT NULL DEFAULT 'normal' CHECK (prioridad IN ('baja','normal','alta','urgente')),
    asignado_a TEXT,
    origen TEXT NOT NULL,              -- correo | teams | chat | manual
    origen_ref TEXT,                   -- Internet-Message-ID
    conversacion TEXT,                 -- ConversationID de Outlook (agrupa el hilo)
    ticket_ref TEXT,                   -- n° de caso Aranda si se conoce
    solicitud_id TEXT,                 -- ticket de respaldo u otra solicitud ligada
    confianza REAL,
    creado_en TEXT DEFAULT (datetime('now')), actualizado_en TEXT DEFAULT (datetime('now')), cerrado_en TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_casos_ref ON casos(origen, origen_ref) WHERE origen_ref IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_casos_estado ON casos(estado);
CREATE INDEX IF NOT EXISTS ix_casos_conv ON casos(conversacion);
CREATE INDEX IF NOT EXISTS ix_casos_ticket ON casos(ticket_ref);

CREATE TABLE IF NOT EXISTS caso_eventos (
    id INTEGER PRIMARY KEY, caso_id TEXT NOT NULL, ts TEXT DEFAULT (datetime('now')),
    usuario TEXT, evento TEXT NOT NULL, detalle TEXT
);
CREATE INDEX IF NOT EXISTS ix_cev_caso ON caso_eventos(caso_id);

CREATE TABLE IF NOT EXISTS correos_vistos (message_id TEXT PRIMARY KEY, caso_id TEXT, ts TEXT DEFAULT (datetime('now')));

CREATE TABLE IF NOT EXISTS notificaciones (
    id INTEGER PRIMARY KEY, ts TEXT DEFAULT (datetime('now')),
    usuario TEXT,                      -- NULL = todo el equipo de soporte
    caso_id TEXT, tipo TEXT, titulo TEXT NOT NULL, cuerpo TEXT
);

CREATE TABLE IF NOT EXISTS push_subs (
    endpoint TEXT PRIMARY KEY, usuario TEXT NOT NULL, p256dh TEXT NOT NULL, auth TEXT NOT NULL,
    creado_en TEXT DEFAULT (datetime('now'))
);

-- App nativa iPhone/Android: token de push de Expo (APNs/FCM) por celular
CREATE TABLE IF NOT EXISTS expo_tokens (
    token TEXT PRIMARY KEY, usuario TEXT NOT NULL, plataforma TEXT, creado_en TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS preferencias (
    usuario TEXT PRIMARY KEY, datos TEXT NOT NULL, actualizado_en TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS teams_cursor (chat_id TEXT PRIMARY KEY, last_modified TEXT);

-- Usuarios y claves (app/usuarios.py). Clave = HMAC-SHA256 con pepper local; nunca en claro.
CREATE TABLE IF NOT EXISTS usuarios (
    upn TEXT PRIMARY KEY, nombre TEXT, rol TEXT NOT NULL DEFAULT 'usuario' CHECK (rol IN ('admin','usuario')),
    scopes TEXT NOT NULL, activo INTEGER NOT NULL DEFAULT 1,
    creado_en TEXT DEFAULT (datetime('now')), actualizado_en TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS claves (               -- una por dispositivo (PC, celular, agentes)
    id TEXT PRIMARY KEY, upn TEXT NOT NULL REFERENCES usuarios(upn), hash TEXT NOT NULL UNIQUE, fin TEXT,
    etiqueta TEXT, activa INTEGER NOT NULL DEFAULT 1, creado_en TEXT DEFAULT (datetime('now')), ultimo_uso TEXT
);
CREATE INDEX IF NOT EXISTS ix_claves_upn ON claves(upn);
CREATE TABLE IF NOT EXISTS codigos (hash TEXT PRIMARY KEY, upn TEXT NOT NULL, etiqueta TEXT, vence TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS respaldo_2fa (hash TEXT PRIMARY KEY, upn TEXT NOT NULL, usado TEXT);
-- Invitaciones (crear contraseña) y restablecimientos: URL de un solo uso con vencimiento
-- Ajustes del servidor editables desde el panel (secretos cifrados con la llave del pepper)
-- Procedimientos que propone la IA externa al toparse con algo fuera de la Guía; valen solo cuando un humano los aprueba
CREATE TABLE IF NOT EXISTS procedimientos (id TEXT PRIMARY KEY, titulo TEXT NOT NULL, cuando TEXT, pasos TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'propuesto' CHECK (estado IN ('propuesto','aprobado','descartado')),
    propuesto_por TEXT, aprobado_por TEXT, creado_en TEXT DEFAULT (datetime('now')));

CREATE TABLE IF NOT EXISTS ajustes (clave TEXT PRIMARY KEY, valor TEXT NOT NULL, actualizado_en TEXT DEFAULT (datetime('now')));

CREATE TABLE IF NOT EXISTS invitaciones (hash TEXT PRIMARY KEY, upn TEXT NOT NULL, tipo TEXT NOT NULL, vence TEXT NOT NULL,
    creado_por TEXT, creado_en TEXT DEFAULT (datetime('now')));

-- Agenda y recordatorios (app/recordatorios.py)
CREATE TABLE IF NOT EXISTS eventos (
    id TEXT PRIMARY KEY, usuario TEXT NOT NULL, caso_id TEXT, titulo TEXT NOT NULL,
    fecha TEXT NOT NULL, hora TEXT,                  -- hora local (America/Santiago)
    estado TEXT NOT NULL DEFAULT 'agendado' CHECK (estado IN ('agendado','cancelado')),
    creado_en TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS recordatorios (
    id TEXT PRIMARY KEY, usuario TEXT NOT NULL, caso_id TEXT, evento_id TEXT, texto TEXT NOT NULL,
    cuando TEXT NOT NULL,                            -- UTC 'YYYY-MM-DD HH:MM:SS' (comparable con datetime('now'))
    tipo TEXT NOT NULL CHECK (tipo IN ('manual','evento')),
    estado TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente','enviado','cancelado')),
    creado_en TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS ix_rec_cuando ON recordatorios(estado, cuando);
CREATE TABLE IF NOT EXISTS busquedas_correo (id TEXT PRIMARY KEY, usuario TEXT NOT NULL, consulta TEXT NOT NULL,
    estado TEXT NOT NULL, resultado TEXT, creado_en TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS consultas_ad (id TEXT PRIMARY KEY, usuario TEXT NOT NULL, consulta TEXT NOT NULL,
    estado TEXT NOT NULL, resultado TEXT, creado_en TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS equipos_pc (usuario TEXT NOT NULL, equipo TEXT NOT NULL, datos TEXT NOT NULL,
    actualizado_en TEXT DEFAULT (datetime('now')), PRIMARY KEY (usuario, equipo));
CREATE TABLE IF NOT EXISTS olvidos_avisados (clave TEXT NOT NULL, dia TEXT NOT NULL, PRIMARY KEY (clave, dia));
"""


class _Resultado:
    """Filas ya leídas dentro del candado: se pueden recorrer fuera de él sin tocar la conexión."""
    __slots__ = ("_filas", "rowcount", "lastrowid", "description")

    def __init__(self, cur: sqlite3.Cursor):
        self._filas = cur.fetchall()
        self.rowcount, self.lastrowid, self.description = cur.rowcount, cur.lastrowid, cur.description

    def fetchone(self):
        return self._filas[0] if self._filas else None

    def fetchall(self):
        return list(self._filas)

    def __iter__(self):
        return iter(self._filas)


class Conexion:
    """Una conexión SQLite compartida por los hilos de FastAPI. sqlite3 no admite usar la misma conexión desde
    varios hilos a la vez (InterfaceError «bad parameter or other API misuse» con peticiones en paralelo), así
    que cada sentencia, y cada transacción completa de tx(), se ejecuta con un candado reentrante."""

    def __init__(self, con: sqlite3.Connection):
        self._con = con
        self._lock = threading.RLock()

    def execute(self, sql: str, params=()) -> _Resultado:
        with self._lock:
            return _Resultado(self._con.execute(sql, params))

    def executemany(self, sql: str, seq) -> _Resultado:
        with self._lock:
            return _Resultado(self._con.executemany(sql, seq))

    def executescript(self, sql: str):
        with self._lock:
            return self._con.executescript(sql)

    def __getattr__(self, nombre):                     # iterdump, close, row_factory, total_changes...
        return getattr(self._con, nombre)


def connect(path: Path | None = None) -> Conexion:
    path = path or settings.db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    _migrar(con)
    return Conexion(con)


# Columnas nuevas en tablas que ya existen en bases instaladas (CREATE IF NOT EXISTS no las agrega)
_COLUMNAS = {"usuarios": {"totp_secreto": "TEXT", "totp_activo": "INTEGER NOT NULL DEFAULT 0",
                          "totp_ultimo": "INTEGER NOT NULL DEFAULT 0", "pass_hash": "TEXT",
                          "pass_cambiada": "TEXT", "telefono": "TEXT"},
             # procedimiento de punta a punta (app/flujos.py): qué flujo, en qué paso y sus datos (sin RUT)
             "casos": {"flujo": "TEXT", "paso": "TEXT", "flujo_datos": "TEXT",
                       # requerimiento | consulta | seguimiento (app/classifier.NATURALEZAS); NULL = antes de v0.24
                       "naturaleza": "TEXT"}}


def _migrar(con: sqlite3.Connection) -> None:
    for tabla, cols in _COLUMNAS.items():
        existentes = {r[1] for r in con.execute(f"PRAGMA table_info({tabla})")}
        for col, tipo in cols.items():
            if col not in existentes:
                con.execute(f"ALTER TABLE {tabla} ADD COLUMN {col} {tipo}")


@contextmanager
def tx(con: sqlite3.Connection):
    with getattr(con, "_lock", None) or nullcontext():   # ningún otro hilo se cuela en medio de la transacción
        con.execute("BEGIN IMMEDIATE")
        try:
            yield con
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise


def audit(con: sqlite3.Connection, usuario: str, evento: str, solicitud_id: str | None = None, detalle: str = "") -> None:
    from app.security import sanitize

    con.execute("INSERT INTO auditoria(usuario, evento, solicitud_id, detalle) VALUES (?,?,?,?)",
                (usuario, evento, solicitud_id, sanitize(detalle)))
