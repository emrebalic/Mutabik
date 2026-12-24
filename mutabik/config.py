"""Ortam ayarları. Bugünün tarihi her zaman buradan (DEMO_TODAY) alınır."""

from __future__ import annotations

import os
import warnings
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"

load_dotenv(ROOT / ".env")

# Demo durumu. Denemelerde gerçek demo durumuna dokunmamak için başka bir klasör verilebilir.
STATE_DIR = Path(os.getenv("MUTABIK_DURUM_KLASORU") or DATA_DIR / "state")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


VARSAYILAN_DEMO_TARIHI = date(2026, 11, 28)  # SPEC §6 demo tarihi


def demo_today() -> date:
    """Demo tarihi. DEMO_TODAY yoksa (ör. bulut deploy) şartnamedeki demo tarihi kullanılır."""
    raw = _env("DEMO_TODAY")
    if raw:
        return date.fromisoformat(raw)
    global _uyarildi
    if not _uyarildi:
        warnings.warn("DEMO_TODAY tanımlı değil; demo tarihi 2026-11-28 kullanılıyor.", stacklevel=2)
        _uyarildi = True
    return VARSAYILAN_DEMO_TARIHI


_uyarildi = False


def use_cache() -> bool:
    return _env("USE_CACHE", "0").lower() in {"1", "true", "evet", "yes"}


def llm_provider() -> str:
    return _env("LLM_PROVIDER", "eachlabs").lower()


def eachlabs_api_key() -> str:
    return _env("EACHLABS_API_KEY")


def eachlabs_base_url() -> str:
    return _env("EACHLABS_BASE_URL", "https://api.eachlabs.ai/v1")


# Önbellek anahtarı model adını içerir; data/cache/ bu modellerle üretildi. Ortam değişkeni
# yoksa (ör. bulut deploy) aynı adlar kullanılır ki USE_CACHE=1 iken kayıtlı yanıtlar bulunsun.
VARSAYILAN_MODEL_EXTRACT = "anthropic/claude-sonnet-4.6"
VARSAYILAN_MODEL_TEXT = "anthropic/claude-haiku-4.5"


def model_extract() -> str:
    return _env("LLM_MODEL_EXTRACT") or VARSAYILAN_MODEL_EXTRACT


def model_text() -> str:
    return _env("LLM_MODEL_TEXT") or VARSAYILAN_MODEL_TEXT
