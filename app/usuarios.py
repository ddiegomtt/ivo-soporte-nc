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

import argon2

from app import db, dosfa
from app.config import settings
from app.security import DEFAULT_SCOPES, SCOPES, _parse_keys_raw

ROLES = ("admin", "usuario")
MIN_PASS = 12
INVITACION_H = 72
URL_BASE = os.getenv("IVO_URL", "https://ivo.lan").rstrip("/")
_PH = argon2.PasswordHasher()                     # argon2id, parámetros recomendados (RFC 9106)
MIN_CLAVE = 20
CODIGO_MIN = 10
_ALFA = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"          # sin 0/O/1/I/L: se dicta y se escribe fácil
_UPN = re.compile(r"^[a-z0-9._%+-]+(@[a-z0-9.-]+\.[a-z]{2,})?$")


class UsuarioError(ValueError):
    pass


class Requiere2FA(UsuarioError):
    """Falta o no vale el código de 6 dígitos de la app autenticadora."""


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
        self._f = dosfa.fernet(self._pep)
        self._verif: dict[str, float] = {}             # id de clave -> hasta cuándo vale la verificación 2FA
        self._fallos2fa: dict[str, list[float]] = {}
        self._fallos_login: dict[str, list[float]] = {}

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

    def canjear(self, codigo: str, etiqueta: str = "", otp: str = "") -> tuple[str, str]:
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
            if self.tiene_2fa(r["upn"]) and not self._otp_ok(r["upn"], otp):
                raise Requiere2FA("2fa_requerido")       # el código de vinculación sigue válido para reintentar
            self.con.execute("DELETE FROM codigos WHERE hash=?", (r["hash"],))
            u = self.con.execute("SELECT activo FROM usuarios WHERE upn=?", (r["upn"],)).fetchone()
            if not u or not u["activo"]:
                raise UsuarioError("Usuario desactivado")
            clave = nueva_clave()
            etq = r["etiqueta"] or _limpio(etiqueta, 60) or "Dispositivo vinculado"
            self._guardar_clave(r["upn"], clave, etq)
            db.audit(self.con, r["upn"], "admin:dispositivo_vinculado", detalle=f"{r['upn']} · {etq}")
        return r["upn"], clave

    # --- verificación en dos pasos (TOTP) ------------------------------------------------
    def tiene_2fa(self, upn: str) -> bool:
        r = self.con.execute("SELECT totp_activo FROM usuarios WHERE upn=?", (upn,)).fetchone()
        return bool(r and r["totp_activo"])

    def _otp_ok(self, upn: str, otp: str) -> bool:
        """TOTP o código de respaldo. Máx. 5 fallos por usuario cada 5 min."""
        if not otp:
            return False
        ahora = time.monotonic()
        with self._lock:
            f = [t for t in self._fallos2fa.get(upn, []) if ahora - t < 300]
            self._fallos2fa[upn] = f
            if len(f) >= 5:
                raise UsuarioError("Demasiados códigos incorrectos. Espera 5 minutos.")
        r = self.con.execute("SELECT totp_secreto, totp_ultimo FROM usuarios WHERE upn=?", (upn,)).fetchone()
        sec = r and r["totp_secreto"] and dosfa.descifrar(self._f, r["totp_secreto"])
        if sec:
            c = dosfa.verificar(sec, otp, r["totp_ultimo"])
            if c is not None:
                self.con.execute("UPDATE usuarios SET totp_ultimo=? WHERE upn=?", (c, upn))
                return True
        cod = re.sub(r"[^A-Z0-9]", "", otp.upper())
        if len(cod) == 8 and self.con.execute(
                "UPDATE respaldo_2fa SET usado=datetime('now') WHERE hash=? AND upn=? AND usado IS NULL",
                (self.hash("resp:" + cod), upn)).rowcount:
            db.audit(self.con, upn, "admin:2fa_respaldo_usado", detalle=upn)
            return True
        with self._lock:
            self._fallos2fa[upn].append(ahora)
        return False

    def exigir_2fa(self, upn: str, clave: str, otp: str = "") -> None:
        """Para acciones sensibles. Sin 2FA activado no pide nada. Un código válido deja verificada esta clave
        (este dispositivo) por 10 min."""
        if not self.tiene_2fa(upn):
            return
        kid = self.clave_id(clave) or "env"
        ahora = time.monotonic()
        if self._verif.get(kid, 0) > ahora:
            return
        if not self._otp_ok(upn, otp):
            raise Requiere2FA("2fa_requerido")
        self._verif[kid] = ahora + dosfa.GRACIA_S

    def iniciar_2fa(self, upn: str) -> dict:
        if self.tiene_2fa(upn):
            raise UsuarioError("La verificación en dos pasos ya está activa")
        sec = dosfa.nuevo_secreto()
        self.con.execute("UPDATE usuarios SET totp_secreto=?, totp_ultimo=0 WHERE upn=?", (dosfa.cifrar(self._f, sec), upn))
        u = dosfa.uri(sec, upn)
        return {"secreto": " ".join(sec[i:i + 4] for i in range(0, len(sec), 4)), "uri": u, "qr_svg": dosfa.qr_svg(u)}

    def confirmar_2fa(self, upn: str, otp: str) -> list[str]:
        r = self.con.execute("SELECT totp_secreto, totp_activo FROM usuarios WHERE upn=?", (upn,)).fetchone()
        if not r or not r["totp_secreto"] or r["totp_activo"]:
            raise UsuarioError("Primero escanea el código QR")
        sec = dosfa.descifrar(self._f, r["totp_secreto"])
        c = dosfa.verificar(sec, otp, 0) if sec else None
        if c is None:
            raise UsuarioError("El código no coincide. Revisa la hora del teléfono e intenta con el siguiente.")
        codigos = dosfa.respaldo()
        with db.tx(self.con):
            self.con.execute("UPDATE usuarios SET totp_activo=1, totp_ultimo=? WHERE upn=?", (c, upn))
            self.con.execute("DELETE FROM respaldo_2fa WHERE upn=?", (upn,))
            for cod in codigos:
                self.con.execute("INSERT INTO respaldo_2fa(hash, upn) VALUES (?,?)",
                                 (self.hash("resp:" + cod.replace("-", "")), upn))
            db.audit(self.con, upn, "admin:2fa_activado", detalle=upn)
        return codigos

    def quitar_2fa(self, quien: str, upn: str) -> None:
        """Desactiva el 2FA (propio o, si es admin, de otro usuario que perdió el teléfono)."""
        self.obtener(upn)
        with db.tx(self.con):
            self.con.execute("UPDATE usuarios SET totp_secreto=NULL, totp_activo=0, totp_ultimo=0 WHERE upn=?", (upn,))
            self.con.execute("DELETE FROM respaldo_2fa WHERE upn=?", (upn,))
            db.audit(self.con, quien, "admin:2fa_restablecido" if quien != upn else "admin:2fa_desactivado", detalle=upn)

    def respaldos_restantes(self, upn: str) -> int:
        return self.con.execute("SELECT count(*) FROM respaldo_2fa WHERE upn=? AND usado IS NULL", (upn,)).fetchone()[0]

    # --- contraseña, invitaciones e inicio de sesión ------------------------------------
    def invitar(self, quien: str, upn: str, tipo: str = "invitacion", horas: int = INVITACION_H) -> dict:
        """URL de un solo uso para crear (o restablecer) la contraseña. Invalida invitaciones anteriores."""
        u = self.obtener(upn)
        if not u["activo"]:
            raise UsuarioError("El usuario está desactivado")
        token = secrets.token_urlsafe(32)
        with db.tx(self.con):
            self.con.execute("DELETE FROM invitaciones WHERE upn=? OR vence < datetime('now')", (upn,))
            self.con.execute("INSERT INTO invitaciones(hash, upn, tipo, vence, creado_por) VALUES (?,?,?,datetime('now', ?),?)",
                             (self.hash("inv:" + token), upn, tipo, f"+{int(horas)} hours", quien))
            db.audit(self.con, quien, f"admin:{tipo}", detalle=f"{upn} · {horas} h")
        return {"url": f"{URL_BASE}/?invitacion={token}", "horas": horas, "tipo": tipo}

    def tiene_pass(self, upn: str) -> bool:
        r = self.con.execute("SELECT pass_hash FROM usuarios WHERE upn=?", (upn,)).fetchone()
        return bool(r and r["pass_hash"])

    def ver_invitacion(self, token: str) -> dict:
        r = self.con.execute("SELECT i.upn, i.tipo, u.nombre, u.totp_activo FROM invitaciones i JOIN usuarios u ON "
                             "u.upn=i.upn WHERE i.hash=? AND i.vence >= datetime('now') AND u.activo=1",
                             (self.hash("inv:" + token),)).fetchone()
        if not r:
            raise UsuarioError("La invitación no existe o ya venció. Pide una nueva al administrador.")
        return {"upn": r["upn"], "nombre": r["nombre"] or "", "tipo": r["tipo"], "dosfa": bool(r["totp_activo"])}

    @staticmethod
    def _politica(upn: str, pw: str) -> None:
        local = upn.split("@")[0].lower()
        if len(pw) < MIN_PASS:
            raise UsuarioError(f"La contraseña debe tener al menos {MIN_PASS} caracteres")
        if local and local in pw.lower() or pw.lower() in ("ivosoporte123", "contraseña1234"):
            raise UsuarioError("La contraseña no puede contener tu usuario")
        if len(set(pw)) < 6:
            raise UsuarioError("La contraseña es demasiado simple")

    def aceptar_invitacion(self, token: str, password: str, etiqueta: str = "") -> tuple[str, str]:
        """Crea la contraseña (argon2id) y entrega la clave de sesión de este dispositivo."""
        inv = self.ver_invitacion(token)
        self._politica(inv["upn"], password)
        clave = nueva_clave()
        with db.tx(self.con):
            if not self.con.execute("DELETE FROM invitaciones WHERE hash=?", (self.hash("inv:" + token),)).rowcount:
                raise UsuarioError("La invitación ya se usó")
            self.con.execute("UPDATE usuarios SET pass_hash=?, pass_cambiada=datetime('now') WHERE upn=?",
                             (_PH.hash(password), inv["upn"]))
            self._guardar_clave(inv["upn"], clave, _limpio(etiqueta, 60) or "Sesión")
            db.audit(self.con, inv["upn"], "admin:contrasena_creada", detalle=inv["upn"])
        return inv["upn"], clave

    def login(self, upn: str, password: str, otp: str = "", etiqueta: str = "") -> tuple[str, bool]:
        """Correo + contraseña (+ código de la app si tiene 2FA). Devuelve (clave de sesión, debe_configurar_2fa).
        Errores genéricos para no revelar si el usuario existe; 5 fallos por usuario cada 5 min."""
        upn = (upn or "").strip().lower()
        ahora = time.monotonic()
        with self._lock:
            f = [t for t in self._fallos_login.get(upn, []) if ahora - t < 300]
            self._fallos_login[upn] = f
            if len(f) >= 5:
                raise UsuarioError("Demasiados intentos. Espera 5 minutos.")
        r = self.con.execute("SELECT pass_hash, activo FROM usuarios WHERE upn=?", (upn,)).fetchone()
        ok = False
        try:
            ok = bool(r and r["pass_hash"] and r["activo"] and _PH.verify(r["pass_hash"], password))
        except argon2.exceptions.VerificationError:
            ok = False
        if not r or not r["pass_hash"]:
            _PH.hash("x" * 12)                            # mismo costo aunque el usuario no exista
        if not ok:
            with self._lock:
                self._fallos_login[upn].append(ahora)
            raise UsuarioError("Correo o contraseña incorrectos")
        if self.tiene_2fa(upn) and not self._otp_ok(upn, otp):
            raise Requiere2FA("2fa_requerido")
        if _PH.check_needs_rehash(r["pass_hash"]):
            self.con.execute("UPDATE usuarios SET pass_hash=? WHERE upn=?", (_PH.hash(password), upn))
        clave = nueva_clave()
        with db.tx(self.con):
            self._guardar_clave(upn, clave, _limpio(etiqueta, 60) or "Sesión")
            db.audit(self.con, upn, "admin:inicio_sesion", detalle=f"{upn} · {etiqueta}")
        with self._lock:
            self._fallos_login.pop(upn, None)
        return clave, not self.tiene_2fa(upn)

    def cambiar_password(self, upn: str, actual: str, nueva: str) -> None:
        r = self.con.execute("SELECT pass_hash FROM usuarios WHERE upn=?", (upn,)).fetchone()
        try:
            if not (r and r["pass_hash"] and _PH.verify(r["pass_hash"], actual)):
                raise UsuarioError("La contraseña actual no coincide")
        except argon2.exceptions.VerificationError:
            raise UsuarioError("La contraseña actual no coincide") from None
        self._politica(upn, nueva)
        with db.tx(self.con):
            self.con.execute("UPDATE usuarios SET pass_hash=?, pass_cambiada=datetime('now') WHERE upn=?",
                             (_PH.hash(nueva), upn))
            db.audit(self.con, upn, "admin:contrasena_cambiada", detalle=upn)

    def salir(self, clave: str) -> None:
        kid = self.clave_id(clave)
        if kid:
            self.con.execute("UPDATE claves SET activa=0 WHERE id=?", (kid,))
            self._verif.pop(kid, None)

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
        rows = self.con.execute("SELECT upn, nombre, rol, scopes, activo, totp_activo, pass_hash IS NOT NULL AS con_pass, telefono, "
                                "creado_en, actualizado_en FROM usuarios "
                                "ORDER BY activo DESC, rol, upn").fetchall()
        return [{**dict(r), "scopes": sorted(filter(None, r["scopes"].split(","))), "activo": bool(r["activo"]),
                 "dosfa": bool(r["totp_activo"]), "con_pass": bool(r["con_pass"]), "claves": self.claves_de(r["upn"])} for r in rows]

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

    def actualizar(self, admin: str, upn: str, *, nombre=None, scopes=None, rol=None, activo=None, telefono=None) -> dict:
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
        if telefono is not None:
            from app.mensajes import MensajeError, normalizar
            try:
                tel = normalizar(telefono) if telefono.strip() else None
            except MensajeError as e:
                raise UsuarioError(str(e)) from e
            sets.append("telefono=?"); args.append(tel); cambios.append("teléfono")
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
