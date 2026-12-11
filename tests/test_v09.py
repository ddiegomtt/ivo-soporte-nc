"""v0.9: usuarios y claves en la base, panel admin, vinculación con código e inicio con Microsoft."""
import os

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
