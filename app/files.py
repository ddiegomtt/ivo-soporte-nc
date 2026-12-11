"""Lectura local de archivos subidos al chat: Excel, CSV, PDF, DOCX, TXT. Sin nube."""
from __future__ import annotations

import csv
import hashlib
import io
import re
from collections import Counter
from pathlib import Path

from app.config import settings

ALLOWED = {".xlsx", ".xlsm", ".csv", ".tsv", ".pdf", ".docx", ".txt", ".png", ".jpg", ".jpeg", ".webp"}
MAX_ROWS = 50_000


def upload_dir() -> Path:
    d = settings.data_dir / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save(name: str, data: bytes) -> str:
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED:
        raise ValueError(f"Tipo no soportado: {ext}")
    fid = hashlib.sha256(data).hexdigest()[:16] + ext
    (upload_dir() / fid).write_bytes(data)
    return fid


def _path(fid: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{16}\.[a-z]{3,4}", fid):
        raise ValueError("id de archivo inválido")
    p = upload_dir() / fid
    if not p.exists():
        raise ValueError("archivo no encontrado")
    return p


def table(fid: str, hoja: str | None = None) -> tuple[list[str], list[list[str]], list[str]]:
    """Devuelve (encabezados, filas, hojas). Para Excel usa la hoja indicada o la primera."""
    p = _path(fid)
    if p.suffix in {".csv", ".tsv"}:
        raw = p.read_bytes().decode("utf-8-sig", errors="replace")
        dialect = csv.Sniffer().sniff(raw[:4096], delimiters=",;\t")
        rows = list(csv.reader(io.StringIO(raw), dialect))
        sheets = [p.name]
    elif p.suffix in {".xlsx", ".xlsm"}:
        from openpyxl import load_workbook

        wb = load_workbook(p, read_only=True, data_only=True)
        sheets = wb.sheetnames
        ws = wb[hoja] if hoja in sheets else wb[sheets[0]]
        rows = [["" if v is None else str(v) for v in r] for _, r in zip(range(MAX_ROWS), ws.iter_rows(values_only=True))]
    else:
        raise ValueError("No es una tabla")
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        return [], [], sheets
    return [c.strip() for c in rows[0]], rows[1:], sheets


def text(fid: str, max_chars: int = 20_000) -> str:
    p = _path(fid)
    if p.suffix == ".pdf":
        from pypdf import PdfReader

        return "\n".join((pg.extract_text() or "") for pg in PdfReader(p).pages)[:max_chars]
    if p.suffix == ".docx":
        from docx import Document

        return "\n".join(par.text for par in Document(p).paragraphs)[:max_chars]
    if p.suffix == ".txt":
        return p.read_text(encoding="utf-8", errors="replace")[:max_chars]
    h, rows, _ = table(fid)
    return "\n".join(["\t".join(h)] + ["\t".join(r) for r in rows[:200]])[:max_chars]


def _col(h: list[str], name: str) -> int:
    norm = [x.upper() for x in h]
    if name.upper() in norm:
        return norm.index(name.upper())
    cand = [i for i, x in enumerate(norm) if name.upper() in x]
    if not cand:
        raise ValueError(f"Columna '{name}' no existe. Columnas: {', '.join(h)}")
    return cand[0]


def analyze(fid: str, operacion: str = "describir", columna: str = "", valor: str = "", hoja: str = "") -> dict:
    """Operaciones deterministas: el modelo elige, el código calcula (no inventa cifras)."""
    p = _path(fid)
    if p.suffix in {".pdf", ".docx", ".txt"}:
        t = text(fid)
        if operacion == "buscar" and valor:
            hits = [ln for ln in t.splitlines() if valor.lower() in ln.lower()][:30]
            return {"coincidencias": hits, "total": len(hits)}
        return {"caracteres": len(t), "extracto": t[:4000]}
    h, rows, sheets = table(fid, hoja or None)
    if operacion == "describir":
        return {"hojas": sheets, "columnas": h, "filas": len(rows), "muestra": rows[:5]}
    if operacion == "filtrar":
        i = _col(h, columna)
        res = [dict(zip(h, r)) for r in rows if i < len(r) and valor.lower() in r[i].lower()]
        return {"total": len(res), "filas": res[:30]}
    if operacion == "contar_por":
        i = _col(h, columna)
        c = Counter((r[i].strip() if i < len(r) else "") or "(vacío)" for r in rows)
        return {"total_filas": len(rows), "conteo": c.most_common(30)}
    if operacion == "duplicados":
        i = _col(h, columna)
        c = Counter(r[i].strip().upper() for r in rows if i < len(r) and r[i].strip())
        return {"duplicados": [(k, n) for k, n in c.most_common() if n > 1][:50]}
    if operacion == "buscar" and valor:
        res = [dict(zip(h, r)) for r in rows if any(valor.lower() in c.lower() for c in r)]
        return {"total": len(res), "filas": res[:30]}
    raise ValueError("operacion debe ser describir | filtrar | contar_por | duplicados | buscar")
