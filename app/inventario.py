"""Actualizar la base de equipos desde un Excel/CSV que el usuario manda por el chat.

1) previsualizar(): detecta la hoja y la fila de encabezados, compara con la base y crea una importación
   en `pending_approval` con payload_hash (SHA-256 del archivo + hoja + filas leídas). Nada se escribe aún.
2) aplicar(): solo con permiso «aprobar» (y 2FA si la tiene); verifica que el hash no cambió y hace upsert:
   actualiza equipos existentes (por COM/AF o, si no hay, por serie) e inserta los nuevos. No borra nada:
   los equipos que están en la base y no en el archivo se informan, no se eliminan.
"""
from __future__ import annotations

import hashlib
import json
import uuid

from app import db, files
from app.importers.inventory_import import map_headers

CAMPOS = ("af", "serie", "marca", "modelo", "estado", "ubicacion", "colaborador", "correo", "cargo", "sede")
MAX_FILAS = 50_000


class InventarioError(ValueError):
    pass


def _leer(fid: str, hoja: str = "") -> tuple[str, list[dict], int]:
    """Devuelve (hoja, filas normalizadas, fila_encabezado). Busca la hoja/fila con columnas COM o serie."""
    p = files._path(fid)
    if p.suffix in {".csv", ".tsv"}:
        enc, filas, hojas = files.table(fid)
        cand = [(hojas[0], [enc] + filas)]
    elif p.suffix in {".xlsx", ".xlsm"}:
        from openpyxl import load_workbook
        wb = load_workbook(p, read_only=True, data_only=True)
        nombres = [hoja] if hoja in wb.sheetnames else wb.sheetnames
        cand = []
        for n in nombres:
            rows = [["" if v is None else str(v).strip() for v in r]
                    for _, r in zip(range(MAX_FILAS), wb[n].iter_rows(values_only=True))]
            cand.append((n, rows))
    else:
        raise InventarioError("Mándame un Excel (.xlsx) o CSV con el inventario.")
    mejor = None
    for nombre, rows in cand:
        for i, r in enumerate(rows[:20]):
            m = map_headers(r)
            if "af" in m or "serie" in m:
                puntaje = len(m) * 100000 + len(rows)
                if not mejor or puntaje > mejor[0]:
                    mejor = (puntaje, nombre, rows, i, m)
                break
    if not mejor:
        raise InventarioError("No encontré columnas de COM/AF ni de serie en el archivo.")
    _, nombre, rows, ih, m = mejor
    out = []
    for r in rows[ih + 1:]:
        d = {f: (r[c].strip() if c < len(r) and r[c] and r[c].strip() else None) for f, c in m.items()}
        if not d.get("af") and not d.get("serie"):
            continue
        if d.get("correo"):
            d["correo"] = d["correo"].lower()
        out.append(d)
    return nombre, out, ih + 1


def _existente(con, d: dict):
    if d.get("af"):
        r = con.execute("SELECT * FROM equipos WHERE upper(af)=? ORDER BY id LIMIT 1", (d["af"].upper(),)).fetchone()
        if r:
            return r
    if d.get("serie"):
        return con.execute("SELECT * FROM equipos WHERE upper(serie)=? ORDER BY id LIMIT 1",
                           (d["serie"].upper(),)).fetchone()
    return None


def _diff(con, filas: list[dict]) -> dict:
    nuevos, cambios, iguales, ejemplos = 0, 0, 0, []
    vistos = set()
    for d in filas:
        r = _existente(con, d)
        if r is None:
            nuevos += 1
            if len(ejemplos) < 5:
                ejemplos.append({"tipo": "nuevo", "af": d.get("af"), "serie": d.get("serie"),
                                 "colaborador": d.get("colaborador")})
            continue
        vistos.add(r["id"])
        dif = {f: [r[f], d[f]] for f in CAMPOS if f in d and d[f] is not None and (r[f] or "") != d[f]}
        if dif:
            cambios += 1
            if len(ejemplos) < 5:
                ejemplos.append({"tipo": "cambio", "af": r["af"], "serie": r["serie"],
                                 "cambios": {k: f"{v[0] or '—'} → {v[1]}" for k, v in list(dif.items())[:3]}})
        else:
            iguales += 1
    total_base = con.execute("SELECT count(*) FROM equipos").fetchone()[0]
    return {"filas": len(filas), "nuevos": nuevos, "cambios": cambios, "sin_cambios": iguales,
            "solo_en_base": max(total_base - len(vistos), 0), "ejemplos": ejemplos}


