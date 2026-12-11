from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _list(name: str) -> list[str]:
    return [x.strip().lower() for x in os.getenv(name, "").split(",") if x.strip()]


@dataclass(frozen=True)
class Settings:
    data_dir: Path = Path(os.getenv("JARVIS_DATA_DIR", "./data"))
    db_path: Path = Path(os.getenv("JARVIS_DB", "./data/jarvis.db"))
    # Claves por usuario: "diego:KEY1,jean:KEY2" (se guardan solo como SHA-256 en memoria)
    api_keys_raw: str = os.getenv("JARVIS_API_KEYS", "")
    approvers: list[str] = field(default_factory=lambda: _list("JARVIS_APPROVERS"))  # usuarios o UPN
    ollama_url: str = os.getenv("OLLAMA_URL", "http://ollama:11434")
    llm_model: str = os.getenv("LLM_MODEL", "qwen3.5:9b")
    vlm_model: str = os.getenv("VLM_MODEL", "")          # vacío = sin fallback VLM
    vlm_always: bool = os.getenv("VLM_ALWAYS", "0") == "1"
    min_auto_confidence: float = float(os.getenv("MIN_AUTO_CONFIDENCE", "0.90"))
    nomenclature_csv: Path = Path(os.getenv("NOMENCLATURE_CSV", "./data/Reglas_Nomenclatura_AIEP.csv"))
    tickets_outbox: Path = Path(os.getenv("TICKETS_OUTBOX", "./data/outbox/tickets.jsonl"))
    excel_queue: Path = Path(os.getenv("EXCEL_QUEUE", "./data/outbox/excel_ops.jsonl"))
    # Clasificador de correos: reglas siempre; LLM local solo si las reglas no deciden
    classifier_llm: bool = os.getenv("CLASSIFIER_LLM", "1") == "1"
    # Web Push (móvil). Los avisos pasan por el servicio push de Apple/Google cifrados de extremo a
    # extremo; por defecto el aviso NO lleva asunto ni nombres, solo el tipo de caso.
    vapid_public: str = os.getenv("VAPID_PUBLIC_KEY", "")
    vapid_private: str = os.getenv("VAPID_PRIVATE_KEY", "")
    vapid_sub: str = os.getenv("VAPID_SUB", "mailto:SoporteNC@aiep.cl")
    push_detalle: bool = os.getenv("PUSH_DETALLE", "0") == "1"
    # Teams vía Graph (polling saliente, sin endpoint público)
    teams_chat_ids: list[str] = field(default_factory=lambda: [x for x in os.getenv("TEAMS_CHAT_IDS", "").split(",") if x])
    teams_poll_seconds: int = int(os.getenv("TEAMS_POLL_SECONDS", "15"))
    graph_token_cache: Path = Path(os.getenv("GRAPH_TOKEN_CACHE", "./data/secrets/msal_cache.bin"))
    graph_client_id: str = os.getenv("GRAPH_CLIENT_ID", "")
    graph_tenant_id: str = os.getenv("GRAPH_TENANT_ID", "")


settings = Settings()
