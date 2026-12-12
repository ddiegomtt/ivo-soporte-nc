"""v0.9: usuarios y claves en la base, panel admin, vinculación con código e inicio con Microsoft."""
import os
import time

import pytest
from fastapi import HTTPException

os.environ["RECORDATORIOS"] = "0"

from app import ms_login, security, usuarios  # noqa: E402
from tests.test_core import con  # noqa: E402,F401

ENV = "diego.morales@aiep.cl:clave-diego-env,jean.soto@aiep.cl:clave-jean-env:chat|crear|aprobar,windows-agent:clave-agente:agente"


@pytest.fixture
def store(con, tmp_path):  # noqa: F811
    s = usuarios.Store(con, tmp_path)
    assert s.migrar_env(ENV, ["diego.morales@aiep.cl"], []) == 3
    security.usar_store(s)
    yield s
    security.usar_store(None)


def test_migracion_env_hash_y_roles(store, con, tmp_path):  # noqa: F811
    assert security._lookup("clave-diego-env")[0] == "diego.morales@aiep.cl"
    assert store.es_admin("diego.morales@aiep.cl") and not store.es_admin("jean.soto@aiep.cl")
    assert security.is_approver("diego.morales@aiep.cl")
    assert not security.is_approver("jean.soto@aiep.cl")          # no estaba en JARVIS_APPROVERS
    dump = "\n".join(con.iterdump())
    assert "clave-diego-env" not in dump                           # nada en claro en la base
    assert (tmp_path / "secrets" / "pepper").stat().st_mode & 0o077 == 0
    assert store.migrar_env(ENV, [], []) == 0                      # idempotente
    with pytest.raises(HTTPException):
        security._lookup("cualquier-cosa")


def test_crear_permisos_y_desactivar(store):
    store.crear("diego.morales@aiep.cl", "Ana.Perez@aiep.cl", "Ana Pérez", ["chat", "crear"])
    kid, clave = store.emitir_clave("diego.morales@aiep.cl", "ana.perez@aiep.cl", "PC de Ana")
    assert clave.startswith("ivo_") and security._lookup(clave) == ("ana.perez@aiep.cl", frozenset({"chat", "crear"}))
    store.actualizar("diego.morales@aiep.cl", "ana.perez@aiep.cl", scopes=["chat"])
    assert security._lookup(clave)[1] == frozenset({"chat"})
    store.actualizar("diego.morales@aiep.cl", "ana.perez@aiep.cl", activo=False)
    with pytest.raises(HTTPException):
        security._lookup(clave)
    for malo in (dict(upn="no valido!"), dict(upn="ana.perez@aiep.cl"), dict(upn="x@aiep.cl", scopes=["root"])):
        with pytest.raises(usuarios.UsuarioError):
            store.crear("diego.morales@aiep.cl", **malo)


def test_siempre_queda_un_admin(store):
    with pytest.raises(usuarios.UsuarioError):
        store.actualizar("diego.morales@aiep.cl", "diego.morales@aiep.cl", activo=False)
    store.actualizar("diego.morales@aiep.cl", "jean.soto@aiep.cl", rol="admin")
    store.actualizar("jean.soto@aiep.cl", "diego.morales@aiep.cl", rol="usuario")
    assert not store.es_admin("diego.morales@aiep.cl")


def test_rotar_y_revocar_por_dispositivo(store):
    kid_cel, clave_cel = store.emitir_clave("diego.morales@aiep.cl", "diego.morales@aiep.cl", "Celular")
    kid_env = store.clave_id("clave-diego-env")
    nueva = store.rotar("diego.morales@aiep.cl", kid_env)
    with pytest.raises(HTTPException):
        security._lookup("clave-diego-env")                       # la vieja deja de servir
    assert security._lookup(nueva)[0] == security._lookup(clave_cel)[0] == "diego.morales@aiep.cl"
    store.revocar("diego.morales@aiep.cl", kid_cel)
    with pytest.raises(HTTPException):
        security._lookup(clave_cel)
    with pytest.raises(usuarios.UsuarioError):
        store.rotar("diego.morales@aiep.cl", kid_env, "corta")
    elegida = "mi-clave-larga-elegida-2026"
    store.rotar("diego.morales@aiep.cl", kid_env, elegida)
    assert security._lookup(elegida)[0] == "diego.morales@aiep.cl"
    ev = [b["evento"] for b in store.bitacora()]
    assert "admin:clave_revocada" in ev and "clave_propia" in ev
    assert all(elegida not in (b["detalle"] or "") for b in store.bitacora())


