"""API núcleo de IVO (Soporte TI NC). Mismo backend para burbuja Windows, app móvil (PWA) y conector Teams."""
from __future__ import annotations

import hashlib
import time
import re
import json
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

import asyncio

from app import approvals, assistant, casos, comandos, db, drafts, executors, files, notify, prefs
from app import recordatorios as rec
from app import actualizador, ad, aranda, buzon, correo_smtp, ia_externa, mensajes, ms_login, security, usuarios
from app.fechas import TZ
from app.config import settings
from app.version import VERSION
from app.matching import build_propuesta
from app.ocr.pipeline import extract
from app.schemas import Accion, Canal, Extraccion, IdLeido, SolicitudOut
from app.mail_templates import catalogo
from app.mail_templates import render as render_plantilla
from app.security import is_approver, require_admin, require_principal, require_scope, require_user, setup_logging

setup_logging()
app = FastAPI(title="IVO · Soporte TI", version=VERSION, docs_url="/docs")
con = db.connect()
User = Annotated[str, Depends(require_user)]
Creador = Annotated[str, Depends(require_scope("crear"))]
Aprobador = Annotated[str, Depends(require_scope("aprobar"))]
Redactor = Annotated[str, Depends(require_scope("borradores"))]
Agente = Annotated[str, Depends(require_scope("agente"))]
Lector = Annotated[str, Depends(require_scope("correos"))]
Chat = Annotated[str, Depends(require_scope("chat"))]
Principal = Annotated[tuple, Depends(require_principal)]
Admin = Annotated[str, Depends(require_admin)]
# Usuarios en la base: al primer arranque se migran las claves del .env; desde ahí manda el panel.
USUARIOS = usuarios.Store(con)
USUARIOS.migrar_env(settings.api_keys_raw, settings.approvers,
                    [x.strip().lower() for x in __import__("os").getenv("JARVIS_ADMINS", "").split(",") if x.strip()])
security.usar_store(USUARIOS)
MAX_IMG = 12 * 1024 * 1024
WEB = Path(__file__).parent / "web"


@app.on_event("startup")
def _precargar_modelo():
    """Siempre listo: carga el modelo en RAM al arrancar (keep_alive=-1) para que la primera respuesta no espere."""
    import threading

    import httpx

    def go():
        try:
            httpx.post(f"{settings.ollama_url}/api/generate", json={"model": settings.llm_model, "keep_alive": -1},
                       timeout=300)
        except httpx.HTTPError:
            pass
    threading.Thread(target=go, daemon=True).start()


@app.on_event("startup")
def _planificador():
    """Recordatorios y pendientes olvidados: revisa cada minuto (desactivar con RECORDATORIOS=0, p. ej. en pruebas)."""
    import os
    if os.getenv("RECORDATORIOS", "1") != "0":
        rec.iniciar(settings.db_path)


@app.get("/health")
def health():
    return {"ok": True, "nombre": assistant.NAME, "version": app.version}


@app.get("/v1/yo")
def yo(p: Principal):
    return {"usuario": p[0], "scopes": sorted(p[1]), "aprobador": is_approver(p[0]),
            "admin": USUARIOS.activo() and USUARIOS.es_admin(p[0]),
            # quien entra con contraseña debe tener 2FA: la app abre la configuración si falta
            "configurar_2fa": USUARIOS.activo() and USUARIOS.tiene_pass(p[0]) and not USUARIOS.tiene_2fa(p[0])}


# --- Usuarios, claves y vinculación ----------------------------------------------
class UsuarioIn(BaseModel):
    upn: str
    nombre: str = ""
    scopes: list[str] | None = None
    rol: str = "usuario"


class UsuarioPatch(BaseModel):
    nombre: str | None = None
    scopes: list[str] | None = None
    rol: str | None = None
    activo: bool | None = None
    telefono: str | None = None     # celular para el enlace por SMS o WhatsApp ("" lo borra)


class ClaveIn(BaseModel):
    etiqueta: str = ""
    clave: str | None = None        # vacío = generar una aleatoria (recomendado)


class CodigoIn(BaseModel):
    codigo: str
    etiqueta: str = ""
    otp: str = ""                   # 6 dígitos de la app autenticadora, si el usuario tiene 2FA


def _u_err(e: Exception):
    return HTTPException(404 if "no existe" in str(e) else 429 if "intentos" in str(e) else 422, str(e))


NO_CACHE = {"Cache-Control": "no-store"}
Clave = Annotated[str, Header(alias="X-API-Key")]
Otp = Annotated[str, Header(alias="X-IVO-2FA")]


def _2fa(user: str, clave: str, otp: str) -> None:
    """Acciones sensibles: si el usuario activó la verificación en dos pasos, exige los 6 dígitos (o un código
    de respaldo) en la cabecera X-IVO-2FA. La app los pide sola cuando recibe 401 «2fa_requerido»."""
    if not USUARIOS.activo():
        return
    try:
        USUARIOS.exigir_2fa(user, clave, otp)
    except usuarios.Requiere2FA:
        raise HTTPException(401, "2fa_requerido") from None
    except usuarios.UsuarioError as e:
        raise _u_err(e) from e


def _con_clave(datos: dict):
    from fastapi.responses import JSONResponse
    return JSONResponse(datos, headers=NO_CACHE)


@app.get("/v1/admin/usuarios")
def admin_usuarios(admin: Admin):
    from app.security import SCOPES
    return {"usuarios": USUARIOS.listar(), "permisos": sorted(SCOPES)}


@app.post("/v1/admin/usuarios")
def admin_crear(u: UsuarioIn, admin: Admin, clave: Clave = "", otp: Otp = ""):
    _2fa(admin, clave, otp)
    try:
        return USUARIOS.crear(admin, u.upn, u.nombre, u.scopes, u.rol)
    except usuarios.UsuarioError as e:
        raise _u_err(e) from e


@app.patch("/v1/admin/usuarios/{upn}")
def admin_editar(upn: str, u: UsuarioPatch, admin: Admin, clave: Clave = "", otp: Otp = ""):
    _2fa(admin, clave, otp)
    try:
        return USUARIOS.actualizar(admin, upn, **u.model_dump())
    except usuarios.UsuarioError as e:
        raise _u_err(e) from e


