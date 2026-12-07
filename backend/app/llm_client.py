"""Fast Groq OpenAI-compatible JSON LLM client with in-memory caching & backoff."""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import get_settings

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


@dataclass
class LLMResult:
    data: dict[str, Any]
    model: str
    tokens_used: int
    latency_ms: int
    cached: bool


_CACHE: dict[str, tuple[dict[str, Any], str]] = {}


def _parse_json_response(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else {"result": parsed}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


class GroqClient:
    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def is_configured(self) -> bool:
        key = self.settings.groq_api_key
        return bool(key and key != "your-groq-api-key")

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        use_lite: bool = False,
        use_cache: bool = True,
        max_retries: int = 3,
    ) -> LLMResult:
        if not self.is_configured:
            raise RuntimeError("GROQ_API_KEY is not configured in backend/.env.")

        model = self.settings.groq_lite_model if use_lite else self.settings.groq_model
        key = hashlib.sha256(f"{model}\n{system_prompt}\n{user_prompt}".encode("utf-8")).hexdigest()

        if use_cache and key in _CACHE:
            data, cached_model = _CACHE[key]
            return LLMResult(data=data, model=cached_model, tokens_used=0, latency_ms=0, cached=True)

        payload: dict[str, Any] = {
            "model": model,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if "gpt-oss" in model:
            payload["reasoning_effort"] = "low"

        headers = {
            "Authorization": f"Bearer {self.settings.groq_api_key}",
            "Content-Type": "application/json",
        }

        start = time.perf_counter()
        last_err: Exception | None = None
        for attempt in range(max_retries):
            try:
                with httpx.Client(timeout=45.0) as client:
                    resp = client.post(GROQ_URL, json=payload, headers=headers)
                    if resp.status_code >= 400:
                        raise RuntimeError(f"Groq HTTP {resp.status_code}: {resp.text[:300]}")
                    body = resp.json()
                    content = body["choices"][0]["message"]["content"]
                    tokens = int(body.get("usage", {}).get("total_tokens", 0) or 0)
                    parsed = _parse_json_response(content)
                    latency_ms = int((time.perf_counter() - start) * 1000)
                    if use_cache:
                        _CACHE[key] = (parsed, model)
                    return LLMResult(
                        data=parsed,
                        model=model,
                        tokens_used=tokens,
                        latency_ms=latency_ms,
                        cached=False,
                    )
            except Exception as exc:
                last_err = exc
                if attempt < max_retries - 1 and any(k in str(exc).lower() for k in ("429", "rate", "timeout", "503")):
                    time.sleep(1.0 * (2**attempt))
                    continue
                break

        raise RuntimeError(f"Groq request failed: {last_err}") from last_err