def test_codigo_un_solo_uso_y_fuerza_bruta(store, con):  # noqa: F811
    c = store.codigo("diego.morales@aiep.cl", "jean.soto@aiep.cl", "Celular de Jean")["codigo"]
    upn, clave = store.canjear(c.lower(), "iPhone")
    assert upn == "jean.soto@aiep.cl" and security._lookup(clave)[0] == upn
    with pytest.raises(usuarios.UsuarioError):
        store.canjear(c)                                           # un solo uso
    c2 = store.codigo("diego.morales@aiep.cl", "jean.soto@aiep.cl")["codigo"]
    con.execute("UPDATE codigos SET vence=datetime('now','-1 minute')")
    with pytest.raises(usuarios.UsuarioError, match="vencido"):
        store.canjear(c2)
    for _ in range(8):
        with pytest.raises(usuarios.UsuarioError):
            store.canjear("AAAA-AAAA")
    with pytest.raises(usuarios.UsuarioError, match="intentos"):
        store.canjear("BBBB-BBBB")


def test_admin_requerido(store):
    kid, clave = store.emitir_clave("diego.morales@aiep.cl", "jean.soto@aiep.cl", "PC")
    with pytest.raises(HTTPException) as e:
        security.require_admin(clave)
    assert e.value.status_code == 403
    assert security.require_admin("clave-diego-env") == "diego.morales@aiep.cl"


class _Resp:
    status_code = 200

    def json(self):
        return {"id_token": "x"}


class _Cli:
    def __init__(self):
        self.data = None

    def post(self, url, data):
        self.data = data
        return _Resp()


def test_microsoft_pkce_y_validacion(monkeypatch):
    monkeypatch.setattr(ms_login, "TENANT", "t-1")
    monkeypatch.setattr(ms_login, "CLIENT", "c-1")
    url = ms_login.url_login("PC")
    assert "code_challenge_method=S256" in url and "client_id=c-1" in url
    state = url.split("state=")[1].split("&")[0]
    nonce = ms_login._PEND[state][1]
    cli = _Cli()
    correo, etq = ms_login.canjear("code", state, client=cli,
                                   validar=lambda tok, n: {"preferred_username": "Diego.Morales@aiep.cl", "nonce": n})
    assert correo == "diego.morales@aiep.cl" and etq == "PC" and cli.data["code_verifier"]
    with pytest.raises(ms_login.LoginError):
        ms_login.canjear("code", state, client=cli, validar=lambda t, n: {})     # state ya usado
    assert nonce and "x" not in ms_login.pagina_ok('</script>"x').split("localStorage.k=")[0]


def test_rotar_cambia_etiqueta(store):
    kid = store.clave_id("clave-diego-env")
    store.rotar("diego.morales@aiep.cl", kid, etiqueta="App Windows")
    assert store.claves_de("diego.morales@aiep.cl")[0]["etiqueta"] == "App Windows"


# --- v0.10: verificación en dos pasos (TOTP local) ----------------------------------
from app import dosfa  # noqa: E402


def test_totp_vectores_rfc6238():
    s = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"                     # "12345678901234567890"
    assert [dosfa.codigo(s, t) for t in (59, 1111111109, 1234567890)] == ["287082", "081804", "005924"]
    assert dosfa.verificar(s, "287082", 0, t=59) == 1
    assert dosfa.verificar(s, "287082", 1, t=59) is None       # ya usado (anti-repetición)
    assert dosfa.uri(s, "diego@aiep.cl").startswith("otpauth://totp/IVO%20Soporte%20TI%3Adiego%40aiep.cl?secret=")
    assert dosfa.qr_svg("otpauth://x").startswith("<svg")