@app.post("/v1/admin/usuarios/{upn}/claves")
def admin_clave(upn: str, c: ClaveIn, admin: Admin, clave: Clave = "", otp: Otp = ""):
    """Clave nueva para un dispositivo o agente. Se muestra una sola vez."""
    _2fa(admin, clave, otp)
    try:
        kid, clave = USUARIOS.emitir_clave(admin, upn, c.etiqueta or "Clave manual", c.clave)
    except usuarios.UsuarioError as e:
        raise _u_err(e) from e
    return _con_clave({"id": kid, "clave": clave})


@app.post("/v1/admin/claves/{kid}/rotar")
def admin_rotar(kid: str, c: ClaveIn, admin: Admin, clave: Clave = "", otp: Otp = ""):
    _2fa(admin, clave, otp)
    try:
        return _con_clave({"id": kid, "clave": USUARIOS.rotar(admin, kid, c.clave)})
    except usuarios.UsuarioError as e:
        raise _u_err(e) from e


@app.delete("/v1/admin/claves/{kid}")
def admin_revocar(kid: str, admin: Admin, clave: Clave = "", otp: Otp = ""):
    _2fa(admin, clave, otp)
    try:
        USUARIOS.revocar(admin, kid)
    except usuarios.UsuarioError as e:
        raise _u_err(e) from e
    return {"ok": True}


@app.post("/v1/admin/usuarios/{upn}/codigo")
def admin_codigo(upn: str, c: ClaveIn, admin: Admin, clave: Clave = "", otp: Otp = ""):
    """Código de un solo uso (10 min) para vincular un dispositivo sin escribir claves."""
    _2fa(admin, clave, otp)
    try:
        return USUARIOS.codigo(admin, upn, c.etiqueta)
    except usuarios.UsuarioError as e:
        raise _u_err(e) from e


@app.get("/v1/admin/bitacora")
def admin_bitacora(admin: Admin):
    return USUARIOS.bitacora()


@app.get("/v1/admin/sistema")
async def admin_sistema(admin: Admin):
    """RAM, CPU, disco y modelo de la VM, con recomendaciones de upgrade u optimización."""
    from app import sistema
    return await run_in_threadpool(sistema.estado)


@app.get("/v1/yo/estilo")
def mi_estilo(user: User):
    """Lo que IVO aprendió de cómo le hablas (para mostrarlo y poder borrarlo)."""
    from app import estilo
    return {"perfil": estilo.perfil(con, user), "instruccion": estilo.instruccion(con, user)}


@app.delete("/v1/yo/estilo")
def borrar_estilo(user: User):
    from app import estilo
    with db.tx(con):
        estilo._tabla(con)
        con.execute("DELETE FROM estilo_usuario WHERE usuario=?", (user,))
    return {"ok": True}


@app.get("/v1/yo/claves")
def mis_claves(user: User):
    return USUARIOS.claves_de(user)


@app.post("/v1/yo/clave")
def mi_clave(user: User, c: ClaveIn | None = None, x_api_key: Annotated[str, Header()] = "", otp: Otp = ""):
    """Rota la clave con la que se hizo esta petición (este dispositivo). La anterior deja de servir."""
    _2fa(user, x_api_key, otp)
    kid = USUARIOS.clave_id(x_api_key)
    if not kid:
        raise HTTPException(409, "Esta clave viene del .env: pide al administrador una clave nueva")
    return _con_clave({"clave": USUARIOS.rotar(user, kid, etiqueta=(c.etiqueta if c else "") or None)})


@app.post("/v1/yo/codigo")
def mi_codigo(user: User, c: ClaveIn, clave: Clave = "", otp: Otp = ""):
    """Código para vincular otro dispositivo propio (ej. el celular) sin escribir la clave."""
    _2fa(user, clave, otp)
    try:
        return USUARIOS.codigo(user, user, c.etiqueta)
    except usuarios.UsuarioError as e:
        raise _u_err(e) from e


@app.post("/v1/vincular")
def vincular(c: CodigoIn):
    """Sin clave: canjea el código de un solo uso por la clave propia de este dispositivo."""
    try:
        upn, clave = USUARIOS.canjear(c.codigo, c.etiqueta, c.otp)
    except usuarios.Requiere2FA:
        raise HTTPException(401, "2fa_requerido") from None
    except usuarios.UsuarioError as e:
        raise _u_err(e) from e
    return _con_clave({"usuario": upn, "clave": clave})


class OtpIn(BaseModel):
    codigo: str


@app.get("/v1/yo/2fa")
def mi_2fa(user: User):
    return {"activo": USUARIOS.tiene_2fa(user), "respaldos": USUARIOS.respaldos_restantes(user)}


@app.post("/v1/yo/2fa/iniciar")
def mi_2fa_iniciar(user: User):
    """QR para escanear con Duo Mobile / Microsoft Authenticator / Google Authenticator."""
    try:
        return _con_clave(USUARIOS.iniciar_2fa(user))
    except usuarios.UsuarioError as e:
        raise _u_err(e) from e


@app.post("/v1/yo/2fa/confirmar")
def mi_2fa_confirmar(o: OtpIn, user: User):
    try:
        return _con_clave({"respaldo": USUARIOS.confirmar_2fa(user, o.codigo)})
    except usuarios.UsuarioError as e:
        raise _u_err(e) from e


@app.post("/v1/yo/2fa/desactivar")
def mi_2fa_quitar(user: User, clave: Clave = "", otp: Otp = ""):
    if not USUARIOS.tiene_2fa(user):
        return {"ok": True}
    USUARIOS._verif.pop(USUARIOS.clave_id(clave) or "env", None)   # desactivar siempre pide código fresco
    _2fa(user, clave, otp)
    USUARIOS.quitar_2fa(user, user)
    return {"ok": True}


