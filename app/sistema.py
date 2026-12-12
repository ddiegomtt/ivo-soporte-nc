"""Estado de la máquina de IVO (RAM, CPU, disco, modelo) y recomendaciones de upgrade u optimización.
Lee /proc dentro del contenedor (muestra los recursos de la VM) y la API local de Ollama."""
from __future__ import annotations

import os
import shutil
import time
from collections import deque
from pathlib import Path

import httpx

from app.config import settings

LATENCIAS: deque[float] = deque(maxlen=50)          # segundos por respuesta del modelo (últimas 50)


def registrar_latencia(seg: float) -> None:
    LATENCIAS.append(round(seg, 2))


def _meminfo() -> dict:
    d = {}
    try:
        for ln in Path("/proc/meminfo").read_text().splitlines():
            k, v = ln.split(":", 1)
            d[k] = int(v.split()[0]) * 1024
    except OSError:
        pass
    return d


def _cpu_pct(intervalo: float = 0.4) -> float | None:
    def leer():
        p = Path("/proc/stat").read_text().splitlines()[0].split()[1:]
        v = list(map(int, p))
        return sum(v), v[3] + (v[4] if len(v) > 4 else 0)
    try:
        t1, i1 = leer()
        time.sleep(intervalo)
        t2, i2 = leer()
        return round(100 * (1 - (i2 - i1) / max(1, t2 - t1)), 1)
    except (OSError, ValueError, IndexError):
        return None


def _uptime() -> float | None:
    try:
        return float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError):
        return None


def _ollama() -> dict:
    out = {"modelo": settings.llm_model, "contexto": int(os.getenv("OLLAMA_CONTEXT_LENGTH", "4096")), "cargado": False}
    try:
        with httpx.Client(timeout=3) as c:
            ps = c.get(f"{settings.ollama_url}/api/ps").json().get("models", [])
            m = next((x for x in ps if x.get("name", "").startswith(settings.llm_model.split(":")[0])), None)
            if m:
                out.update(cargado=True, ram_modelo=m.get("size", 0), en_gpu=m.get("size_vram", 0) > 0)
            out["instalados"] = [x["name"] for x in c.get(f"{settings.ollama_url}/api/tags").json().get("models", [])]
    except (httpx.HTTPError, ValueError, KeyError):
        out["error"] = "Ollama no respondió"
    return out


def _gb(b: float) -> float:
    return round(b / 1024 ** 3, 1)


def estado() -> dict:
    mem = _meminfo()
    total, libre = mem.get("MemTotal", 0), mem.get("MemAvailable", 0)
    swap_usada = mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)
    data = settings.data_dir if settings.data_dir.exists() else Path("/")
    du = shutil.disk_usage(data)
    respaldos = list((data / "backups").glob("*")) if (data / "backups").exists() else []
    cpu = _cpu_pct()
    nucleos = os.cpu_count() or 1
    carga = os.getloadavg() if hasattr(os, "getloadavg") else (0, 0, 0)
    lat = sorted(LATENCIAS)
    mediana = lat[len(lat) // 2] if lat else None
    e = {
        "ram": {"total_gb": _gb(total), "usada_gb": _gb(total - libre), "pct": round(100 * (total - libre) / total, 1) if total else None,
                "swap_gb": _gb(swap_usada)},
        "cpu": {"pct": cpu, "nucleos": nucleos, "carga_1m": round(carga[0], 2), "carga_15m": round(carga[2], 2)},
        "disco": {"total_gb": _gb(du.total), "usado_gb": _gb(du.used), "pct": round(100 * du.used / du.total, 1),
                  "respaldos": len(respaldos), "respaldos_gb": _gb(sum(p.stat().st_size for p in respaldos if p.is_file()))},
        "modelo": _ollama(),
        "respuesta": {"mediana_s": mediana, "muestras": len(lat), "max_s": lat[-1] if lat else None},
        "encendido_h": round((_uptime() or 0) / 3600, 1),
    }
    e["recomendaciones"] = recomendar(e)
    e["salud"] = "mal" if any(r["nivel"] == "alto" for r in e["recomendaciones"]) else \
        "atencion" if any(r["nivel"] == "medio" for r in e["recomendaciones"]) else "bien"
    return e


def recomendar(e: dict) -> list[dict]:
    r: list[dict] = []
    ram, cpu, disco, mod, resp = e["ram"], e["cpu"], e["disco"], e["modelo"], e["respuesta"]
    def add(nivel, titulo, detalle):
        r.append({"nivel": nivel, "titulo": titulo, "detalle": detalle})
    if ram["pct"] is not None and (ram["pct"] >= 90 or ram["swap_gb"] >= 0.5):
        add("alto", "Falta memoria", f"La VM usa {ram['usada_gb']} de {ram['total_gb']} GB"
            f"{' y está usando swap' if ram['swap_gb'] >= 0.5 else ''}. Sube la VM a 8 GB en Proxmox o cambia a "
            "qwen3.5:2b (LLM_MODEL en el .env).")
    elif ram["pct"] is not None and ram["pct"] >= 80:
        add("medio", "Memoria justa", f"{ram['pct']} % de RAM en uso. Si notas lentitud, sube la VM a 8 GB.")
    if cpu["carga_15m"] >= cpu["nucleos"] * 0.9:
        add("alto", "CPU saturada", f"Carga media de {cpu['carga_15m']} con {cpu['nucleos']} núcleos. Asigna más vCPU "
            "a la VM o usa un modelo más chico.")
    if disco["pct"] >= 90:
        add("alto", "Disco casi lleno", f"{disco['pct']} % usado. Borra respaldos antiguos ({disco['respaldos']} archivos, "
            f"{disco['respaldos_gb']} GB) y ejecuta «docker image prune -f».")
    elif disco["pct"] >= 80:
        add("medio", "Disco al 80 %", f"Quedan {round(disco['total_gb'] - disco['usado_gb'], 1)} GB. Considera ampliar "
            "el disco de la VM o limpiar respaldos.")
    med = resp["mediana_s"]
    if med is not None and resp["muestras"] >= 5:
        if med >= 30:
            add("alto", "Respuestas lentas", f"El modelo tarda {med} s en responder (mediana). Prueba qwen3.5:2b o baja "
                "OLLAMA_CONTEXT_LENGTH a 2048; con GPU o más núcleos mejora mucho.")
        elif med >= 15:
            add("medio", "Respuestas algo lentas", f"Mediana de {med} s. Bajar el contexto a 3072 o dar 2 vCPU más ayuda.")
        elif med <= 6 and ram["total_gb"] - ram["usada_gb"] >= 3:
            add("info", "Hay holgura", f"Responde en {med} s y sobran {round(ram['total_gb'] - ram['usada_gb'], 1)} GB: "
                "podrías subir el contexto a 8192 para conversaciones más largas.")
    if mod.get("error"):
        add("alto", "El modelo no responde", "Ollama no contestó. Revisa: docker compose logs --tail 50 ollama")
    elif not mod.get("cargado"):
        add("medio", "Modelo sin cargar", f"{mod['modelo']} no está en memoria; la próxima respuesta tardará más.")
    if not r:
        add("info", "Todo en orden", "La máquina tiene recursos suficientes para IVO.")
    return r
