"""Secure configuration, locked model settings, and secret loading for VeriClaim Stage 4."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Tuple

from dotenv import load_dotenv
from openai import OpenAI

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
STATIC_DIR = BASE_DIR / "static"
GEMINI_KEY_FILE = BASE_DIR / "gemini_key.txt"

GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

# Stage 4 locked model & deterministic decoding parameters
LOCKED_MODEL_ID = "gemini-3.5-flash-lite"
LLM_TEMPERATURE = 0.0

DEFAULT_GEMINI_MODEL = LOCKED_MODEL_ID
DEFAULT_GEMINI_FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
]
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"

# When True, fallback chain is strictly disabled to guarantee fair 3-way ablation
BENCHMARK_MODE = os.getenv("VERICLAIM_BENCHMARK_MODE", "0").strip() in ("1", "true", "True")

# Load .env if present (never overrides already-set environment variables)
load_dotenv(BASE_DIR / ".env", override=False)


def _read_key_from_file(path: Path) -> str | None:
    """Read an API key from a local file supporting both KEY=VALUE and raw key formats."""
    if not path.is_file():
        return None
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            _, value = line.split("=", 1)
            value = value.strip().strip('"').strip("'")
            if value:
                return value
        else:
            return line.strip('"').strip("'")
    return None


def get_gemini_api_key() -> str | None:
    """Resolve Gemini API key from environment or local gemini_key.txt without logging it."""
    env_key = os.getenv("GEMINI_API_KEY", "").strip()
    if env_key:
        return env_key
    return _read_key_from_file(GEMINI_KEY_FILE)


def get_llm_client(model_override: str | None = None) -> Tuple[OpenAI, str]:
    """Return an OpenAI-compatible client and model name (Gemini preferred, OpenAI fallback)."""
    timeout_sec = float(os.getenv("LLM_TIMEOUT_SEC", "35.0"))
    gemini_key = get_gemini_api_key()
    if gemini_key:
        client = OpenAI(
            api_key=gemini_key,
            base_url=os.getenv("GEMINI_BASE_URL", GEMINI_OPENAI_BASE_URL),
            timeout=timeout_sec,
            max_retries=0,
        )
        model = model_override or os.getenv("LLM_MODEL", DEFAULT_GEMINI_MODEL)
        return client, model

    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if openai_key:
        client = OpenAI(api_key=openai_key, timeout=timeout_sec, max_retries=0)
        model = model_override or os.getenv("LLM_MODEL", DEFAULT_OPENAI_MODEL)
        return client, model

    raise RuntimeError(
        "No LLM API key configured. Provide GEMINI_API_KEY (env or gemini_key.txt) or OPENAI_API_KEY."
    )


def get_candidate_models(primary_model: str, benchmark_mode: bool | None = None) -> list[str]:
    """Return ordered list of models to try. In benchmark mode, strictly returns ONLY primary_model."""
    is_bench = BENCHMARK_MODE if benchmark_mode is None else benchmark_mode
    if is_bench:
        return [primary_model]

    env_fallbacks = os.getenv("LLM_FALLBACK_MODELS", "").strip()
    if env_fallbacks:
        extras = [m.strip() for m in env_fallbacks.split(",") if m.strip()]
    elif primary_model.startswith("gemini"):
        extras = list(DEFAULT_GEMINI_FALLBACK_MODELS)
    else:
        extras = []

    ordered = [primary_model]
    for m in extras:
        if m not in ordered:
            ordered.append(m)
    return ordered
