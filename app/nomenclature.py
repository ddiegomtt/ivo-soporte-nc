"""Carga Reglas_Nomenclatura_AIEP.csv si existe.

SUPUESTO (archivo aún no compartido): columnas `nombre,tipo,regex,prefijo,digitos_desde,activo`.
`tipo` ∈ {af, serial, hostname}. Las filas reemplazan al patrón por defecto con el mismo `nombre`.
"""
from __future__ import annotations

import csv
import logging
import re
from pathlib import Path

from app.ocr.patterns import DEFAULT_PATTERNS, IdPattern

log = logging.getLogger("jarvis.nomenclatura")


def load_patterns(path: Path) -> list[IdPattern]:
    patterns = {p.name: p for p in DEFAULT_PATTERNS}
    if not path.exists():
        log.info("Sin %s; uso patrones por defecto", path.name)
        return list(patterns.values())
    with path.open(encoding="utf-8-sig", newline="") as f:
        sample = f.read(2048)
        f.seek(0)
        dialect = csv.Sniffer().sniff(sample, delimiters=",;")
        for row in csv.DictReader(f, dialect=dialect):
            row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            if row.get("activo", "1") in {"0", "no", "false"}:
                patterns.pop(row.get("nombre", ""), None)
                continue
            try:
                re.compile(row["regex"])
            except (KeyError, re.error) as e:
                log.warning("Regla inválida %s: %s", row.get("nombre"), e)
                continue
            patterns[row["nombre"]] = IdPattern(
                name=row["nombre"], kind=row.get("tipo", "af"), regex=row["regex"],
                digits_from=int(row["digitos_desde"]) if row.get("digitos_desde") else None,
                prefix=row.get("prefijo", ""),
            )
    return list(patterns.values())