def _secreto(store, upn):
    r = store.con.execute("SELECT totp_secreto FROM usuarios WHERE upn=?", (upn,)).fetchone()
    return dosfa.descifrar(store._f, r["totp_secreto"])


def _activar(store, upn="diego.morales@aiep.cl"):
    ini = store.iniciar_2fa(upn)
    sec = ini["secreto"].replace(" ", "")
    assert _secreto(store, upn) == sec and sec not in "\n".join(store.con.iterdump())   # cifrado en la base
    with pytest.raises(usuarios.UsuarioError):
        store.confirmar_2fa(upn, "000000")
    respaldo = store.confirmar_2fa(upn, dosfa.codigo(sec))
    return sec, respaldo


def test_2fa_activar_exigir_y_gracia(store):
    upn, clave = "diego.morales@aiep.cl", "clave-diego-env"
    store.exigir_2fa(upn, clave, "")                            # sin 2FA activado no pide nada
    sec, respaldo = _activar(store)
    assert len(respaldo) == 10 and store.tiene_2fa(upn)
    with pytest.raises(usuarios.Requiere2FA):
        store.exigir_2fa(upn, clave, "")
    with pytest.raises(usuarios.Requiere2FA):
        store.exigir_2fa(upn, clave, dosfa.codigo(sec))          # el mismo código de la confirmación no vale 2 veces
    store.exigir_2fa(upn, clave, dosfa.codigo(sec, time.time() + 30))
    store.exigir_2fa(upn, clave, "")                            # 10 min de gracia en ESTE dispositivo
    _, otra = store.emitir_clave(upn, upn, "Celular")
    with pytest.raises(usuarios.Requiere2FA):
        store.exigir_2fa(upn, otra, "")                         # otro dispositivo vuelve a pedirlo
    store.exigir_2fa(upn, otra, respaldo[0])                    # código de respaldo, una vez
    store._verif.clear()
    with pytest.raises(usuarios.Requiere2FA):
        store.exigir_2fa(upn, otra, respaldo[0])
    assert store.respaldos_restantes(upn) == 9


def test_2fa_vincular_y_limite(store):
    upn = "jean.soto@aiep.cl"
    sec, _ = _activar(store, upn)
    c = store.codigo("diego.morales@aiep.cl", upn)["codigo"]
    with pytest.raises(usuarios.Requiere2FA):
        store.canjear(c, "iPhone")
    assert store.canjear(c, "iPhone", dosfa.codigo(sec, time.time() + 30))[0] == upn   # el código seguía vivo
    for _ in range(5):
        with pytest.raises(usuarios.Requiere2FA):
            store.exigir_2fa(upn, "x", "111111")
    with pytest.raises(usuarios.UsuarioError, match="Demasiados"):
        store.exigir_2fa(upn, "x", "222222")


def test_2fa_restablecer_por_admin(store):
    _activar(store, "jean.soto@aiep.cl")
    store.quitar_2fa("diego.morales@aiep.cl", "jean.soto@aiep.cl")
    assert not store.tiene_2fa("jean.soto@aiep.cl") and store.respaldos_restantes("jean.soto@aiep.cl") == 0
    assert "admin:2fa_restablecido" in [b["evento"] for b in store.bitacora()]
    assert store.obtener("jean.soto@aiep.cl")["dosfa"] is False


def test_aprobar_por_chat_pide_2fa(store, con):  # noqa: F811
    from app import comandos
    from app.assistant import Ctx
    sec, _ = _activar(store)
    ctx = Ctx(con, "diego.morales@aiep.cl", frozenset(security.SCOPES), "windows")
    ctx.clave, ctx.otp = "clave-diego-env", ""
    r = comandos.ejecutar(ctx, "/aprobar abcdef 12345678")
    assert "verificación en dos pasos" in r["respuesta"]



# --- invitación, contraseña e inicio de sesión ---------------------------------------
ADM = "diego.morales@aiep.cl"


def _tok(inv):
    assert inv["url"].startswith(usuarios.URL_BASE + "/?invitacion=")
    return inv["url"].split("invitacion=")[1]


