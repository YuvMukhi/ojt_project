"""Centralized Gemini API client (google-genai SDK).

Features:
  - JSON-structured output enforcement
  - Exponential backoff retry on rate-limit (429) / transient errors
  - Persistent caching in app.llm_cache to preserve Gemini free-tier quota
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

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import LLMCache

logger = logging.getLogger(__name__)


@dataclass
class LLMResponse:
    data: dict[str, Any]
    tokens_used: int
    latency_ms: int
    cached: bool
    model: str


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    # Strip markdown fences if model wrapped JSON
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
        self._client = None

    @property
    def is_configured(self) -> bool:
        return bool(self.settings.gemini_api_key and self.settings.gemini_api_key != "your-gemini-api-key")

    def _get_genai_client(self):
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    def _cache_key(self, model: str, system_prompt: str, user_prompt: str) -> str:
        raw = f"{model}\n---\n{system_prompt}\n---\n{user_prompt}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        use_lite: bool = False,
        use_cache: bool = True,
        max_retries: int = 3,
    ) -> LLMResponse:
        model = self.settings.gemini_lite_model if use_lite else self.settings.gemini_model
        cache_key = self._cache_key(model, system_prompt, user_prompt)

        # 1. Check cache first (saves free-tier Gemini quota)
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

        if not self.is_configured:
            raise RuntimeError(
                "GEMINI_API_KEY is not configured. Set GEMINI_API_KEY in .env to enable Gemini calls."
            )

        from google.genai import types

        client = self._get_genai_client()
        start = time.perf_counter()
        last_exc: Exception | None = None

        for attempt in range(max_retries):
            try:
                response = client.models.generate_content(
                    model=model,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        response_mime_type="application/json",
                        temperature=0.1,
                    ),
                )
                latency_ms = int((time.perf_counter() - start) * 1000)
                raw_text = response.text or "{}"
                parsed = _extract_json_object(raw_text)

                usage = getattr(response, "usage_metadata", None)
                tokens_used = int(getattr(usage, "total_token_count", 0) or 0)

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
                logger.warning("Gemini call failed (attempt %d/%d): %s; retrying in %.1fs", attempt + 1, max_retries, exc, sleep_sec)
                time.sleep(sleep_sec)

        raise RuntimeError(f"Gemini API call failed: {last_exc}") from last_exc
