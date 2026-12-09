"""Groq-backed multi-agent runner for deckgen (compact JSON schema + TPM-safe pacing).

Every deckgen agent (Content Writer, Deck Planner, Slot Mapper, Template Analyst)
calls `agents.run(spec, prompt, images=..., label=...)` and receives a validated
Pydantic BaseModel matching `spec.output_model`.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from deckgen.config import settings
from deckgen.log import get_logger
from deckgen.schemas import strict_json_schema

log = get_logger(__name__)

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"


@dataclass(frozen=True)
class AgentSpec:
    key: str
    instructions: str
    output_model: type[BaseModel]


def _extract_json_str(text: str) -> str:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    if cleaned.startswith("{") and cleaned.endswith("}"):
        return cleaned
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    return match.group(0) if match else cleaned


def _compact_schema(obj: Any) -> Any:
    """Strip verbose JSON Schema metadata keys to stay well under Groq's 8K TPM limit."""
    if isinstance(obj, dict):
        return {
            k: _compact_schema(v)
            for k, v in obj.items()
            if k not in ("title", "description", "additionalProperties")
        }
    if isinstance(obj, list):
        return [_compact_schema(x) for x in obj]
    return obj


def _compact_prompt(text: str) -> str:
    """Collapse indentation in embedded JSON blocks inside agent prompts."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines)


class AzureAgents:
    """Runs every deckgen agent against Groq Chat Completions with strict Pydantic validation."""

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        self.api_key = api_key or os.environ.get("GROQ_API_KEY") or settings.groq_api_key
        self.model = model or os.environ.get("GROQ_DECK_MODEL") or settings.groq_model or "openai/gpt-oss-20b"
        self.client = httpx.Client(timeout=90.0)
        self._rate_lock = threading.Lock()
        log.info("Groq deckgen runner initialized: model=%s", self.model)

    def _call_groq(self, system_prompt: str, user_prompt: str) -> tuple[str, int]:
        if not self.api_key:
            raise RuntimeError("GROQ_API_KEY is not set.")

        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": 0.15,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if "gpt-oss" in self.model:
            payload["reasoning_effort"] = settings.reasoning_effort or "low"

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        last_err: Exception | None = None
        with self._rate_lock:
            for attempt in range(4):
                try:
                    resp = self.client.post(GROQ_CHAT_URL, json=payload, headers=headers)
                    if resp.status_code == 429 or resp.status_code >= 500:
                        last_err = RuntimeError(f"Groq HTTP {resp.status_code}: {resp.text[:250]}")
                        retry_after = float(resp.headers.get("retry-after", 3.0 * (attempt + 1)))
                        time.sleep(min(20.0, max(2.0, retry_after)))
                        continue
                    if resp.status_code >= 400:
                        raise RuntimeError(f"Groq HTTP {resp.status_code}: {resp.text[:350]}")
                    body = resp.json()
                    content = body["choices"][0]["message"]["content"]
                    tokens = int(body.get("usage", {}).get("total_tokens", 0) or 0)
                    time.sleep(0.4)
                    return content, tokens
                except Exception as exc:
                    last_err = exc
                    if attempt < 3 and any(k in str(exc).lower() for k in ("429", "rate", "timeout", "503", "500")):
                        time.sleep(2.5 * (attempt + 1))
                        continue
                    raise
        raise RuntimeError(f"Groq agent call failed: {last_err}")

    def run(
        self,
        spec: AgentSpec,
        prompt: str,
        images: list[Path] | None = None,
        label: str = "",
    ) -> BaseModel:
        compact_schema_str = json.dumps(
            _compact_schema(strict_json_schema(spec.output_model)),
            separators=(",", ":"),
        )
        system_prompt = (
            f"{spec.instructions}\n\n"
            f"Return ONE valid JSON object strictly matching this schema:\n{compact_schema_str}"
        )
        compact_user = _compact_prompt(prompt)

        started = time.perf_counter()
        raw_text, tokens = self._call_groq(system_prompt, compact_user)
        json_str = _extract_json_str(raw_text)

        try:
            result = spec.output_model.model_validate_json(json_str)
        except ValidationError as err:
            log.warning("Agent %s (%s) schema mismatch, attempting repair: %s", spec.key, label, str(err)[:220])
            repair_prompt = (
                f"Validation error:\n{str(err)[:1200]}\n\n"
                f"Fix this JSON to match the schema:\n{json_str[:4500]}"
            )
            raw_text2, tokens2 = self._call_groq(system_prompt, repair_prompt)
            tokens += tokens2
            result = spec.output_model.model_validate_json(_extract_json_str(raw_text2))

        elapsed = time.perf_counter() - started
        log.info("Agent %-17s %-22s %.1fs tokens=%s", spec.key, label, elapsed, tokens)
        return result

    def close(self) -> None:
        self.client.close()