def test_invitacion_password_login_y_2fa(store, con):  # noqa: F811
    store.crear(ADM, "nuevo@aiep.cl", "Nuevo", ["chat"])
    tok = _tok(store.invitar(ADM, "nuevo@aiep.cl"))
    assert store.ver_invitacion(tok)["upn"] == "nuevo@aiep.cl"
    for mala in ("corta", "nuevo-Clave-2026!", "aaaaaaaaaaaaaa"):
        with pytest.raises(usuarios.UsuarioError):
            store.aceptar_invitacion(tok, mala)
    upn, k = store.aceptar_invitacion(tok, "Mesa-Azul-Volcan-77", "iPhone")
    assert upn == "nuevo@aiep.cl" and security._lookup(k)[0] == upn
    assert store.tiene_pass(upn) and not store.tiene_2fa(upn)
    with pytest.raises(usuarios.UsuarioError):                       # un solo uso
        store.aceptar_invitacion(tok, "Mesa-Azul-Volcan-77")
    # argon2id en la base, nunca la contraseña
    ph = con.execute("SELECT pass_hash FROM usuarios WHERE upn=?", (upn,)).fetchone()[0]
    assert ph.startswith("$argon2id$") and "Mesa-Azul" not in "\n".join(con.iterdump())
    # login genérico
    with pytest.raises(usuarios.UsuarioError, match="Correo o contraseña incorrectos"):
        store.login(upn, "x" * 14)
    with pytest.raises(usuarios.UsuarioError, match="Correo o contraseña incorrectos"):
        store.login("nadie@aiep.cl", "x" * 14)
    k1, configurar = store.login("Nuevo@aiep.cl", "Mesa-Azul-Volcan-77", etiqueta="PC")
    assert configurar is True and security._lookup(k1)[0] == upn
    # con 2FA el login exige el código
    sec = store.iniciar_2fa(upn)["secreto"].replace(" ", "")
    store.confirmar_2fa(upn, dosfa.codigo(sec))
    with pytest.raises(usuarios.Requiere2FA):
        store.login(upn, "Mesa-Azul-Volcan-77")
    k2, configurar = store.login(upn, "Mesa-Azul-Volcan-77", dosfa.codigo(sec, time.time() + 30))
    assert configurar is False
    store.salir(k2)
    with pytest.raises(HTTPException):
        security._lookup(k2)
    assert security._lookup(k1)[0] == upn
    # cambiar contraseña
    with pytest.raises(usuarios.UsuarioError):
        store.cambiar_password(upn, "mala-mala-mala", "Otra-Clave-Larga-99")
    store.cambiar_password(upn, "Mesa-Azul-Volcan-77", "Otra-Clave-Larga-99")
    with pytest.raises(usuarios.UsuarioError):
        store.login(upn, "Mesa-Azul-Volcan-77", dosfa.codigo(sec, time.time() + 60))


def test_login_limite_y_restablecer(store):
    store.crear(ADM, "otra@aiep.cl", "", ["chat"])
    store.aceptar_invitacion(_tok(store.invitar(ADM, "otra@aiep.cl")), "Rio-Verde-Lago-2026")
    for _ in range(5):
        with pytest.raises(usuarios.UsuarioError, match="incorrectos"):
            store.login("otra@aiep.cl", "mala-mala-mala")
    with pytest.raises(usuarios.UsuarioError, match="intentos"):
        store.login("otra@aiep.cl", "Rio-Verde-Lago-2026")
    t1 = _tok(store.invitar(ADM, "otra@aiep.cl", "restablecer"))
    t2 = _tok(store.invitar(ADM, "otra@aiep.cl", "restablecer"))
    with pytest.raises(usuarios.UsuarioError):                       # la anterior queda invalidada
        store.ver_invitacion(t1)
    assert store.ver_invitacion(t2)["tipo"] == "restablecer"
    store.actualizar(ADM, "otra@aiep.cl", activo=False)              # desactivado: enlace inútil
    with pytest.raises(usuarios.UsuarioError):
        store.ver_invitacion(t2)


def test_invitacion_vencida(store, con):  # noqa: F811
    store.crear(ADM, "v@aiep.cl", "", ["chat"])
    tok = _tok(store.invitar(ADM, "v@aiep.cl"))
    con.execute("UPDATE invitaciones SET vence=datetime('now','-1 minute')")
    with pytest.raises(usuarios.UsuarioError, match="venció"):
        store.aceptar_invitacion(tok, "Rio-Verde-Lago-2026")