def _hash(fid: str, hoja: str, filas: list[dict]) -> str:
    h = hashlib.sha256(files._path(fid).read_bytes())
    h.update(json.dumps([hoja, filas], ensure_ascii=False, sort_keys=True).encode())
    return h.hexdigest()


def previsualizar(con, usuario: str, fid: str, hoja: str = "", nombre: str = "") -> dict:
    hoja, filas, fila_enc = _leer(fid, hoja)
    if not filas:
        raise InventarioError("La hoja no tiene equipos con COM o serie.")
    res = _diff(con, filas)
    res.update({"hoja": hoja, "fila_encabezados": fila_enc,
                "columnas": sorted({k for f in filas for k, v in f.items() if v})})
    iid = "imp" + uuid.uuid4().hex[:8]
    ph = _hash(fid, hoja, filas)
    with db.tx(con):
        con.execute("INSERT INTO importaciones(id, usuario, archivo, hoja, nombre, resumen_json, payload_hash) "
                    "VALUES (?,?,?,?,?,?,?)", (iid, usuario, fid, hoja, nombre[:120], json.dumps(res), ph))
        db.audit(con, usuario, "importacion_creada", iid, f"{res['nuevos']} nuevos · {res['cambios']} cambios")
    return {"id": iid, "estado": "pending_approval", "hash8": ph[:8], **res}


def obtener(con, iid: str) -> dict:
    r = con.execute("SELECT * FROM importaciones WHERE id=?", (iid,)).fetchone()
    if not r:
        raise InventarioError("Importación no encontrada")
    return {**{k: r[k] for k in r.keys() if k != "resumen_json"}, "resumen": json.loads(r["resumen_json"])}


def aplicar(con, iid: str, quien: str) -> dict:
    imp = obtener(con, iid)
    if imp["estado"] != "pending_approval":
        raise InventarioError(f"La importación ya está {imp['estado']}")
    hoja, filas, _ = _leer(imp["archivo"], imp["hoja"] or "")
    if _hash(imp["archivo"], hoja, filas) != imp["payload_hash"]:
        raise InventarioError("El archivo cambió desde la vista previa: vuelve a mandarlo.")
    fuente = f"{imp['nombre'] or imp['archivo']}|{hoja}"
    ins = upd = 0
    with db.tx(con):
        for i, d in enumerate(filas, start=2):
            r = _existente(con, d)
            if r is None:
                con.execute("INSERT INTO equipos(" + ",".join(CAMPOS) + ",fuente,fila) VALUES (" +
                            ",".join("?" * (len(CAMPOS) + 2)) + ")", (*[d.get(f) for f in CAMPOS], fuente, i))
                ins += 1
                continue
            cambios = {f: d[f] for f in CAMPOS if d.get(f) is not None and (r[f] or "") != d[f]}
            if cambios:
                con.execute("UPDATE equipos SET " + ", ".join(f"{f}=?" for f in cambios) +
                            ", importado_en=datetime('now') WHERE id=?", (*cambios.values(), r["id"]))
                upd += 1
        con.execute("UPDATE importaciones SET estado='aplicada', decidido_por=?, decidido_en=datetime('now') "
                    "WHERE id=?", (quien, iid))
        db.audit(con, quien, "importacion_aplicada", iid, f"{ins} nuevos · {upd} actualizados")
    return {"id": iid, "estado": "aplicada", "insertados": ins, "actualizados": upd}


def rechazar(con, iid: str, quien: str) -> dict:
    with db.tx(con):
        n = con.execute("UPDATE importaciones SET estado='rechazada', decidido_por=?, decidido_en=datetime('now') "
                        "WHERE id=? AND estado='pending_approval'", (quien, iid)).rowcount
        if n:
            db.audit(con, quien, "importacion_rechazada", iid)
    if not n:
        raise InventarioError("Importación no encontrada o ya decidida")
    return {"id": iid, "estado": "rechazada"}


