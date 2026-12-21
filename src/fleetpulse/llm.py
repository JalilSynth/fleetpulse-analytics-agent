"""Minimal OpenAI-compatible client (llama.cpp, Ollama, vLLM, Groq...) with a record/replay log."""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

import httpx


class ReplayMiss(KeyError):
    pass


class LLM:
    """mode='live' calls the server and appends to the log; mode='replay' only reads the log (free, used in CI)."""

    def __init__(self, log: Path | None = None, mode: str = "live", model: str | None = None, base_url: str | None = None):
        self.base_url = (base_url or os.getenv("FLEETPULSE_LLM_URL", "http://localhost:8080/v1")).rstrip("/")
        self.model = model or os.getenv("FLEETPULSE_LLM_MODEL", "qwen3-4b-instruct-2507")
        self.key = os.getenv("FLEETPULSE_LLM_KEY", "none")
        self.log, self.mode = log, mode
        self.cache: dict[str, dict] = {}
        if log and log.exists():
            for line in log.read_text().splitlines():
                rec = json.loads(line)
                self.cache[rec["key"]] = rec

    def _key(self, messages: list[dict], schema: dict) -> str:
        blob = json.dumps([self.model, messages, schema], sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode()).hexdigest()[:24]

    def json(self, messages: list[dict], schema: dict) -> tuple[dict | None, dict]:
        """Returns (parsed JSON or None, call stats). Output is constrained to the schema by the server."""
        key = self._key(messages, schema)
        rec = self.cache.get(key)
        if rec is None:
            if self.mode == "replay":
                raise ReplayMiss(key)
            t0 = time.time()
            r = httpx.post(f"{self.base_url}/chat/completions", timeout=600,
                           headers={"Authorization": f"Bearer {self.key}"},
                           json={"model": self.model, "messages": messages, "temperature": 0, "seed": 7,
                                 "max_tokens": 700, "chat_template_kwargs": {"enable_thinking": False},
                                 "response_format": {"type": "json_schema",
                                                     "json_schema": {"name": "action", "schema": schema}}})
            r.raise_for_status()
            body = r.json()
            u = body.get("usage", {})
            rec = {"key": key, "model": self.model, "text": body["choices"][0]["message"]["content"],
                   "seconds": round(time.time() - t0, 2), "prompt_tokens": u.get("prompt_tokens"),
                   "completion_tokens": u.get("completion_tokens")}
            self.cache[key] = rec
            if self.log:
                self.log.parent.mkdir(parents=True, exist_ok=True)
                with open(self.log, "a") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        try:
            parsed = json.loads(rec["text"])
        except json.JSONDecodeError:
            parsed = None
        return parsed, {k: rec[k] for k in ("seconds", "prompt_tokens", "completion_tokens")}