def test_plantilla_invitacion_sin_secretos():
    from app.mail_templates import render
    out = render("invitacion_ivo", {"para": "jean@aiep.cl", "nombre": "Jean", "url": "https://jarvis.lan/?invitacion=abc",
                                    "horas": 72, "tipo": "invitacion"})
    assert out["para"] == ["jean@aiep.cl"] and out["cc"] == [] and "invitacion=abc" in out["cuerpo_html"]
    assert "Jean" in out["cuerpo_html"] and "72 horas" in out["cuerpo_html"]


# --- correo de acceso: única plantilla que IVO envía ------------------------------------
def test_agente_envia_solo_correo_de_acceso():
    from app.mail_templates import render
    from tests.test_v05 import FakeMail, FakeOutlook, _load_outlook_agent
    ag = _load_outlook_agent()

    class MailEnvio(FakeMail):
        enviados = []

        def Send(self):  # noqa: N802
            MailEnvio.enviados.append((self.To, self.CC, self.Subject))

    ol = FakeOutlook([])
    ol.CreateItem = lambda _: MailEnvio()
    inv = {"plantilla": "invitacion_ivo", "enviar": True,
           **render("invitacion_ivo", {"para": "jean@aiep.cl", "nombre": "Jean", "horas": 72, "tipo": "invitacion",
                                       "url": "https://jarvis.lan/?invitacion=abc"})}
    assert "enviado a jean@aiep.cl" in ag.procesar(ol, inv)
    assert MailEnvio.enviados == [("jean@aiep.cl", "", "Tu acceso a IVO, el asistente de Soporte TI")]
    # cualquier desvío se rechaza sin enviar
    for malo in ({**inv, "para": ["a@aiep.cl", "b@aiep.cl"]}, {**inv, "cc": ["x@aiep.cl"]},
                 {**inv, "plantilla": "autorizacion"}, {**inv, "cuerpo_html": "<p>hola</p>"},
                 {**inv, "responder_en_hilo": True}):
        with pytest.raises(ValueError):
            ag.procesar(ol, malo)
    assert len(MailEnvio.enviados) == 1
    # sin la marca del servidor queda como borrador (FakeMail.Send lanza error si se llamara)
    ol2 = FakeOutlook([])
    ag.procesar(ol2, {k: v for k, v in inv.items() if k != "enviar"})
    assert ol2.created[0].saved


def test_servidor_marca_envio_solo_para_invitacion(con):  # noqa: F811
    from app import db, drafts
    with pytest.raises(drafts.TemplateError):
        drafts.create(con, ADM, "autorizacion", {"colaborador": "R", "equipo": "HP", "motivo": "m"}, enviar=True)
    datos = {"para": "jean@aiep.cl", "nombre": "", "horas": 72, "tipo": "invitacion",
             "url": "https://jarvis.lan/?invitacion=tok123"}
    with pytest.raises(drafts.TemplateError):
        drafts.create(con, ADM, "invitacion_ivo", {**datos, "cc": "otro@aiep.cl"}, enviar=True)
    assert not drafts.agente_activo(ADM + "x")
    with db.tx(con):
        bid = drafts.create(con, ADM, "invitacion_ivo", datos, enviar=True)
    pend = drafts.pending_for(con, ADM)
    assert pend[0]["enviar"] is True and drafts.agente_activo(ADM)
    with db.tx(con):
        assert drafts.ack(con, ADM, bid, True, "correo de acceso enviado a jean@aiep.cl")
    r = con.execute("SELECT estado, payload_json FROM borradores WHERE id=?", (bid,)).fetchone()
    assert r["estado"] == "created" and "tok123" not in r["payload_json"]          # el enlace no queda guardado
    ev = [x["evento"] for x in con.execute("SELECT evento FROM auditoria")]
    assert "admin:invitacion_enviada" in ev
    assert con.execute("SELECT count(*) FROM notificaciones WHERE titulo='Correo de acceso enviado'").fetchone()[0] == 1