def estadisticas(con) -> dict:
    tot = con.execute("SELECT count(*) FROM equipos").fetchone()[0]
    por = lambda col: [dict(r) for r in con.execute(
        f"SELECT coalesce(nullif({col},''),'(sin dato)') AS valor, count(*) AS n FROM equipos GROUP BY 1 "
        "ORDER BY n DESC LIMIT 10")]
    asign = con.execute("SELECT count(*) FROM equipos WHERE coalesce(colaborador,'')<>''").fetchone()[0]
    return {"total": tot, "asignados": asign, "sin_asignar": tot - asign, "por_estado": por("estado"),
            "por_marca": por("marca"), "por_sede": por("sede"),
            "ultima_importacion": con.execute("SELECT max(importado_en) FROM equipos").fetchone()[0]}


_FILTROS = ("marca", "modelo", "estado", "sede", "colaborador")


def valores(con, campo: str, limite: int = 60) -> list[str]:
    """Valores distintos de un campo (para reconocer «los Lenovo», «sede Viña» en una pregunta)."""
    assert campo in _FILTROS
    return [r[0] for r in con.execute(
        f"SELECT {campo} FROM equipos WHERE coalesce({campo},'')<>'' GROUP BY 1 ORDER BY count(*) DESC LIMIT ?",
        (limite,))]


def listar(con, limite: int = 15, asignado: bool | None = None, **filtros) -> dict:
    """Equipos filtrados por marca/modelo/estado/sede/colaborador (contiene, sin mayúsculas) y asignado sí/no."""
    cond, args = [], []
    for k, v in filtros.items():
        if k in _FILTROS and v:
            cond.append(f"lower(coalesce({k},'')) LIKE ?")
            args.append(f"%{str(v).lower()}%")
    if asignado is not None:
        cond.append("coalesce(colaborador,'')<>''" if asignado else "coalesce(colaborador,'')=''")
    where = (" WHERE " + " AND ".join(cond)) if cond else ""
    total = con.execute(f"SELECT count(*) FROM equipos{where}", args).fetchone()[0]
    rows = con.execute(f"SELECT af, serie, marca, modelo, estado, colaborador, sede FROM equipos{where} "
                       "ORDER BY marca, modelo, af LIMIT ?", (*args, limite)).fetchall()
    por_modelo = [dict(r) for r in con.execute(
        f"SELECT coalesce(nullif(modelo,''),'(sin modelo)') AS valor, count(*) AS n FROM equipos{where} "
        "GROUP BY 1 ORDER BY n DESC LIMIT 6", args)]
    return {"total": total, "equipos": [dict(r) for r in rows], "por_modelo": por_modelo,
            "filtros": {k: v for k, v in filtros.items() if v} | ({} if asignado is None else {"asignado": asignado})}


def exportar_xlsx(con) -> bytes:
    """Toda la base de equipos en un Excel con filtros y encabezado fijo, para verla completa."""
    from io import BytesIO

    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Equipos"
    cols = ("af", "serie", "marca", "modelo", "estado", "colaborador", "correo", "cargo", "sede", "ubicacion",
            "fuente", "importado_en")
    ws.append(["COM / AF", "Serie", "Marca", "Modelo", "Estado", "Colaborador", "Correo", "Cargo", "Sede",
               "Ubicación", "Origen", "Importado"])
    for r in con.execute(f"SELECT {', '.join(cols)} FROM equipos ORDER BY marca, modelo, af"):
        ws.append([r[c] for c in cols])
    ws.auto_filter.ref = ws.dimensions
    ws.freeze_panes = "A2"
    for letra, ancho in zip("ABCDEFGHIJKL", (14, 16, 10, 22, 12, 26, 30, 22, 14, 14, 18, 18)):
        ws.column_dimensions[letra].width = ancho
    out = BytesIO()
    wb.save(out)
    return out.getvalue()
