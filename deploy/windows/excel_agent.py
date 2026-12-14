"""Agente del nodo Windows 11: aplica operaciones Excel YA APROBADAS.

- Lee la cola desde el servidor (GET /agent/excel-ops) con su X-API-Key.
- Antes de escribir: copia <archivo>.<timestamp>.bak y verifica que la fila sigue
  teniendo el mismo AF/serie (si el Excel cambió, no escribe y reporta conflicto).
- Escribe sobre la copia local sincronizada por OneDrive (EXCEL_ROOT).
- Reporta resultado (POST /agent/excel-ops/ack).

Ejecutar como tarea programada cada 1 min o como servicio (nssm).
Requisitos: pip install openpyxl httpx
"""
from __future__ import annotations

import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

import httpx
from openpyxl import load_workbook
from acceso import cabeceras

SERVER = os.getenv("JARVIS_URL", "https://ivo.lan")
API_KEY = os.environ["JARVIS_AGENT_KEY"]
EXCEL_ROOT = Path(os.getenv("EXCEL_ROOT", r"C:\Users\Public\OneDrive\Soporte_NC\Inventarios"))
VERIFY = os.getenv("JARVIS_CA", True)  # ruta a CA interna si se usa TLS propio


def _headers(ws) -> dict[str, int]:
    return {str(c.value).strip().upper(): c.column for c in ws[1] if c.value}


def apply(op: dict) -> tuple[bool, str]:
    destino, _, fila_txt = op["destino"].partition("#fila")
    archivo, _, hoja = destino.partition("|")
    path = (EXCEL_ROOT / archivo).resolve()
    if EXCEL_ROOT.resolve() not in path.parents:
        return False, "ruta fuera de EXCEL_ROOT"
    if not path.exists():
        return False, f"no existe {archivo}"
    fila = int(fila_txt)
    bak = path.with_suffix(path.suffix + f".{datetime.now():%Y%m%d-%H%M%S}.bak")
    shutil.copy2(path, bak)

    wb = load_workbook(path)
    ws = wb[hoja] if hoja else wb.active
    hdr = _headers(ws)
    esperado = op.get("verificar", {})          # {"COM": "...", "N° SERIE": "..."}
    for col, val in esperado.items():
        actual = ws.cell(fila, hdr[col.upper()]).value if col.upper() in hdr else None
        if str(actual or "").strip().upper() != str(val).strip().upper():
            return False, f"conflicto en fila {fila}: {col}={actual!r}, se esperaba {val!r}"
    for col, val in op["datos"].items():
        if col.upper() not in hdr:
            return False, f"columna {col} no existe en {hoja}"
        ws.cell(fila, hdr[col.upper()]).value = val
    if "FECHA REG/REV" in hdr:
        ws.cell(fila, hdr["FECHA REG/REV"]).value = datetime.now().strftime("%d-%m-%Y")
    wb.save(path)
    return True, f"ok (respaldo {bak.name})"


def main() -> int:
    h = cabeceras(API_KEY)
    with httpx.Client(base_url=SERVER, headers=h, verify=VERIFY, timeout=30) as c:
        ops = c.get("/agent/excel-ops").json()
        for op in ops:
            try:
                ok, msg = apply(op)
            except Exception as e:  # noqa: BLE001
                ok, msg = False, f"{type(e).__name__}: {e}"
            c.post("/agent/excel-ops/ack", json={"solicitud_id": op["solicitud_id"], "op_index": op["op_index"],
                                                 "payload_hash": op["payload_hash"], "ok": ok, "detalle": msg})
            print(op["solicitud_id"], op["op_index"], ok, msg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