# --- casilla SMTP dedicada para el correo de acceso -------------------------------------
class _FakeSMTP:
    enviados, tls, fallar_login = [], [], False

    def __init__(self, host, puerto, timeout=None, context=None):
        self.host, self.puerto = host, puerto

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def ehlo(self):
        pass

    def starttls(self, context=None):
        _FakeSMTP.tls.append(context is not None)

    def login(self, u, p):
        import smtplib
        if _FakeSMTP.fallar_login:
            raise smtplib.SMTPAuthenticationError(535, b"no")
        self.u = (u, p)

    def send_message(self, msg, to_addrs=None):
        _FakeSMTP.enviados.append((msg["From"], msg["To"], msg["Subject"], to_addrs, self.u, msg.get_body(("plain",)).get_content()))


def test_smtp_configurar_cifrado_y_envio(store, con, monkeypatch):  # noqa: F811
    from app import correo_smtp
    monkeypatch.setattr(correo_smtp.smtplib, "SMTP", _FakeSMTP)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert correo_smtp.publica(con, store._f) == {"configurado": False}
    for kw in ({"puerto": 25}, {"puerto": 2526}, {"host": "smtp gmail"}, {"usuario": "no-es-correo"}, {"password": ""}):
        a = {"host": "smtp.gmail.com", "puerto": 587, "usuario": "ivo.nc@gmail.com", "password": "abcd efgh ijkl mnop", **kw}
        with pytest.raises(correo_smtp.SmtpError):
            correo_smtp.guardar(con, store._f, ADM, a["host"], a["puerto"], a["usuario"], a["password"])
    with pytest.raises(correo_smtp.SmtpError, match="remitente"):           # usuario de Brevo no es remitente
        correo_smtp.guardar(con, store._f, ADM, "smtp-relay.brevo.com", 587, "9a1@smtp-brevo.com", "xsmtpsib-1")
    pub = correo_smtp.guardar(con, store._f, ADM, "smtp.gmail.com", 587, "ivo.nc@gmail.com", "abcdefghijklmnop")
    assert pub["configurado"] and pub["remitente"] == "ivo.nc@gmail.com" and "password" not in pub
    assert "abcdefghijklmnop" not in "\n".join(con.iterdump())                 # guardada cifrada
    # vacía = conserva la anterior
    correo_smtp.guardar(con, store._f, ADM, "smtp.gmail.com", 587, "ivo.nc@gmail.com", None, nombre="IVO")
    cfg = correo_smtp.leer(con, store._f)
    assert cfg["password"] == "abcdefghijklmnop" and cfg["nombre"] == "IVO"
    from app.mail_templates import render
    c = render("invitacion_ivo", {"para": "jean@aiep.cl", "nombre": "Jean", "horas": 72, "tipo": "invitacion",
                                  "url": "https://jarvis.lan/?invitacion=abc"})
    correo_smtp.enviar(cfg, "jean@aiep.cl", c["asunto"], c["cuerpo_html"])
    de, para, asunto, to, cred, texto = _FakeSMTP.enviados[-1]
    assert para == "jean@aiep.cl" and to == ["jean@aiep.cl"] and "ivo.nc@gmail.com" in de
    assert cred == ("ivo.nc@gmail.com", "abcdefghijklmnop") and _FakeSMTP.tls[-1] is True
    assert "https://jarvis.lan/?invitacion=abc" in texto and "<p>" not in texto
    with pytest.raises(correo_smtp.SmtpError):
        correo_smtp.enviar(cfg, "a@aiep.cl, b@aiep.cl", "x", "<p>x</p>")
    _FakeSMTP.fallar_login = True
    try:
        with pytest.raises(correo_smtp.SmtpError, match="clave SMTP"):
            correo_smtp.enviar(cfg, "jean@aiep.cl", "x", "<p>x</p>")
    finally:
        _FakeSMTP.fallar_login = False
    correo_smtp.borrar(con, ADM)
    assert not correo_smtp.publica(con, store._f)["configurado"]
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_USER", "otra@gmail.com")
    assert correo_smtp.publica(con, store._f)["origen"] == "env"