@app.post("/v1/admin/usuarios/{upn}/2fa/restablecer")
def admin_2fa_reset(upn: str, admin: Admin, clave: Clave = "", otp: Otp = ""):
    """Para quien perdió el teléfono: le quita el 2FA y lo vuelve a activar desde su dispositivo."""
    _2fa(admin, clave, otp)
    try:
        USUARIOS.quitar_2fa(admin, upn)
    except usuarios.UsuarioError as e:
        raise _u_err(e) from e
    return {"ok": True}


class InvitacionIn(BaseModel):
    tipo: Literal["invitacion", "restablecer"] = "invitacion"
    enviar: bool = False            # true: el agente Outlook del admin ENVÍA el correo de acceso al usuario
    canal: Literal["correo", "sms", "whatsapp"] = "correo"
    telefono: str = ""              # si viene, se guarda como el celular del usuario


@app.post("/v1/admin/usuarios/{upn}/invitacion")
def admin_invitar(upn: str, i: InvitacionIn, admin: Admin, clave: Clave = "", otp: Otp = ""):
    """Enlace de un solo uso (72 h) para que la persona cree su contraseña y su 2FA. Reemplaza al anterior."""
    _2fa(admin, clave, otp)
    try:
        inv = USUARIOS.invitar(admin, upn, i.tipo)
        u = USUARIOS.obtener(upn)
    except usuarios.UsuarioError as e:
        raise _u_err(e) from e
    if i.enviar and i.canal in ("sms", "whatsapp"):
        try:
            if i.telefono.strip():
                u = USUARIOS.actualizar(admin, upn, telefono=i.telefono)
            if not u.get("telefono"):
                raise HTTPException(422, "Agrega el celular del usuario para enviarle el enlace")
            res = mensajes.enviar(con, USUARIOS._f, i.canal, u["telefono"], inv["url"], i.tipo)
        except (mensajes.MensajeError, usuarios.UsuarioError) as e:
            db.audit(con, admin, "admin:invitacion_error", detalle=f"{upn} · {i.canal} · {e}")
            raise HTTPException(422, str(e)) from e
        db.audit(con, admin, "admin:invitacion_enviada", detalle=f"{upn} · {res['via']}")
        inv.update(res)
        return _con_clave(inv)
    if i.enviar:
        # Destinatario fijo (el propio usuario) y texto fijo: única plantilla que IVO envía sola.
        # 1) casilla SMTP dedicada si está configurada; 2) si no (o falla), el agente Outlook del admin.
        datos = {"para": upn, "nombre": u.get("nombre") or "", **inv}
        try:
            correo = render_plantilla("invitacion_ivo", datos)
        except drafts.TemplateError as e:
            raise HTTPException(422, str(e)) from e
        cfg = correo_smtp.leer(con, USUARIOS._f)
        if cfg:
            try:
                correo_smtp.enviar(cfg, upn, correo["asunto"], correo["cuerpo_html"])
                db.audit(con, admin, "admin:invitacion_enviada", detalle=f"{upn} · SMTP {cfg['remitente']}")
                inv["via"] = "smtp"
                return _con_clave(inv)
            except correo_smtp.SmtpError as e:
                db.audit(con, admin, "admin:invitacion_error", detalle=f"{upn} · {e}")
                inv["smtp_error"] = str(e)
        with db.tx(con):
            inv["correo"] = drafts.create(con, admin, "invitacion_ivo", datos, enviar=True)
            db.audit(con, admin, "admin:invitacion_en_cola", detalle=upn)
        inv["via"] = "outlook"
        inv["agente_activo"] = drafts.agente_activo(admin)
    return _con_clave(inv)


class SmtpIn(BaseModel):
    tipo: Literal["smtp", "brevo_api"] = "smtp"
    host: str = "smtp-relay.brevo.com"
    puerto: int = 587
    usuario: str
    password: str | None = None     # vacío = conservar la guardada
    remitente: str = ""
    nombre: str = "IVO · Soporte TI"


@app.get("/v1/admin/correo")
def admin_correo(admin: Admin):
    return correo_smtp.publica(con, USUARIOS._f)


@app.put("/v1/admin/correo")
def admin_correo_guardar(c: SmtpIn, admin: Admin, clave: Clave = "", otp: Otp = ""):
    _2fa(admin, clave, otp)
    try:
        return correo_smtp.guardar(con, USUARIOS._f, admin, c.host, c.puerto, c.usuario, c.password, c.remitente,
                                  c.nombre, c.tipo)
    except correo_smtp.SmtpError as e:
        raise HTTPException(422, str(e)) from e


class IaExternaIn(BaseModel):
    proveedor: Literal["openai", "gemini", "nvidia", "compatible"]
    modo: Literal["apagado", "manual", "respaldo", "analisis", "siempre"] = "manual"
    clave: str | None = None        # vacío = conservar la guardada
    modelo: str = ""
    base_url: str = ""
    anonimizar: bool = True
    limite_diario: int = 200


@app.get("/v1/admin/ia-externa")
def admin_ia(admin: Admin):
    return ia_externa.publica(con)


@app.put("/v1/admin/ia-externa")
def admin_ia_guardar(c: IaExternaIn, admin: Admin, clave: Clave = "", otp: Otp = ""):
    _2fa(admin, clave, otp)
    try:
        return ia_externa.guardar(con, USUARIOS._f, admin, c.proveedor, c.modo, c.clave, c.modelo, c.base_url,
                                  c.anonimizar, c.limite_diario)
    except ia_externa.IaError as e:
        raise HTTPException(422, str(e)) from e


@app.post("/v1/admin/ia-externa/probar")
def admin_ia_probar(admin: Admin):
    try:
        return ia_externa.probar(con, USUARIOS._f)
    except ia_externa.IaError as e:
        raise HTTPException(502, str(e)) from e


@app.delete("/v1/admin/ia-externa")
def admin_ia_borrar(admin: Admin, clave: Clave = "", otp: Otp = ""):
    _2fa(admin, clave, otp)
    ia_externa.borrar(con, admin)
    return {"ok": True}


@app.get("/v1/ia-externa")
def estado_ia(user: Chat):
    """Para el chat: si /ia está disponible y con qué proveedor (sin claves ni límites)."""
    c = ia_externa.publica(con)
    return {"activa": c["activa"], "modo": c["modo"], "proveedor": c["proveedor_nombre"]}


