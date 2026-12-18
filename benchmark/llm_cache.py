"""Disk-backed JSONL LLM response cache and token-bucket rate limiter for Stage 4 benchmarks."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional


def make_cache_key(config_name: str, model_id: str, system_prompt: str, user_prompt: str) -> str:
    h = hashlib.sha256()
    for part in (config_name, model_id, system_prompt, user_prompt):
        h.update(part.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


class DiskLLMCache:
    """Append-only JSONL cache for deterministic, resumable benchmark runs."""

    def __init__(self, cache_path: Path) -> None:
        self.cache_path = cache_path
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._store: Dict[str, Dict[str, Any]] = {}
        if self.cache_path.is_file():
            for line in self.cache_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    k = obj.get("key")
                    if k:
                        self._store[k] = obj["value"]
                except json.JSONDecodeError:
                    continue

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._store.get(key)

    def put(self, key: str, value: Dict[str, Any]) -> None:
        with self._lock:
            self._store[key] = value
            with self.cache_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"key": key, "value": value}, ensure_ascii=False) + "\n")


class RateLimiter:
    """Simple client-side RPM rate limiter for Gemini Free Tier safety."""

    def __init__(self, requests_per_minute: float = 4.0) -> None:
        self.min_interval = 60.0 / max(0.5, requests_per_minute)
        self._lock = threading.Lock()
        self._last_ts = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_ts
            if self._last_ts > 0 and elapsed < self.min_interval:
                time.sleep(self.min_interval - elapsed)
            self._last_ts = time.monotonic()
