"""Pipeline OCR 100% local: código de barras -> OCR de texto -> regex -> (opcional) VLM local.

Motores (todos locales, sin nube):
- zxing-cpp      : etiquetas AF con código de barras / QR (más confiable que OCR).
- RapidOCR (ONNX): modelos PP-OCRv5 en CPU, sin PaddlePaddle.
- Ollama VLM     : solo fallback para nombre de colaborador o texto ilegible; nunca decide solo.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import re
from dataclasses import dataclass, field

import httpx

from app.config import settings
from app.nomenclature import load_patterns
from app.ocr.patterns import IdPattern, find_ids

log = logging.getLogger("jarvis.ocr")


_PATTERNS: list[IdPattern] | None = None


def patterns() -> list[IdPattern]:
    global _PATTERNS
    if _PATTERNS is None:
        _PATTERNS = load_patterns(settings.nomenclature_csv)
    return _PATTERNS


@dataclass
class RawRead:
    source: str            # barcode | ocr | vlm | text
    text: str
    confidence: float      # 0..1


@dataclass
class OcrResult:
    reads: list[RawRead] = field(default_factory=list)
    ids: list[dict] = field(default_factory=list)     # {value, kind, pattern, corrected, sources, confidence}
    names: list[str] = field(default_factory=list)    # candidatos a nombre de colaborador (texto libre)
    warnings: list[str] = field(default_factory=list)


def _load_image(data: bytes):
    from PIL import Image, ImageOps

    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img).convert("RGB")
    if max(img.size) > 2400:                      # fotos de celular: bajar para velocidad
        img.thumbnail((2400, 2400))
    return img


def read_barcodes(img) -> list[RawRead]:
    try:
        import zxingcpp
    except ImportError:
        return []
    return [RawRead("barcode", r.text, 0.99) for r in zxingcpp.read_barcodes(img) if r.text]


_ocr_engine = None


def read_text(img) -> list[RawRead]:
    global _ocr_engine
    try:
        from rapidocr import RapidOCR
    except ImportError:
        log.warning("RapidOCR no instalado; se omite OCR de texto")
        return []
    import numpy as np

    _ocr_engine = _ocr_engine or RapidOCR()
    res = _ocr_engine(np.asarray(img))
    txts = getattr(res, "txts", None) or ()
    scores = getattr(res, "scores", None) or ()
    return [RawRead("ocr", t, float(s)) for t, s in zip(txts, scores)]


def read_vlm(data: bytes) -> list[RawRead]:
    """Fallback con modelo de visión local en Ollama. Devuelve JSON estricto."""
    if not settings.vlm_model:
        return []
    prompt = (
        "Extrae de la imagen SOLO lo que se lee literalmente. Responde JSON: "
        '{"codigo_af": [], "serie": [], "nombre_colaborador": [], "texto": ""}. '
        "Si algo no se lee con claridad, no lo inventes: deja la lista vacía."
    )
    try:
        r = httpx.post(
            f"{settings.ollama_url}/api/generate",
            json={"model": settings.vlm_model, "prompt": prompt, "format": "json", "stream": False,
                  "images": [base64.b64encode(data).decode()], "options": {"temperature": 0}},
            timeout=120,
        )
        r.raise_for_status()
        payload = json.loads(r.json()["response"])
    except Exception as e:  # noqa: BLE001 - el VLM es opcional
        log.warning("VLM no disponible: %s", type(e).__name__)
        return []
    lines = [*payload.get("codigo_af", []), *payload.get("serie", []), payload.get("texto", "")]
    reads = [RawRead("vlm", str(x), 0.6) for x in lines if x]
    reads += [RawRead("vlm_name", str(n), 0.6) for n in payload.get("nombre_colaborador", []) if n]
    return reads


_NAME_HINT = re.compile(r"\b(?:NOMBRE|COLABORADOR|USUARIO|RESPONSABLE)\s*[:\-]\s*(.+)", re.I)


def _merge(reads: list[RawRead]) -> OcrResult:
    res = OcrResult(reads=reads)
    agg: dict[tuple[str, str], dict] = {}
    for r in reads:
        if r.source == "vlm_name":
            res.names.append(r.text.strip())
            continue
        for m in find_ids(r.text, patterns()):
            key = (m.kind, m.value)
            e = agg.setdefault(key, {"value": m.value, "kind": m.kind, "pattern": m.pattern,
                                     "corrected": m.corrected, "sources": set(), "confidence": 0.0})
            e["sources"].add(r.source)
            # penaliza correcciones automáticas
            e["confidence"] = max(e["confidence"], r.confidence * (0.85 if m.corrected else 1.0))
        h = _NAME_HINT.search(r.text)
        if h:
            res.names.append(h.group(1).strip())
    for e in agg.values():
        if len(e["sources"]) > 1:            # dos motores coinciden -> sube confianza
            e["confidence"] = min(1.0, e["confidence"] + 0.1)
        e["sources"] = sorted(e["sources"])
        res.ids.append(e)
    if any(i["kind"] == "hostname" for i in res.ids):
        res.warnings.append("Se leyó un hostname NCR...: no es número de serie y no se usará como tal.")
    return res


def extract(data: bytes | None = None, text: str = "") -> OcrResult:
    """Punto de entrada común para Teams, burbuja Windows y app móvil."""
    reads: list[RawRead] = []
    if text:
        reads.append(RawRead("text", text, 1.0))
    if data:
        img = _load_image(data)
        reads += read_barcodes(img)
        reads += read_text(img)
        ids_found = any(find_ids(r.text, patterns()) for r in reads if r.source != "text")
        if not ids_found or settings.vlm_always:
            reads += read_vlm(data)
    res = _merge(reads)
    if data and not res.ids:
        res.warnings.append("No se reconoció código AF ni serie en la imagen.")
    return res