class CanalesIn(BaseModel):
    sms_remitente: str = "IVOSoporte"
    wa_numero: str = ""
    wa_plantilla: int | None = None


@app.get("/v1/admin/canales")
def ver_canales(admin: Admin):
    return mensajes.leer_canales(con)


@app.put("/v1/admin/canales")
def poner_canales(c: CanalesIn, admin: Admin):
    try:
        return mensajes.guardar_canales(con, admin, c.sms_remitente, c.wa_numero, c.wa_plantilla)
    except mensajes.MensajeError as e:
        raise HTTPException(422, str(e)) from e


@app.delete("/v1/admin/correo")
def admin_correo_borrar(admin: Admin, clave: Clave = "", otp: Otp = ""):
    _2fa(admin, clave, otp)
    correo_smtp.borrar(con, admin)
    return correo_smtp.publica(con, USUARIOS._f)


class PruebaIn(BaseModel):
    para: str = ""                  # vacío = el correo del admin


@app.post("/v1/admin/correo/prueba")
def admin_correo_prueba(pr: PruebaIn, admin: Admin, clave: Clave = "", otp: Otp = ""):
    _2fa(admin, clave, otp)
    cfg = correo_smtp.leer(con, USUARIOS._f)
    if not cfg:
        raise HTTPException(409, "Primero configura la casilla de envío")
    para = (pr.para or admin).strip()
    try:
        correo_smtp.enviar(cfg, para, "Prueba de IVO", "<p>Este es un correo de prueba de IVO, el asistente de "
                           "Soporte TI. Si lo recibiste, el envío de correos de acceso funciona.</p>")
    except correo_smtp.SmtpError as e:
        db.audit(con, admin, "admin:smtp_prueba_error", detalle=str(e))
        raise HTTPException(502, str(e)) from e
    db.audit(con, admin, "admin:smtp_prueba_ok", detalle=para)
    return {"ok": True, "para": para}


class PassIn(BaseModel):
    password: str
    etiqueta: str = ""


@app.get("/v1/invitacion/{token}")
def ver_invitacion(token: str):
    try:
        return USUARIOS.ver_invitacion(token)
    except usuarios.UsuarioError as e:
        raise HTTPException(404, str(e)) from e


@app.post("/v1/invitacion/{token}")
def aceptar_invitacion(token: str, p: PassIn):
    """Crea la contraseña y entrega la clave de sesión de este dispositivo. Si aún no tiene 2FA, la app lo exige."""
    try:
        upn, clave = USUARIOS.aceptar_invitacion(token, p.password, p.etiqueta)
    except usuarios.UsuarioError as e:
        raise HTTPException(404 if "venció" in str(e) or "usó" in str(e) else 422, str(e)) from e
    return _con_clave({"usuario": upn, "clave": clave, "configurar_2fa": not USUARIOS.tiene_2fa(upn)})


class LoginIn(BaseModel):
    usuario: str
    password: str
    otp: str = ""
    etiqueta: str = ""


@app.post("/v1/login")
def login(l: LoginIn):
    """Correo + contraseña + código de la app autenticadora. Devuelve una clave propia de este dispositivo."""
    try:
        clave, configurar = USUARIOS.login(l.usuario, l.password, l.otp, l.etiqueta)
    except usuarios.Requiere2FA:
        raise HTTPException(401, "2fa_requerido") from None
    except usuarios.UsuarioError as e:
        raise HTTPException(429 if "intentos" in str(e) else 401, str(e)) from e
    return _con_clave({"usuario": l.usuario.strip().lower(), "clave": clave, "configurar_2fa": configurar})


class CambioPassIn(BaseModel):
    actual: str
    nueva: str


@app.post("/v1/yo/password")
def mi_password(c: CambioPassIn, user: User, clave: Clave = "", otp: Otp = ""):
    _2fa(user, clave, otp)
    try:
        USUARIOS.cambiar_password(user, c.actual, c.nueva)
    except usuarios.UsuarioError as e:
        raise HTTPException(422, str(e)) from e
    return {"ok": True}


@app.post("/v1/yo/salir")
def salir(user: User, clave: Clave = ""):
    """Cierra la sesión de este dispositivo: su clave deja de servir."""
    USUARIOS.salir(clave)
    return {"ok": True}


@app.get("/auth/ms/estado")
def ms_estado():
    return {"activo": ms_login.activo()}


@app.get("/auth/ms/login")
def ms_inicio(disp: str = ""):
    from fastapi.responses import RedirectResponse
    try:
        return RedirectResponse(ms_login.url_login(disp))
    except ms_login.LoginError as e:
        raise HTTPException(404, str(e)) from e


@app.get("/auth/ms/callback")
def ms_callback(code: str = "", state: str = "", error: str = ""):
    from fastapi.responses import HTMLResponse
    if error or not code:
        raise HTTPException(401, "Inicio de sesión cancelado")
    try:
        correo, etq = ms_login.canjear(code, state)
        if not USUARIOS.es_activo(correo):
            raise ms_login.LoginError("Tu cuenta no está habilitada en IVO. Pídeselo al administrador.")
        _, clave = USUARIOS.emitir_clave(correo, correo, "Microsoft · " + (etq or "navegador"))
    except (ms_login.LoginError, usuarios.UsuarioError) as e:
        raise HTTPException(403, str(e)) from e
    return HTMLResponse(ms_login.pagina_ok(clave), headers=NO_CACHE)


@app.get("/icon-{n}.png")
def icon(n: int):
    if n not in (192, 512):
        raise HTTPException(404)
    return FileResponse(WEB / f"icon-{n}.png", media_type="image/png")


@app.get("/")
def pwa():
    # sin caché: la app de Windows y el celular cargan siempre la interfaz de la versión instalada en el servidor
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/{nombre}.css")
def css(nombre: str):
    if nombre not in ("orbe-visor", "liquid-glass", "ivo-temas", "ios27", "chat-mago"):
        raise HTTPException(404)
    return FileResponse(WEB / f"{nombre}.css", media_type="text/css", headers={"Cache-Control": "no-cache"})


