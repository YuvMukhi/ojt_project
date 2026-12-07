"""Deterministic chart-spec builder + LLM insight narration (LLM step B)."""

from __future__ import annotations

import json
from typing import Any

from app.schemas import ChartSpec
from app.services.llm_client import LLMClient

INSIGHT_SYSTEM_PROMPT = """You are InsightForge Insight Agent.
Given a user question and a preview of the ALREADY-MASKED query results, write a concise, executive-ready answer
in 2-4 sentences citing the exact numbers from the result.
NEVER invent numbers not present in the result. Return JSON ONLY: {"insight": "<text>"}."""


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def build_chart_spec(
    question: str,
    columns: list[str],
    rows: list[dict[str, Any]],
) -> ChartSpec | None:
    """Deterministically build a Recharts-compatible ChartSpec when results fit a visual."""
    if not rows or not columns:
        return None

    # Single-row single-numeric KPI
    if len(rows) == 1 and len(columns) <= 2:
        num_cols = [c for c in columns if _is_number(rows[0].get(c))]
        if num_cols:
            return ChartSpec(
                type="kpi",
                title=question[:80],
                x_key=columns[0] if len(columns) > 1 else None,
                y_keys=num_cols[:2],
                data=rows[:1],
            )
        return None

    if len(rows) < 2 or len(columns) < 2:
        return None

    sample = rows[0]
    numeric_cols = [c for c in columns if _is_number(sample.get(c))]
    non_numeric_cols = [c for c in columns if not _is_number(sample.get(c))]

    if not numeric_cols:
        return None

    x_key = non_numeric_cols[0] if non_numeric_cols else columns[0]
    y_keys = [c for c in numeric_cols if c != x_key][:3]
    if not y_keys:
        return None

    x_lower = x_key.lower()
    if any(k in x_lower for k in ("date", "month", "year", "quarter", "week", "time")):
        chart_type = "line"
    elif len(rows) <= 6 and len(y_keys) == 1 and any(k in question.lower() for k in ("share", "distribution", "breakdown", "split", "proportion")):
        chart_type = "pie"
    else:
        chart_type = "bar"

    return ChartSpec(
        type=chart_type,
        title=question[:80],
        x_key=x_key,
        y_keys=y_keys,
        data=rows[:30],
    )


def narrate_insight(
    llm: LLMClient,
    *,
    question: str,
    columns: list[str],
    rows: list[dict[str, Any]],
    fallback_explanation: str = "",
) -> tuple[str, int]:
    if not rows:
        return ("The query executed successfully but returned no matching rows.", 0)

    # Fast deterministic narration for single-row or concise results (saves a 2nd LLM roundtrip -> ~2x faster UI)
    if len(rows) == 1:
        summary_pairs = ", ".join(f"**{k}**: {v}" for k, v in rows[0].items())
        prefix = f"{fallback_explanation} " if fallback_explanation else ""
        return (f"{prefix}{summary_pairs}.".strip(), 0)

    if len(rows) <= 15 and fallback_explanation:
        top = ", ".join(f"{k}={v}" for k, v in list(rows[0].items())[:3])
        return (
            f"{fallback_explanation} Returned {len(rows)} rows (top entry: {top}).",
            0,
        )

    if not llm.is_configured:
        preview = ", ".join(f"{k}={v}" for k, v in list(rows[0].items())[:4])
        return (
            f"{fallback_explanation} Returned {len(rows)} row(s). Top record: {preview}.".strip(),
            0,
        )

    preview_rows = rows[:15]
    user_prompt = (
        f"Question: {question}\n"
        f"Columns: {columns}\n"
        f"Total rows returned: {len(rows)}\n"
        f"Preview rows (already masked): {json.dumps(preview_rows, default=str)}"
    )
    try:
        resp = llm.generate_json(
            system_prompt=INSIGHT_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            use_lite=True,
        )
        text = str(resp.data.get("insight", "")).strip()
        if text:
            return text, resp.tokens_used
    except Exception:
        pass

    preview = ", ".join(f"{k}={v}" for k, v in list(rows[0].items())[:4])
    return (f"{fallback_explanation} Returned {len(rows)} row(s). First row: {preview}.".strip(), 0)
