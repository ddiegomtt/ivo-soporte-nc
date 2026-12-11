"""Usuarios, claves por dispositivo y vinculación (panel de administración).

- Una persona tiene varias claves: una por dispositivo (PC, celular, agentes de Windows). Rotar o revocar
  una no corta las demás.
- Las claves se guardan como HMAC-SHA256 con un «pepper» local (data/secrets/pepper): ni la base ni sus
  respaldos contienen claves usables. Una clave nueva se muestra UNA sola vez.
- Vincular un dispositivo: el panel genera un código de un solo uso (10 min); el dispositivo lo canjea por
  su propia clave sin que nadie la escriba ni la vea.
- Al primer arranque se migran las claves de JARVIS_API_KEYS (.env); desde ahí manda la base.
- Aprobador = permiso «aprobar». Admin = gestiona usuarios. Cada cambio queda en auditoria (admin:*)."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path

from app import db
from app.config import settings
from app.security import DEFAULT_SCOPES, SCOPES, _parse_keys_raw

ROLES = ("admin", "usuario")
MIN_CLAVE = 20
CODIGO_MIN = 10
_ALFA = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"          # sin 0/O/1/I/L: se dicta y se escribe fácil
_UPN = re.compile(r"^[a-z0-9._%+-]+(@[a-z0-9.-]+\.[a-z]{2,})?$")


class UsuarioError(ValueError):
    pass


def _pepper(data_dir: Path | None = None) -> bytes:
    p = (data_dir or settings.data_dir) / "secrets" / "pepper"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(secrets.token_bytes(32))
    return p.read_bytes()


def nueva_clave() -> str:
    return "ivo_" + secrets.token_urlsafe(24)


def _limpio(s, n: int = 80) -> str:
    return re.sub(r"[\x00-\x1f<>]", "", str(s or "")).strip()[:n]


class Store:
    """Fuente de verdad de usuarios. security._lookup la consulta en cada petición."""

    def __init__(self, con: sqlite3.Connection, data_dir: Path | None = None):
        self.con, self._pep = con, _pepper(data_dir)
        self._uso: dict[str, float] = {}
        self._lock = threading.Lock()
        self._fallos: list[float] = []

    def hash(self, clave: str) -> str:
        return hmac.new(self._pep, clave.encode(), hashlib.sha256).hexdigest()

    def activo(self) -> bool:
        return self.con.execute("SELECT 1 FROM usuarios LIMIT 1").fetchone() is not None

    # --- autenticación ---------------------------------------------------------------
    def buscar(self, clave: str) -> tuple[str, frozenset[str]] | None:
        if not clave:
            return None
        h = self.hash(clave)
        r = self.con.execute("SELECT u.upn, u.scopes, k.id FROM claves k JOIN usuarios u ON u.upn=k.upn "
                             "WHERE k.hash=? AND k.activa=1 AND u.activo=1", (h,)).fetchone()
        if not r:
            return None
        ahora = time.monotonic()
        with self._lock:                               # último uso: a lo más una escritura por minuto
            if ahora - self._uso.get(r["id"], 0) > 60:
                self._uso[r["id"]] = ahora
                self.con.execute("UPDATE claves SET ultimo_uso=datetime('now') WHERE id=?", (r["id"],))
        return r["upn"], frozenset(filter(None, r["scopes"].split(",")))

    def clave_id(self, clave: str) -> str | None:
        r = self.con.execute("SELECT id FROM claves WHERE hash=?", (self.hash(clave),)).fetchone()
        return r["id"] if r else None

    def es_admin(self, upn: str) -> bool:
        r = self.con.execute("SELECT rol FROM usuarios WHERE upn=? AND activo=1", (upn,)).fetchone()
        return bool(r and r["rol"] == "admin")

    def es_activo(self, upn: str) -> bool:
        return self.con.execute("SELECT 1 FROM usuarios WHERE upn=? AND activo=1", (upn,)).fetchone() is not None

    def es_aprobador(self, upn: str) -> bool:
        r = self.con.execute("SELECT scopes FROM usuarios WHERE upn=? AND activo=1", (upn,)).fetchone()
        return bool(r and "aprobar" in r["scopes"].split(","))

    # --- claves ----------------------------------------------------------------------
    def _guardar_clave(self, upn: str, clave: str, etiqueta: str) -> str:
        kid = secrets.token_hex(5)
        self.con.execute("INSERT INTO claves(id, upn, hash, fin, etiqueta) VALUES (?,?,?,?,?)",
                         (kid, upn, self.hash(clave), clave[-4:], _limpio(etiqueta, 60) or "Dispositivo"))
        return kid

    def _clave_ok(self, clave: str | None) -> str:
        clave = clave or nueva_clave()
        if len(clave) < MIN_CLAVE or re.search(r"[\s,:]", clave):
            raise UsuarioError(f"La clave debe tener al menos {MIN_CLAVE} caracteres, sin espacios, comas ni «:»")
        if self.con.execute("SELECT 1 FROM claves WHERE hash=?", (self.hash(clave),)).fetchone():
            raise UsuarioError("Esa clave ya está en uso")
        return clave

    def emitir_clave(self, quien: str, upn: str, etiqueta: str, clave: str | None = None) -> tuple[str, str]:
        """Clave nueva para un dispositivo. Devuelve (id, clave en claro: mostrar una vez)."""
        self.obtener(upn)
        clave = self._clave_ok(clave)
        with db.tx(self.con):
            kid = self._guardar_clave(upn, clave, etiqueta)
            db.audit(self.con, quien, "admin:clave_nueva" if quien != upn else "clave_propia",
                     detalle=f"{upn} · {etiqueta} · …{clave[-4:]}")
        return kid, clave

    def rotar(self, quien: str, kid: str, clave: str | None = None, etiqueta: str | None = None) -> str:
        """Reemplaza una clave existente (mismo dispositivo); la anterior deja de servir al instante."""
        r = self.con.execute("SELECT upn, etiqueta FROM claves WHERE id=? AND activa=1", (kid,)).fetchone()
        if not r:
            raise UsuarioError("La clave no existe")
        clave = self._clave_ok(clave)
        with db.tx(self.con):
            self.con.execute("UPDATE claves SET hash=?, fin=?, etiqueta=coalesce(?, etiqueta), creado_en=datetime('now') "
                             "WHERE id=?", (self.hash(clave), clave[-4:], _limpio(etiqueta, 60) or None, kid))
            db.audit(self.con, quien, "admin:clave_rotada" if quien != r["upn"] else "clave_propia",
                     detalle=f"{r['upn']} · {r['etiqueta']} · …{clave[-4:]}")
        return clave

    def revocar(self, quien: str, kid: str) -> None:
        r = self.con.execute("SELECT upn, etiqueta FROM claves WHERE id=? AND activa=1", (kid,)).fetchone()
        if not r:
            raise UsuarioError("La clave no existe")
        with db.tx(self.con):
            self.con.execute("UPDATE claves SET activa=0 WHERE id=?", (kid,))
            db.audit(self.con, quien, "admin:clave_revocada", detalle=f"{r['upn']} · {r['etiqueta']}")

    def claves_de(self, upn: str) -> list[dict]:
        return [dict(r) for r in self.con.execute(
            "SELECT id, etiqueta, fin, creado_en, ultimo_uso FROM claves WHERE upn=? AND activa=1 ORDER BY creado_en",
            (upn,))]

    # --- vinculación con código --------------------------------------------------------
    def codigo(self, quien: str, upn: str, etiqueta: str = "") -> dict:
        self.obtener(upn)
        cod = "".join(secrets.choice(_ALFA) for _ in range(8))
        with db.tx(self.con):
            self.con.execute("DELETE FROM codigos WHERE vence < datetime('now')")
            self.con.execute("INSERT INTO codigos(hash, upn, etiqueta, vence) VALUES (?,?,?,datetime('now', ?))",
                             (self.hash("cod:" + cod), upn, _limpio(etiqueta, 60), f"+{CODIGO_MIN} minutes"))
            db.audit(self.con, quien, "admin:codigo_vinculacion", detalle=f"{upn} · {etiqueta}")
        return {"codigo": f"{cod[:4]}-{cod[4:]}", "minutos": CODIGO_MIN}

    def canjear(self, codigo: str, etiqueta: str = "") -> tuple[str, str]:
        """Código de un solo uso -> clave del dispositivo. Frena fuerza bruta: 10 fallos por minuto en total."""
        ahora = time.monotonic()
        with self._lock:
            self._fallos = [t for t in self._fallos if ahora - t < 60]
            if len(self._fallos) >= 10:
                raise UsuarioError("Demasiados intentos. Espera un minuto.")
        cod = re.sub(r"[^A-Z0-9]", "", codigo.upper())
        with db.tx(self.con):
            r = self.con.execute("SELECT hash, upn, etiqueta FROM codigos WHERE hash=? AND vence >= datetime('now')",
                                 (self.hash("cod:" + cod),)).fetchone()
            if not r:
                with self._lock:
                    self._fallos.append(ahora)
                raise UsuarioError("Código inválido o vencido")
            self.con.execute("DELETE FROM codigos WHERE hash=?", (r["hash"],))
            u = self.con.execute("SELECT activo FROM usuarios WHERE upn=?", (r["upn"],)).fetchone()
            if not u or not u["activo"]:
                raise UsuarioError("Usuario desactivado")
            clave = nueva_clave()
            etq = r["etiqueta"] or _limpio(etiqueta, 60) or "Dispositivo vinculado"
            self._guardar_clave(r["upn"], clave, etq)
            db.audit(self.con, r["upn"], "admin:dispositivo_vinculado", detalle=f"{r['upn']} · {etq}")
        return r["upn"], clave

    # --- migración desde .env --------------------------------------------------------
    def migrar_env(self, raw: str, aprobadores: list[str], admins: list[str]) -> int:
        if self.activo() or not raw.strip():
            return 0
        entradas = _parse_keys_raw(raw)
        humanos = [u for u, _, sc in entradas if "agente" not in sc]
        admins = admins or humanos[:1]                  # sin JARVIS_ADMINS: el primero de la lista
        with db.tx(self.con):
            for upn, clave, sc in entradas:
                sc = set(sc)
                if upn in aprobadores:
                    sc.add("aprobar")
                elif aprobadores:
                    sc.discard("aprobar")
                if not self.con.execute("SELECT 1 FROM usuarios WHERE upn=?", (upn,)).fetchone():
                    self.con.execute("INSERT INTO usuarios(upn, rol, scopes) VALUES (?,?,?)",
                                     (upn, "admin" if upn in admins else "usuario", ",".join(sorted(sc))))
                self._guardar_clave(upn, clave, "Clave del .env (rotar)")
            db.audit(self.con, "sistema", "admin:migracion_env", detalle=f"{len(entradas)} claves desde .env")
        return len(entradas)

    # --- usuarios ----------------------------------------------------------------------
    def listar(self) -> list[dict]:
        rows = self.con.execute("SELECT upn, nombre, rol, scopes, activo, creado_en, actualizado_en FROM usuarios "
                                "ORDER BY activo DESC, rol, upn").fetchall()
        return [{**dict(r), "scopes": sorted(filter(None, r["scopes"].split(","))), "activo": bool(r["activo"]),
                 "claves": self.claves_de(r["upn"])} for r in rows]

    def obtener(self, upn: str) -> dict:
        for u in self.listar():
            if u["upn"] == upn:
                return u
        raise UsuarioError("El usuario no existe")

    @staticmethod
    def _scopes(scopes) -> str:
        sc = set(scopes if scopes is not None else DEFAULT_SCOPES)
        if sc - SCOPES:
            raise UsuarioError(f"Permiso desconocido: {', '.join(sorted(sc - SCOPES))}")
        if not sc:
            raise UsuarioError("Asigna al menos un permiso")
        return ",".join(sorted(sc))

    def crear(self, admin: str, upn: str, nombre: str = "", scopes=None, rol: str = "usuario") -> dict:
        upn = upn.strip().lower()
        if not _UPN.match(upn):
            raise UsuarioError("Usuario inválido: usa el correo (ej. nombre.apellido@aiep.cl)")
        if rol not in ROLES:
            raise UsuarioError("Rol inválido")
        if self.con.execute("SELECT 1 FROM usuarios WHERE upn=?", (upn,)).fetchone():
            raise UsuarioError("Ese usuario ya existe")
        sc = self._scopes(scopes)
        with db.tx(self.con):
            self.con.execute("INSERT INTO usuarios(upn, nombre, rol, scopes) VALUES (?,?,?,?)",
                             (upn, _limpio(nombre), rol, sc))
            db.audit(self.con, admin, "admin:crear_usuario", detalle=f"{upn} · {rol} · {sc}")
        return self.obtener(upn)

    def _admins_activos(self, excepto: str) -> int:
        return self.con.execute("SELECT count(*) FROM usuarios WHERE rol='admin' AND activo=1 AND upn<>?",
                                (excepto,)).fetchone()[0]

    def actualizar(self, admin: str, upn: str, *, nombre=None, scopes=None, rol=None, activo=None) -> dict:
        u = self.obtener(upn)
        if rol is not None and rol not in ROLES:
            raise UsuarioError("Rol inválido")
        quita_admin = u["rol"] == "admin" and (rol == "usuario" or activo is False)
        if quita_admin and not self._admins_activos(upn):
            raise UsuarioError("Debe quedar al menos un administrador activo")
        sets, args, cambios = [], [], []
        if nombre is not None:
            sets.append("nombre=?"); args.append(_limpio(nombre)); cambios.append("nombre")
        if scopes is not None:
            sc = self._scopes(scopes); sets.append("scopes=?"); args.append(sc); cambios.append("permisos=" + sc)
        if rol is not None:
            sets.append("rol=?"); args.append(rol); cambios.append("rol=" + rol)
        if activo is not None:
            sets.append("activo=?"); args.append(int(bool(activo))); cambios.append("activo" if activo else "desactivado")
        if not sets:
            return u
        with db.tx(self.con):
            self.con.execute(f"UPDATE usuarios SET {', '.join(sets)}, actualizado_en=datetime('now') WHERE upn=?",
                             (*args, upn))
            db.audit(self.con, admin, "admin:editar_usuario", detalle=f"{upn} · {', '.join(cambios)}")
        return self.obtener(upn)

    def bitacora(self, limite: int = 100) -> list[dict]:
        rows = self.con.execute("SELECT ts, usuario, evento, detalle FROM auditoria WHERE evento LIKE 'admin:%' "
                                "OR evento='clave_propia' ORDER BY id DESC LIMIT ?", (limite,)).fetchall()
        return [dict(r) for r in rows]