# ---------- actualizaciones y archivos para instalar en Windows ----------
_SETUP = re.compile(r"^IVO_(\d+)\.(\d+)\.(\d+)_x64-setup\.exe$")
_SHA: dict[tuple, str] = {}


def _instaladores() -> list[tuple[tuple[int, int, int], Path]]:
    d = settings.data_dir / "actualizaciones"
    out = []
    for f in d.glob("IVO_*_x64-setup.exe") if d.exists() else []:
        m = _SETUP.match(f.name)
        if m:
            out.append((tuple(int(x) for x in m.groups()), f))
    return sorted(out)


def _sha256(f: Path) -> str:
    st = f.stat()
    k = (f.name, st.st_size, st.st_mtime_ns)
    if k not in _SHA:
        h = hashlib.sha256()
        with f.open("rb") as fh:
            for b in iter(lambda: fh.read(1 << 20), b""):
                h.update(b)
        _SHA[k] = h.hexdigest()
    return _SHA[k]


@app.get("/v1/app/windows")
async def app_windows(user: User):
    """Última versión del instalador de Windows publicada en el servidor (para la actualización automática)."""
    lista = _instaladores()
    if not lista:
        return {"version": None}
    ver, f = lista[-1]
    return {"version": ".".join(map(str, ver)), "archivo": f.name, "url": f"/descargas/{f.name}",
            "sha256": await run_in_threadpool(_sha256, f), "bytes": f.stat().st_size}


@app.post("/v1/admin/actualizaciones/github")
async def traer_de_github(user: Admin):
    """Botón «Actualizar»: trae de la última GitHub Release el instalador de Windows y, si el servidor quedó atrás,
    pide a la VM que se actualice sola (data/actualizar.pedido → servicio ivo-actualizar). Solo descarga."""
    try:
        r = await run_in_threadpool(actualizador.traer)
    except actualizador.ActualizacionError as e:
        raise HTTPException(409, str(e)) from e
    srv = r.get("servidor") or {}
    db.audit(con, user, "admin:actualizacion", None, f"GitHub {r['version']} ({r.get('commit', '')})"
             + (f"; servidor {srv.get('actual')} -> {srv.get('disponible')}" if srv.get("programada") else ""))
    return r


@app.get("/descargas/{nombre}")
def descarga(nombre: str):
    if not _SETUP.match(nombre) or not (settings.data_dir / "actualizaciones" / nombre).is_file():
        raise HTTPException(404)
    return FileResponse(settings.data_dir / "actualizaciones" / nombre, media_type="application/vnd.microsoft.portable-executable",
                        filename=nombre)


@app.get("/ca.crt")
def ca_crt():
    """Certificado raíz público de la CA interna de Caddy (lo instala el instalador de Windows y los celulares)."""
    f = settings.data_dir / "root.crt"
    if not f.is_file():
        raise HTTPException(404, "El servidor aún no publicó su certificado (deploy/proxmox/actualizar.sh lo copia).")
    return FileResponse(f, media_type="application/x-x509-ca-cert", filename="IVO-raiz.crt")


@app.get("/ivo-cara-anime.svg")
def cara_anime():
    return FileResponse(WEB / "ivo-cara-anime.svg", media_type="image/svg+xml")


@app.get("/v1/preferencias")
def ver_prefs(user: User):
    return prefs.obtener(con, user)


@app.put("/v1/preferencias")
def guardar_prefs(cambios: dict, user: User):
    try:
        return prefs.guardar(con, user, cambios)
    except (ValueError, TypeError) as e:
        raise HTTPException(422, str(e)) from e


@app.get("/sw.js")
def service_worker():
    return FileResponse(WEB / "sw.js", media_type="text/javascript", headers={"Service-Worker-Allowed": "/"})


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(WEB / "manifest.webmanifest", media_type="application/manifest+json")


@app.post("/v1/ocr")
async def ocr_only(user: User, imagen: UploadFile = File(...)):
    """Solo lectura: devuelve lo que se leyó, no crea nada (útil para 'qué dice esta etiqueta')."""
    data = await imagen.read()
    if len(data) > MAX_IMG:
        raise HTTPException(413, "Imagen demasiado grande")
    r = extract(data=data)
    return {"ids": r.ids, "nombres": r.names, "warnings": r.warnings}


@app.post("/v1/solicitudes", response_model=SolicitudOut)
async def crear(user: Creador, accion: Accion = Form(...), canal: Canal = Form("api"),
                texto: str = Form(""), destinatario: str = Form(""), imagen: UploadFile | None = File(None)):
    data = await imagen.read() if imagen else None
    if data and len(data) > MAX_IMG:
        raise HTTPException(413, "Imagen demasiado grande")
    r = extract(data=data, text=texto)
    ext = Extraccion(image_sha256=hashlib.sha256(data).hexdigest() if data else None,
                     ids=[IdLeido(**i) for i in r.ids], nombres=r.names, texto_usuario=texto, warnings=r.warnings)
    return approvals.create(con, build_propuesta(con, ext, accion, destinatario), canal, user)


@app.get("/v1/solicitudes")
def listar(user: User, estado: str = "pending_approval"):
    rows = con.execute("SELECT id, canal, solicitante, accion, estado, payload_hash, creado_en FROM solicitudes "
                       "WHERE estado=? ORDER BY creado_en DESC LIMIT 100", (estado,)).fetchall()
    return [dict(r) for r in rows]


@app.get("/v1/solicitudes/{sid}")
def detalle(sid: str, user: User):
    r = con.execute("SELECT * FROM solicitudes WHERE id=?", (sid,)).fetchone()
    if not r:
        raise HTTPException(404)
    return {**dict(r), "payload_json": json.loads(r["payload_json"])}


class Decision(BaseModel):
    aprobar: bool
    hash_prefix: str
    motivo: str = ""


@app.post("/v1/solicitudes/{sid}/decision")
def decidir(sid: str, d: Decision, user: Aprobador, clave: Clave = "", otp: Otp = ""):
    _2fa(user, clave, otp)
    try:
        row = approvals.decide(con, sid, user, d.aprobar, d.hash_prefix, d.motivo)
        if row["estado"] == "approved":
            return executors.execute(con, sid, user)
        return {"id": sid, "estado": row["estado"]}
    except approvals.GateError as e:
        raise HTTPException(409, str(e)) from e


