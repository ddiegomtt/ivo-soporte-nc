"""Importa Excel/CSV de inventario al espejo SQLite (solo lectura del origen).

Uso:
  python -m app.importers.inventory_import "INVENTARIO GENERAL SOPORTE NC.xlsx" --hoja "NOTEBOOK NC"
  python -m app.importers.inventory_import dotacion.xlsx --colaboradores --hoja Hoja1
"""
from __future__ import annotations

import argparse
import csv
import unicodedata
from pathlib import Path

from app import db

# Alias de encabezados vistos en las planillas reales -> campo interno
ALIAS = {
    "af": ["COM", "N° AF", "AF", "CODIGO AF", "CÓDIGO AF", "NÚMERO DE ETIQUETA AF"],
    "serie": ["N° SERIE", "N/S", "SERIE", "SERIAL NUMBER", "NUMERO DE SERIE"],
    "marca": ["MARCA", "FABRICANTE", "MANUFACTURER"],
    "modelo": ["MODELO", "MODELO DE EQUIPO", "MODELO EQUIPO", "MODEL"],
    "estado": ["ESTADO"],
    "ubicacion": ["UBICACIÓN", "UBICACION"],
    "colaborador": ["COLABORADOR", "NOMBRE COLABORADOR", "NOMBRE"],
    "correo": ["CORREO", "MAIL", "PMAIL", "CORREO ELECTRÓNICO"],
    "cargo": ["CARGO"],
    "sede": ["SEDE"],
}


def _k(s) -> str:
    s = unicodedata.normalize("NFC", str(s or "")).strip().upper()
    return " ".join(s.split())


def map_headers(headers: list) -> dict[str, int]:
    """Resuelve encabezados duplicados (ej. NOTEBOOK NC tiene CORREO y COM dos veces):
    COM = primera aparición; CORREO = la que viene después de COLABORADOR."""
    hk = [_k(h) for h in headers]
    out: dict[str, int] = {}
    for field, names in ALIAS.items():
        idx = [i for i, h in enumerate(hk) if h in {_k(n) for n in names}]
        if not idx:
            continue
        if field == "correo" and "colaborador" in out:
            after = [i for i in idx if i > out["colaborador"]]
            out[field] = after[0] if after else idx[0]
        else:
            out[field] = idx[0]
    return out


def _rows(path: Path, hoja: str | None):
    if path.suffix.lower() in {".csv", ".tsv"}:
        with path.open(encoding="utf-8-sig", newline="") as f:
            sample = f.read(2048); f.seek(0)
            yield from csv.reader(f, csv.Sniffer().sniff(sample, delimiters=",;\t"))
        return
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb[hoja] if hoja else wb.active
    for r in ws.iter_rows(values_only=True):
        yield list(r)


def import_equipos(con, path: Path, hoja: str | None, replace: bool = True) -> int:
    it = _rows(path, hoja)
    m = map_headers(next(it))
    if "af" not in m and "serie" not in m:
        raise SystemExit(f"No encuentro columnas AF/serie en {path.name}:{hoja}")
    fuente = f"{path.name}|{hoja or ''}"
    n = 0
    with db.tx(con):
        if replace:
            con.execute("DELETE FROM equipos WHERE fuente=?", (fuente,))
        for fila, row in enumerate(it, start=2):
            get = lambda f: (str(row[m[f]]).strip() if f in m and m[f] < len(row) and row[m[f]] not in (None, "") else None)
            if not get("af") and not get("serie"):
                continue
            con.execute(
                "INSERT INTO equipos(af,serie,marca,modelo,estado,ubicacion,colaborador,correo,cargo,sede,fuente,fila)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (get("af"), get("serie"), get("marca"), get("modelo"), get("estado"), get("ubicacion"),
                 get("colaborador"), (get("correo") or "").lower() or None, get("cargo"), get("sede"), fuente, fila))
            n += 1
    return n


def import_colaboradores(con, path: Path, hoja: str | None) -> int:
    it = _rows(path, hoja)
    m = map_headers(next(it))
    n = 0
    with db.tx(con):
        for row in it:
            get = lambda f: (str(row[m[f]]).strip() if f in m and m[f] < len(row) and row[m[f]] else None)
            if not (get("correo") and get("colaborador")):
                continue
            con.execute("INSERT INTO colaboradores(correo,nombre,cargo,sede,vigente) VALUES (?,?,?,?,1) "
                        "ON CONFLICT(correo) DO UPDATE SET nombre=excluded.nombre, cargo=excluded.cargo, "
                        "sede=excluded.sede, vigente=1",
                        (get("correo").lower(), get("colaborador"), get("cargo"), get("sede")))
            n += 1
    return n


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("archivo", type=Path)
    ap.add_argument("--hoja")
    ap.add_argument("--colaboradores", action="store_true")
    a = ap.parse_args()
    con = db.connect()
    n = (import_colaboradores if a.colaboradores else import_equipos)(con, a.archivo, a.hoja)
    print(f"{n} filas importadas desde {a.archivo.name}")
