"""Centralized LLM client supporting Groq (OpenAI-compatible) and Gemini (google-genai).

Features:
  - Automatic provider selection (Groq or Gemini)
  - JSON-structured output enforcement
  - Exponential backoff retry on rate-limit (429) / transient errors
  - Persistent caching in app.llm_cache to preserve free-tier quota
  - Token & latency tracking
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import LLMCache

logger = logging.getLogger(__name__)

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"


@dataclass
class LLMResponse:
    data: dict[str, Any]
    tokens_used: int
    latency_ms: int
    cached: bool
    model: str


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
        return {"result": parsed}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


class LLMClient:
    def __init__(self, db: Session | None = None) -> None:
        self.settings = get_settings()
        self.db = db
        self._genai_client = None

    @property
    def _has_groq(self) -> bool:
        key = self.settings.groq_api_key
        return bool(key and key != "your-groq-api-key")

    @property
    def _has_gemini(self) -> bool:
        key = self.settings.gemini_api_key
        return bool(key and key != "your-gemini-api-key")

    @property
    def active_provider(self) -> str | None:
        pref = self.settings.llm_provider.lower().strip()
        if pref == "groq" and self._has_groq:
            return "groq"
        if pref == "gemini" and self._has_gemini:
            return "gemini"
        if self._has_groq:
            return "groq"
        if self._has_gemini:
            return "gemini"
        return None

    @property
    def is_configured(self) -> bool:
        return self.active_provider is not None

    def _get_genai_client(self):
        if self._genai_client is None:
            from google import genai

            self._genai_client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._genai_client

    def _cache_key(self, model: str, system_prompt: str, user_prompt: str) -> str:
        raw = f"{model}\n---\n{system_prompt}\n---\n{user_prompt}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _call_groq(self, *, model: str, system_prompt: str, user_prompt: str) -> tuple[str, int]:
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
        with httpx.Client(timeout=45.0) as client:
            resp = client.post(GROQ_CHAT_URL, json=payload, headers=headers)
            if resp.status_code >= 400:
                raise RuntimeError(f"Groq HTTP {resp.status_code}: {resp.text[:300]}")
            body = resp.json()
            text = body["choices"][0]["message"]["content"]
            tokens = int(body.get("usage", {}).get("total_tokens", 0) or 0)
            return text, tokens

    def _call_gemini(self, *, model: str, system_prompt: str, user_prompt: str) -> tuple[str, int]:
        from google.genai import types

        client = self._get_genai_client()
        response = client.models.generate_content(
            model=model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        raw_text = response.text or "{}"
        usage = getattr(response, "usage_metadata", None)
        tokens_used = int(getattr(usage, "total_token_count", 0) or 0)
        return raw_text, tokens_used

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        use_lite: bool = False,
        use_cache: bool = True,
        max_retries: int = 3,
    ) -> LLMResponse:
        provider = self.active_provider
        if provider is None:
            raise RuntimeError(
                "No LLM API key configured. Set GROQ_API_KEY or GEMINI_API_KEY in .env."
            )

        if provider == "groq":
            model = self.settings.groq_lite_model if use_lite else self.settings.groq_model
        else:
            model = self.settings.gemini_lite_model if use_lite else self.settings.gemini_model

        cache_key = self._cache_key(model, system_prompt, user_prompt)

        # 1. Check cache first (saves free-tier quota)
        if use_cache and self.db is not None:
            cached_row = self.db.get(LLMCache, cache_key)
            if cached_row is not None:
                return LLMResponse(
                    data=cached_row.response_json,
                    tokens_used=0,
                    latency_ms=0,
                    cached=True,
                    model=cached_row.model,
                )

        start = time.perf_counter()
        last_exc: Exception | None = None

        for attempt in range(max_retries):
            try:
                if provider == "groq":
                    raw_text, tokens_used = self._call_groq(
                        model=model, system_prompt=system_prompt, user_prompt=user_prompt
                    )
                else:
                    raw_text, tokens_used = self._call_gemini(
                        model=model, system_prompt=system_prompt, user_prompt=user_prompt
                    )

                latency_ms = int((time.perf_counter() - start) * 1000)
                parsed = _extract_json_object(raw_text)

                if use_cache and self.db is not None:
                    try:
                        self.db.merge(
                            LLMCache(
                                cache_key=cache_key,
                                model=model,
                                response_json=parsed,
                                tokens_used=tokens_used,
                            )
                        )
                        self.db.commit()
                    except Exception:
                        self.db.rollback()

                return LLMResponse(
                    data=parsed,
                    tokens_used=tokens_used,
                    latency_ms=latency_ms,
                    cached=False,
                    model=model,
                )
            except Exception as exc:
                last_exc = exc
                err_str = str(exc).lower()
                is_retryable = any(k in err_str for k in ("429", "quota", "rate", "timeout", "503", "500"))
                if not is_retryable or attempt == max_retries - 1:
                    break
                sleep_sec = (2**attempt) * 1.0
                logger.warning(
                    "%s call failed (attempt %d/%d): %s; retrying in %.1fs",
                    provider,
                    attempt + 1,
                    max_retries,
                    exc,
                    sleep_sec,
                )
                time.sleep(sleep_sec)

        raise RuntimeError(f"{provider.upper()} API call failed: {last_exc}") from last_exc
