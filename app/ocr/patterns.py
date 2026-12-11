"""Patrones de identificadores AIEP observados en inventarios reales (dic-2026).

Fuentes: INVENTARIO GENERAL SOPORTE NC.xlsx, Maestro_Equipos_v3.xlsx, correos AF.
Si existe Reglas_Nomenclatura_AIEP.csv, app.nomenclature lo carga y SOBRESCRIBE estos defaults.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Confusiones típicas OCR en etiquetas (letra <-> dígito) según la posición esperada.
_TO_DIGIT = str.maketrans({"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8", "G": "6"})
_TO_ALPHA = str.maketrans({"0": "O", "1": "I", "5": "S", "8": "B"})


@dataclass(frozen=True)
class IdPattern:
    name: str          # id del patrón
    kind: str          # "af" | "serial" | "hostname"
    regex: str         # sobre texto normalizado (mayúsculas, sin espacios/guiones sobrantes)
    digits_from: int | None = None  # posición desde la que todo debe ser dígito (para corrección OCR)
    prefix: str = ""                 # prefijo literal requerido para intentar corrección OCR

    @property
    def rx(self) -> re.Pattern:
        return re.compile(rf"(?:(?<![A-Z0-9])|(?<=^S)|(?<=[^A-Z0-9]S)){self.regex}(?![A-Z0-9])")


DEFAULT_PATTERNS: list[IdPattern] = [
    # Activo fijo
    IdPattern("af_com", "af", r"COM\d{12}", digits_from=3, prefix="COM"),        # COM089181010074 / 5CG..001 variantes
    IdPattern("af_ntc", "af", r"NTC\d{12}", digits_from=3, prefix="NTC"),                   # NTC150894010002
    IdPattern("af_oc", "af", r"OC\d{5}-\d{2,3}NC"),                           # OC74485-007NC
    IdPattern("af_num", "af", r"32\d{8}"),                     # 3200013775 (AF nuevo SAP)
    # Series de fabricante
    # HP: 10 caracteres. Prefijos vistos: 5CG(1361) 5CD(112) MXL(71) 8CG(50) 2MQ(35) 2CE 5CQ 4CE 1CZ 5C6
    IdPattern("sn_hp", "serial", r"(?:[1-9]C[A-Z0-9]|MXL|2MQ|CND)[0-9A-Z]{7}"),
    # Lenovo: 8 caracteres. PF2(329) PF3(132) PC1(74) PF4(45) PC2(41) MP2(12). El código de barras
    # Lenovo antepone "S" (SPF2ASV4M): el lookbehind lo deja fuera y se captura igual.
    IdPattern("sn_lenovo", "serial", r"(?:PF|MP|PC|R9|PW)[0-9A-Z]{6}"),
    IdPattern("sn_apple", "serial", r"C02[0-9A-Z]{9}"),
    # Hostname: se detecta SOLO para descartarlo como serie (regla de la guía)
    IdPattern("hostname_nc", "hostname", r"NCR[A-Z0-9]{6,12}"),
]


def normalize_text(raw: str) -> str:
    t = raw.upper()
    t = re.sub(r"[‐-―]", "-", t)                  # guiones unicode
    return t


def fix_ocr_confusions(token: str, p: IdPattern) -> str:
    if p.digits_from is None:
        return token
    head, tail = token[: p.digits_from], token[p.digits_from:]
    return head.translate(_TO_ALPHA) + tail.translate(_TO_DIGIT)


@dataclass
class Match:
    value: str
    kind: str
    pattern: str
    corrected: bool


def find_ids(text: str, patterns: list[IdPattern] | None = None) -> list[Match]:
    patterns = patterns or DEFAULT_PATTERNS
    out: dict[tuple[str, str], Match] = {}
    for line in normalize_text(text).splitlines() or [""]:
        compact = re.sub(r"\s+", "", line)
        for candidate_text in {line, compact}:
            for p in patterns:
                for m in p.rx.finditer(candidate_text):
                    out.setdefault((p.kind, m.group(0)), Match(m.group(0), p.kind, p.name, False))
                # segunda pasada: corregir confusiones en tokens con prefijo correcto
                if p.digits_from is not None and p.prefix:
                    loose = re.compile(rf"{p.prefix}[0-9A-Z]{{10,14}}")
                    for m in loose.finditer(candidate_text):
                        fixed = fix_ocr_confusions(m.group(0), p)
                        if fixed != m.group(0) and p.rx.fullmatch(fixed):
                            out.setdefault((p.kind, fixed), Match(fixed, p.kind, p.name, True))
    return list(out.values())
