"""Versión única de IVO: el archivo VERSION de la raíz del repositorio.

Lo leen el servidor (/health, OpenAPI), el programa de Windows (IVO.csproj), el instalador (workflow) y
el actualizador de la VM (actualizar.sh). Para publicar una versión nueva se cambia SOLO ese archivo."""
from __future__ import annotations

import re
from pathlib import Path

_RAIZ = Path(__file__).resolve().parent.parent
_SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def leer(archivo: Path = _RAIZ / "VERSION") -> str:
    try:
        v = archivo.read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"
    return v if _SEMVER.match(v) else "0.0.0"


def tupla(v: str | None) -> tuple[int, int, int]:
    m = _SEMVER.match((v or "").strip().lstrip("v"))
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)  # type: ignore[return-value]


VERSION = leer()