@app.get("/v1/equipos")
def buscar(q: str, user: User):
    """Búsqueda libre (COM, serie, nombre, modelo) con FTS5."""
    term = " ".join(f'"{t}"*' for t in q.replace('"', " ").split())
    rows = con.execute("SELECT e.* FROM equipos_fts f JOIN equipos e ON e.id=f.rowid WHERE equipos_fts MATCH ? "
                       "LIMIT 20", (term,)).fetchall()
    return [dict(r) for r in rows]


@app.get("/v1/equipos/exportar")
def exportar_equipos(user: Chat):
    """Inventario completo en Excel (lo pide el chat: «descarga el inventario»)."""
    from datetime import date

    from fastapi.responses import Response

    from app import inventario
    nombre = f"Inventario_IVO_{date.today():%Y%m%d}.xlsx"
    return Response(inventario.exportar_xlsx(con), headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# --- Borradores de correo (Outlook del usuario, nunca se envían) -------------
@app.get("/v1/plantillas")
def plantillas(user: User):
    return catalogo()


class BorradorIn(BaseModel):
    plantilla: str
    datos: dict


@app.post("/v1/borradores")
def crear_borrador(b: BorradorIn, user: Redactor):
    try:
        with db.tx(con):
            bid = drafts.create(con, user, b.plantilla, b.datos)
    except drafts.TemplateError as e:
        raise HTTPException(422, str(e)) from e
    return drafts.get(con, bid)


@app.get("/agent/borradores")
def borradores_pendientes(user: Redactor):
    """El agente Outlook de cada PC usa la clave de su usuario: solo ve sus borradores."""
    return drafts.pending_for(con, user)


class BorradorAck(BaseModel):
    ok: bool
    detalle: str = ""


@app.post("/agent/borradores/{bid}/ack")
def borrador_ack(bid: str, a: BorradorAck, user: Redactor):
    with db.tx(con):
        if not drafts.ack(con, user, bid, a.ok, a.detalle):
            raise HTTPException(404, "Borrador no encontrado o ya procesado")
    return {"ok": True}


# --- Chat con el asistente -----------------------------------------------------
IMG_EXT = {".png", ".jpg", ".jpeg", ".webp"}
MAX_FILE = 25 * 1024 * 1024


@app.post("/v1/chat")
async def chat(p: Principal, mensaje: str = Form(...), historial: str = Form("[]"), canal: Canal = Form("windows"),
               archivo_id: str = Form(""), archivo: UploadFile | None = File(None), clave: Clave = "",
               otp: Otp = ""):
    user, scopes = p
    try:
        hist = json.loads(historial or "[]")
        assert isinstance(hist, list)
    except (json.JSONDecodeError, AssertionError):
        raise HTTPException(422, "historial debe ser una lista JSON") from None
    imagen = None
    if archivo is not None and archivo.filename:
        data = await archivo.read()
        if len(data) > MAX_FILE:
            raise HTTPException(413, "Archivo demasiado grande")
        if Path(archivo.filename).suffix.lower() in IMG_EXT:
            imagen = data
        else:
            try:
                archivo_id = files.save(archivo.filename, data)
            except ValueError as e:
                raise HTTPException(415, str(e)) from e
    ctx = assistant.Ctx(con, user, scopes, canal, imagen=imagen, archivo_id=archivo_id or None)
    ctx.clave, ctx.otp = clave, otp                     # /aprobar exige 2FA si el usuario lo activó
    ctx.fernet, ctx.historial = USUARIOS._f, hist       # IA externa: leer su clave cifrada; /ia usa el historial
    ctx.archivo_nombre = Path(archivo.filename).name if archivo is not None and archivo.filename else ""
    if comandos.es_comando(mensaje):                   # /asignar, /recordar…: sin modelo, al instante
        out = await run_in_threadpool(comandos.ejecutar, ctx, mensaje)
        return {**out, "archivo_id": archivo_id or None}
    out = await run_in_threadpool(assistant.chat, ctx, mensaje, hist)   # Ollama en CPU tarda: no bloquear
    return {**out, "archivo_id": archivo_id or None}


@app.get("/v1/importaciones/{iid}")
def ver_importacion(iid: str, user: Chat):
    from app import inventario
    try:
        return inventario.obtener(con, iid)
    except inventario.InventarioError as e:
        raise HTTPException(404, str(e)) from e


@app.post("/v1/importaciones/{iid}/{decision}")
def decidir_importacion(iid: str, decision: Literal["aplicar", "rechazar"], user: Aprobador, clave: Clave = "",
                        otp: Otp = ""):
    """Compuerta humana: aplicar la actualización de inventario exige permiso «aprobar» y 2FA si la tiene."""
    from app import inventario
    _2fa(user, clave, otp)
    try:
        return (inventario.aplicar if decision == "aplicar" else inventario.rechazar)(con, iid, user)
    except inventario.InventarioError as e:
        raise HTTPException(409, str(e)) from e


@app.get("/v1/comandos")
def lista_comandos(user: Chat):
    return comandos.catalogo()


# --- Recordatorios y agenda ---------------------------------------------------------
class RecordatorioIn(BaseModel):
    cuando: str                    # ISO local ("2026-12-15T09:00") o texto ("mañana 9:00")
    texto: str = ""
    caso_id: str | None = None


class EventoIn(BaseModel):
    fecha: str                     # YYYY-MM-DD
    hora: str | None = None        # HH:MM
    titulo: str
    caso_id: str | None = None


def _rec_err(e: Exception):
    return HTTPException(404 if "no existe" in str(e) else 422, str(e))


@app.get("/v1/recordatorios")
def ver_recordatorios(user: Chat):
    return rec.proximos(con, user)


@app.post("/v1/recordatorios")
def crear_recordatorio(r: RecordatorioIn, user: Chat):
    from datetime import datetime
    from app.fechas import interpretar
    try:
        cuando = datetime.fromisoformat(r.cuando)
        texto = r.texto
    except ValueError:
        d, h, resto = interpretar(r.cuando + " " + r.texto)
        if not d:
            raise HTTPException(422, "No entendí la fecha") from None
        cuando = datetime.combine(d, h or datetime.strptime(prefs.obtener(con, user)["datos"]["rec_manana"],
                                                            "%H:%M").time(), TZ)
        texto = resto
    try:
        return rec.recordar(con, user, cuando, texto, r.caso_id)
    except (rec.RecError, casos.CasoError) as e:
        raise _rec_err(e) from e


@app.delete("/v1/recordatorios/{rid}")
def borrar_recordatorio(rid: str, user: Chat):
    try:
        rec.cancelar(con, user, rid)
    except rec.RecError as e:
        raise _rec_err(e) from e
    return {"ok": True}


@app.post("/v1/eventos")
def crear_evento(e: EventoIn, user: Chat):
    from datetime import date, time
    try:
        f = date.fromisoformat(e.fecha)
        h = time.fromisoformat(e.hora) if e.hora else None
    except ValueError:
        raise HTTPException(422, "fecha YYYY-MM-DD y hora HH:MM") from None
    try:
        return rec.agendar(con, user, f, e.titulo, h, e.caso_id)
    except (rec.RecError, casos.CasoError) as ex:
        raise _rec_err(ex) from ex


# --- Casos: registro de lo hecho y por hacer -------------------------------------
def _caso_err(e: casos.CasoError):
    return HTTPException(404 if "no existe" in str(e) else 422, str(e))


@app.get("/v1/casos")
def listar_casos(user: Chat, estado: str = "abiertos", tipo: str = "", mios: bool = False):
    return casos.listar(con, estado, tipo, user if mios else "")


@app.get("/v1/panel")
def ver_panel(user: Chat):
    """Ventana Panel de Windows: pendientes y su tiempo, agenda, equipos por asignar y por aprobar."""
    from app import panel
    return panel.resumen(con, user)


@app.get("/v1/casos/resumen")
def resumen_casos(user: Chat):
    return casos.resumen(con)


@app.get("/v1/casos/{cid}")
def ver_caso(cid: str, user: Chat):
    try:
        return casos.obtener(con, cid)
    except casos.CasoError as e:
        raise _caso_err(e) from e


class CasoIn(BaseModel):
    tipo: str
    titulo: str
    detalle: str = ""
    solicitante: str = ""
    prioridad: str = "normal"


@app.post("/v1/casos")
def crear_caso(c: CasoIn, user: Creador):
    try:
        with db.tx(con):
            cid = casos.crear(con, **c.model_dump(), origen="manual", usuario=user)
        return casos.obtener(con, cid)
    except casos.CasoError as e:
        raise _caso_err(e) from e


class CasoPatch(BaseModel):
    estado: str | None = None
    asignado_a: str | None = None
    prioridad: str | None = None
    ticket_ref: str | None = None
    nota: str = ""


@app.patch("/v1/casos/{cid}")
def actualizar_caso(cid: str, c: CasoPatch, user: Creador):
    try:
        with db.tx(con):
            return casos.actualizar(con, cid, user, **c.model_dump())
    except casos.CasoError as e:
        raise _caso_err(e) from e


class TicketIn(BaseModel):
    descripcion: str = ""
    categoria: str = ""
    afectado: str = ""


@app.post("/v1/casos/{cid}/ticket-respaldo", response_model=SolicitudOut)
def ticket_respaldo(cid: str, t: TicketIn, user: Creador):
    try:
        return casos.ticket_respaldo(con, cid, user, **t.model_dump())
    except casos.CasoError as e:
        raise _caso_err(e) from e


class CorreoIn(BaseModel):
    message_id: str
    asunto: str = ""
    remitente: str = ""
    cuerpo: str = ""
    conversacion: str = ""
    recibido: str = ""


@app.post("/agent/correos")
def ingerir_correo(c: CorreoIn, user: Lector):
    """El agente Outlook del PC envía cada correo nuevo de la Bandeja (red interna, nunca a la nube)."""
    try:
        with db.tx(con):
            return casos.ingerir_correo(con, **c.model_dump(), buzon=user)
    except casos.CasoError as e:
        raise _caso_err(e) from e


# --- Búsqueda en Outlook a pedido del chat (la ejecuta el agente del PC del usuario) ---
@app.get("/agent/busquedas")
def busquedas_pendientes(user: Lector, x_ivo_agente: Annotated[str, Header()] = ""):
    return buzon.pendientes(con, user, x_ivo_agente)


@app.get("/agent/outlook/prueba")
def prueba_outlook(user: Lector):
    """Prueba de punta a punta (la usa probar-agente-outlook.ps1): latido del agente y una búsqueda real de 1 correo
    de hoy que el agente debe leer en Outlook y devolver."""
    t0 = time.monotonic()
    r = buzon.buscar(con, user, "", "hoy", maximo=1, espera=20)
    return {"agente": buzon.estado_agente(user), "busqueda_ok": "error" not in r, "error": r.get("error", ""),
            "correos": r.get("total", 0), "segundos": round(time.monotonic() - t0, 1)}


class BusquedaRes(BaseModel):
    resultados: list[dict] = []
    error: str = ""
    resumen: dict | None = None          # revisión larga: solo conteos y destacados, armados en el PC
    parcial: bool = False                # búsqueda corta cortada por tiempo en el PC


@app.post("/agent/busquedas/{bid}")
def busqueda_resultado(bid: str, r: BusquedaRes, user: Lector):
    if not buzon.responder(con, user, bid, r.resultados, r.error, r.resumen, r.parcial):
        raise HTTPException(404, "búsqueda no existe")
    return {"ok": True}


@app.post("/agent/busquedas/{bid}/progreso")
def busqueda_progreso(bid: str, avance: dict, user: Lector):
    if not buzon.progreso(con, user, bid, avance):
        raise HTTPException(404, "revisión no existe")
    return {"ok": True}


@app.get("/v1/correos/revision")
def correos_revision(user: Chat):
    """Estado o resultado de la última revisión larga (meses o un año) de correos del usuario."""
    est = buzon.estado_revision(con, user)
    return est | {"texto": buzon.texto_revision(est)}


# --- Active Directory a pedido del chat (lo consulta el agente AD del PC del usuario, con RSAT) ---
@app.get("/agent/ad")
def ad_pendientes(user: Lector):
    return ad.pendientes(con, user)


class ADRes(BaseModel):
    datos: dict = {}
    error: str = ""


@app.post("/agent/ad/{cid}")
def ad_resultado(cid: str, r: ADRes, user: Lector):
    if not ad.responder(con, user, cid, r.datos, r.error):
        raise HTTPException(404, "consulta no existe")
    return {"ok": True}


@app.get("/v1/ad")
def ad_consulta(user: Chat, tipo: str = "usuario", q: str = ""):
    """Consulta de solo lectura a AD (usuario, buscar, grupos, miembros, equipo, bloqueados) vía el PC del usuario."""
    return ad.consultar(con, user, tipo, q)


@app.get("/v1/correos/resumen")
def correos_resumen(user: Chat, cuando: str = "", texto: str = "", carpeta: str = "todos"):
    """Panel › Correos: hasta 500 correos del Outlook del usuario agrupados por tipo (los busca y clasifica su agente, en el PC)."""
    return buzon.resumen(con, user, texto, cuando, carpeta)


# --- Apps de Microsoft 365 instaladas en el PC (las informa la app de Windows) ----
class EquipoIn(BaseModel):
    equipo: str
    datos: dict


@app.post("/v1/yo/equipo")
def informar_equipo(e: EquipoIn, user: Chat):
    buzon.guardar_equipo(con, user, e.equipo, e.datos)
    return {"ok": True}


@app.get("/v1/yo/equipo")
def ver_equipo(user: Chat, equipo: str = ""):
    return buzon.apps_equipo(con, user, equipo)


# --- Avisos: stream para la burbuja + Web Push para el celular -------------------
@app.get("/v1/notificaciones")
def notificaciones(user: Chat, desde: int = 0):
    return {"ultimo": notify.ultimo_id(con), "items": notify.pendientes(con, user, desde)}


@app.get("/v1/stream")
async def stream(user: Chat, desde: int = -1):
    """Server-Sent Events (fetch con X-API-Key). desde=-1: solo lo nuevo desde ahora."""
    async def gen():
        last = notify.ultimo_id(con) if desde < 0 else desde
        yield f"event: hola\ndata: {json.dumps({'ultimo': last})}\n\n"
        quiet = 0
        while True:
            items = notify.pendientes(con, user, last)
            for it in items:
                last = it["id"]
                yield f"id: {last}\ndata: {json.dumps(it, ensure_ascii=False)}\n\n"
            quiet = 0 if items else quiet + 1
            if quiet >= 8:
                yield ": ping\n\n"
                quiet = 0
            await asyncio.sleep(2)
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/v1/push/vapid")
def vapid(user: Chat):
    if not notify.push_enabled():
        raise HTTPException(404, "Push desactivado: define VAPID_PUBLIC_KEY y VAPID_PRIVATE_KEY")
    return {"public_key": settings.vapid_public}


@app.post("/v1/push/suscribir")
def push_suscribir(sub: dict, user: Chat):
    try:
        notify.suscribir(con, user, sub)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return {"ok": True}


class ExpoTokenIn(BaseModel):
    token: str
    plataforma: str = ""


@app.post("/v1/push/expo")
def push_expo(t: ExpoTokenIn, user: Chat):
    """App nativa iPhone/Android: registra el token de push de este celular."""
    try:
        notify.registrar_expo(con, user, t.token, t.plataforma)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return {"ok": True}


# --- Agente Aranda (navegador en segundo plano en el PC del usuario) ---------
@app.get("/agent/tickets")
def tickets_pendientes(user: Redactor):
    """Solo tickets ya aprobados (/aprobar) de las solicitudes de este usuario, sin RUT."""
    return aranda.pendientes(con, user)


class TicketAck(BaseModel):
    solicitud_id: str
    op_index: int
    payload_hash: str
    ok: bool
    numero: str = ""
    detalle: str = ""
    reintentar: bool = True


@app.post("/agent/tickets/ack")
def tickets_ack(a: TicketAck, user: Redactor):
    if not aranda.registrar(con, user, a.solicitud_id, a.op_index, a.payload_hash, a.ok, a.numero, a.detalle[:300],
                            a.reintentar):
        raise HTTPException(409, "hash no coincide")
    return {"ok": True}


# --- Agente Windows (Excel) --------------------------------------------------
@app.get("/agent/excel-ops")
def excel_ops(_: Agente):
    if not settings.excel_queue.exists():
        return []
    acked = {(r["solicitud_id"], r["op_index"]) for r in con.execute("SELECT solicitud_id, op_index FROM excel_acks")}
    ops = [json.loads(l) for l in settings.excel_queue.read_text(encoding="utf-8").splitlines() if l.strip()]
    return [o for o in ops if (o["solicitud_id"], o["op_index"]) not in acked]


class Ack(BaseModel):
    solicitud_id: str
    op_index: int
    payload_hash: str
    ok: bool
    detalle: str = ""


@app.post("/agent/excel-ops/ack")
def excel_ack(a: Ack, user: Agente):
    row = con.execute("SELECT payload_hash FROM solicitudes WHERE id=?", (a.solicitud_id,)).fetchone()
    if not row or row["payload_hash"] != a.payload_hash:
        raise HTTPException(409, "hash no coincide")
    with db.tx(con):
        con.execute("INSERT OR REPLACE INTO excel_acks(solicitud_id, op_index, ok, detalle) VALUES (?,?,?,?)",
                    (a.solicitud_id, a.op_index, int(a.ok), a.detalle))
        if not a.ok:
            con.execute("UPDATE solicitudes SET estado='failed', resultado=? WHERE id=?", (a.detalle, a.solicitud_id))
        db.audit(con, user, "excel_ok" if a.ok else "excel_error", a.solicitud_id, a.detalle)
    return {"ok": True}
