"""Procedimientos de punta a punta: un caso avanza solo a medida que llegan las respuestas por correo.

Asignación de equipo (/asignar), como se hace en los correos de 2026:
  1. autorizacion  borrador «Autorización entrega de equipo <Nombre>» a Michael Arce   → espera «Autorizado.»
  2. datos         borrador en el mismo hilo al colaborador con el formulario de la GD → espera sus datos
  3. ticket        solicitud por aprobar: ticket Aranda «Administración / Guía de despacho» + inventario
                   → espera el correo «Requerimiento N° NNNNNN asignado» con la serie o el AF
  4. af            espera «requerimiento atendido» de Activo Fijo → caso hecho
Ivo nunca envía: deja borradores y solicitudes con compuerta. Nunca guarda RUT (lo escribe el colaborador)."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import unicodedata

from app import approvals, casos, drafts, notify
from app.schemas import ColaboradorRef, EquipoRef, Extraccion, Operacion, Propuesta
from app.security import redact_secrets

AUTORIZAN = {c.strip().lower() for c in os.environ.get("IVO_AUTORIZAN", "michael.arce@aiep.cl").split(",") if c.strip()}
PASOS = {"autorizacion": "esperando la autorización", "datos": "esperando los datos del colaborador",
         "ticket": "ticket de GD por aprobar y subir", "af": "esperando que Activo Fijo atienda el requerimiento"}
CAMPOS_GD = ("Nombre y Apellido", "Cargo del Responsable", "Jefatura Directa", "Sede", "Correo Electrónico",
             "Tipo de contrato", "Dirección Particular del Responsable", "Comuna", "Ciudad", "Teléfono",
             "Centro de Costo (solo en caso de despacho)")
_ETIQUETAS = CAMPOS_GD + ("Rut", "Descripción del Activo", "Descripción de Activos", "Serie", "Número de Etiqueta AF",
                          "Accesorios")
_IGNORAR = re.compile(r"^\s*(respuesta autom[aá]tica|no se puede entregar|recuperar|informe de recuperaci)", re.I)
_PREFIJO = re.compile(r"^\s*((re|rv|fw|fwd|reenviar|resp)\s*:\s*)+", re.I)
_CITA = re.compile(r"^\s*(De|From)\s*:\s", re.M)
_TICKET = re.compile(r"requerimiento\s*n[°º.]?\s*(\d{4,})", re.I)


class FlujoError(ValueError):
    pass


def _n(t: str) -> str:
    return " ".join(unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower().split())


def clave_hilo(asunto: str) -> str:
    return _n(_PREFIJO.sub("", asunto or ""))


def _nuevo(cuerpo: str) -> str:
    """Solo lo que escribió el remitente: corta en el primer encabezado citado (De:/From:)."""
    m = _CITA.search(cuerpo or "")
    return (cuerpo or "")[:m.start()] if m else (cuerpo or "")


def _nombre_de_correo(correo: str) -> str:
    return " ".join(p.capitalize() for p in re.split(r"[._]", correo.split("@")[0]) if p and not p.isdigit())


def leer_datos_gd(cuerpo: str) -> dict:
    """Formulario de la GD tal como vuelve en la respuesta (texto plano de Outlook: «Campo: valor» o
    campo y valor en líneas/celdas seguidas). Toma el primer valor no vacío de cada campo. Nunca lee el RUT."""
    lineas = [x.strip() for x in (cuerpo or "").replace("\t", "\n").splitlines()]
    etiquetas = {_n(e) for e in _ETIQUETAS}
    out: dict[str, str] = {}
    for i, ln in enumerate(lineas):
        for campo in CAMPOS_GD:
            if campo in out:
                continue
            m = re.match(re.escape(campo) + r"(?:\s*:\s*|\s+|$)(.*)$", ln, re.I)
            if not m:
                continue
            valor = m.group(1).strip()
            if not valor:
                sig = next((x for x in lineas[i + 1:] if x), "")
                valor = "" if _n(sig.rstrip(":")) in etiquetas or _n(sig.split(":")[0]) in etiquetas else sig
            valor = redact_secrets(valor.lstrip("@").strip())[:200]
            if valor and "[COMPLETAR" not in valor:
                out[campo] = valor
    return out


def _guardar(con, cid: str, paso: str, datos: dict, estado: str = "esperando") -> None:
    con.execute("UPDATE casos SET flujo='asignacion', paso=?, flujo_datos=?, estado=? WHERE id=?",
                (paso, json.dumps(datos, ensure_ascii=False), estado, cid))
    casos.evento(con, cid, datos.get("usuario"), "paso", PASOS.get(paso, paso))


def _datos(caso) -> dict:
    return json.loads(caso["flujo_datos"] or "{}")


def iniciar_asignacion(con: sqlite3.Connection, usuario: str, propuesta: Propuesta, destinatario: str = "") -> dict:
    """Crea el caso y el borrador de autorización con lo que se sabe; lo que falta va marcado para completar."""
    c, e = propuesta.colaborador, propuesta.equipo
    if not c:
        correo = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", destinatario or "")
        if not correo:
            raise FlujoError("No encontré al colaborador en la base. Indica su correo institucional.")
        c = ColaboradorRef(nombre=_nombre_de_correo(correo.group(0)), correo=correo.group(0).lower())
    if not e:
        ids = {i.kind: i.value for i in propuesta.evidencia.ids}
        if not (ids.get("af") or ids.get("serial")):
            raise FlujoError("Indica el COM o la serie del equipo, o adjunta la foto de la etiqueta.")
        e = EquipoRef(af=ids.get("af"), serie=ids.get("serial"))
    faltan = [n for n, v in (("cargo", c.cargo), ("etiqueta AF", e.af), ("serie", e.serie),
                             ("marca y modelo", e.modelo)) if not v]
    avisos = [x for x in propuesta.problemas if "asignado a" in x or "Estado del equipo" in x]
    nota = " ".join(([f"Completar: {', '.join(faltan)}."] if faltan else []) + avisos)
    datos = {"usuario": usuario, "colaborador": c.model_dump(), "equipo": e.model_dump(), "avisos": avisos}
    equipo_txt = " ".join(filter(None, (e.marca, e.modelo))) or "equipo"
    cid = casos.crear(con, tipo="asignacion", titulo=f"Asignación {equipo_txt} a {c.nombre}", solicitante=c.correo or "",
                      origen="chat", usuario=usuario, avisar=False)
    con.execute("UPDATE casos SET asignado_a=? WHERE id=?", (usuario, cid))
    bid = drafts.create(con, usuario, "autorizacion_entrega",
                        {"colaborador": c.nombre, "cargo": c.cargo or "[COMPLETAR CARGO]", "nota_revision": nota},
                        revision=True)
    datos["hilo_asunto"] = drafts.get(con, bid)["payload_json"]["asunto"]
    datos["hilo"] = clave_hilo(datos["hilo_asunto"])
    _guardar(con, cid, "autorizacion", datos)
    return {"caso_id": cid, "borrador_id": bid, "colaborador": c.nombre, "equipo": equipo_txt, "faltan": faltan,
            "avisos": avisos}


def _borrador_datos_gd(con, caso, d: dict, asunto_hilo: str) -> tuple[str, bool]:
    c, e = d["colaborador"], d["equipo"]
    falta = [n for n, v in (("etiqueta AF", e.get("af")), ("descripción del activo", e.get("modelo"))) if not v]
    nota = f"Completar {' y '.join(falta)} antes de enviar." if falta else ""
    # Diego, 14/12: completo y con correo, se envía solo; si falta algo queda como borrador para revisar
    enviar = not nota and bool(c.get("correo"))
    return drafts.create(con, d["usuario"], "datos_gd", enviar=enviar, datos={
        "para": [c["correo"]] if c.get("correo") else [], "cc": ["SoporteNC@aiep.cl"], "hilo_asunto": asunto_hilo,
        "nota_revision": nota,
        "equipo": {"af": e.get("af") or "[COMPLETAR ETIQUETA AF]", "serie": e.get("serie") or "",
                   "marca": e.get("marca") or "", "modelo": e.get("modelo") or ""},
        "datos": {"Nombre y Apellido": c["nombre"], "Correo Electrónico": c.get("correo") or "",
                  "Cargo del Responsable": c.get("cargo") or "", "Sede": c.get("sede") or ""},
        "accesorios": "AC ADAPTER CARGADOR"}), enviar


def _solicitud_gd(con, caso, d: dict) -> approvals.SolicitudOut:
    c, e, g = d["colaborador"], d["equipo"], d["gd"]
    desc = "Estimados, favor su ayuda con la siguiente guía.\n" + "\n".join(
        [f"{k}: {g.get(k, c['nombre'] if k == 'Nombre y Apellido' else '')}" for k in CAMPOS_GD[:1]] +
        ["Rut: (copiar desde la respuesta del colaborador; Ivo no guarda RUT)"] +
        [f"{k}: {g.get(k, '')}" for k in CAMPOS_GD[1:]] +
        [f"Descripción del Activo: {' '.join(filter(None, (e.get('marca'), e.get('modelo'))))}",
         f"Serie: {e.get('serie') or ''}", f"Número de Etiqueta AF: {e.get('af') or ''}", "Accesorios: AC ADAPTER CARGADOR"])
    col = ColaboradorRef(**{**c, "cargo": g.get("Cargo del Responsable") or c.get("cargo"),
                            "sede": g.get("Sede") or c.get("sede")})
    eq = EquipoRef(**e)
    ops = [Operacion(tipo="ticket_handoff", destino="aranda", datos={
        "tipo": "requerimiento", "categoria": casos.CATEGORIA_ARANDA["asignacion"], "afectado": d["usuario"],
        "asignar_a": "Jose.Adames@aiep.cl", "descripcion": desc, "caso_id": caso["id"],
        # el agente Aranda del PC lee el RUT de este hilo en Outlook al llenar la GD; el servidor nunca lo ve
        "hilo_asunto": d.get("hilo_asunto", ""), "correo_colaborador": c.get("correo") or ""})]
    if eq.fuente and eq.fila:
        ops.insert(0, Operacion(tipo="excel_update", destino=f"{eq.fuente}#fila{eq.fila}",
                                datos={"ESTADO": "EN USO", "COLABORADOR": col.nombre.upper(), "CORREO": col.correo,
                                       "CARGO": col.cargo}, verificar={k: v for k, v in {"COM": eq.af,
                                                                                          "N° SERIE": eq.serie}.items() if v}))
    p = Propuesta(accion="asignacion", equipo=eq, colaborador=col, operaciones=ops,
                  evidencia=Extraccion(texto_usuario=f"flujo asignación caso {caso['id']}"))
    out = approvals.create(con, p, "api", d["usuario"], origen_ref=f"caso:{caso['id']}")
    con.execute("UPDATE casos SET solicitud_id=? WHERE id=?", (out.id, caso["id"]))
    return out


def avanzar_por_correo(con: sqlite3.Connection, asunto: str, remitente: str, cuerpo: str) -> str | None:
    """Si el correo responde a un caso con procedimiento en curso, lo avanza. Devuelve el id del caso o None."""
    if _IGNORAR.match(asunto or ""):
        return None
    rem, nuevo = (remitente or "").strip().lower(), _n(_nuevo(cuerpo))
    abiertos = con.execute(f"SELECT * FROM casos WHERE flujo='asignacion' AND estado IN {casos.ABIERTOS}").fetchall()
    hilo, tk = clave_hilo(asunto), _TICKET.search(asunto or "")
    for caso in abiertos:
        d, paso = _datos(caso), caso["paso"]
        mismo_hilo = hilo and hilo == d.get("hilo")
        if paso == "autorizacion" and mismo_hilo and rem in AUTORIZAN:
            if re.search(r"\bno (se )?autoriz", nuevo) or not re.search(r"\bautorizad", nuevo):
                casos.evento(con, caso["id"], None, "correo", f"{rem}: respuesta sin «autorizado»; revisar")
                notify.publicar(con, "Respuesta a la autorización", f"Revisa el hilo: {asunto[:120]}", caso["id"],
                                usuario=d["usuario"], tipo="respuesta")
                return caso["id"]
            bid, enviado = _borrador_datos_gd(con, caso, d, asunto)
            _guardar(con, caso["id"], "datos", d)
            notify.publicar(con, "Asignación autorizada", f"{d['colaborador']['nombre']}: " + (
                "envío el formulario de datos para la GD en el hilo." if enviado else
                "dejé en Outlook el borrador con el formulario de datos para la GD (falta un dato). Revísalo y envíalo."),
                caso["id"], usuario=d["usuario"], push_titulo="Asignación autorizada", tipo="flujo")
            casos.evento(con, caso["id"], None, "borrador", f"datos_gd:{bid}")
            return caso["id"]
        if paso == "datos" and mismo_hilo and rem != d["usuario"].lower() and rem not in AUTORIZAN:
            g = leer_datos_gd(cuerpo)
            if not all(g.get(k) for k in ("Cargo del Responsable", "Jefatura Directa", "Sede")):
                casos.evento(con, caso["id"], None, "correo", f"{rem}: respuesta sin todos los datos de la GD")
                notify.publicar(con, "Respuesta incompleta", f"{d['colaborador']['nombre']} respondió sin todos los "
                                "datos de la GD", caso["id"], usuario=d["usuario"], tipo="respuesta")
                return caso["id"]
            d["gd"] = g
            out = _solicitud_gd(con, caso, d)
            _guardar(con, caso["id"], "ticket", d, estado="en_curso")
            notify.publicar(con, "Datos para la GD recibidos", f"{d['colaborador']['nombre']}: ticket de GD e inventario "
                            f"listos. Para aprobar: /aprobar {out.id[:8]} {out.payload_hash[:8]}", caso["id"],
                            usuario=d["usuario"], push_titulo="Datos para la GD recibidos", tipo="flujo")
            return caso["id"]
        e = d.get("equipo", {})
        ids = [x.lower() for x in (e.get("serie"), e.get("af")) if x]
        if paso in ("ticket", "af") and tk and any(i in (cuerpo or "").lower() for i in ids):
            if not caso["ticket_ref"]:
                con.execute("UPDATE casos SET ticket_ref=? WHERE id=?", (tk.group(1), caso["id"]))
                casos.evento(con, caso["id"], None, "ticket", tk.group(1))
            if paso == "ticket":
                _guardar(con, caso["id"], "af", d)
            if "requerimiento atendido" in nuevo:
                casos.actualizar(con, caso["id"], d["usuario"], estado="hecho", nota="AF: requerimiento atendido")
                consulta = re.search(r"devuelt|ambos equipos|en tu poder|en su poder", nuevo)
                notify.publicar(con, "Asignación cerrada" if not consulta else "AF cerró la GD y pregunta algo",
                                f"{d['colaborador']['nombre']}: requerimiento {tk.group(1)} atendido." +
                                (" AF consulta por otro equipo: responde en el mismo hilo (proc. 6)." if consulta else ""),
                                caso["id"], usuario=d["usuario"], tipo="flujo")
            return caso["id"]
    return None

