"""Template-to-content Mapper Agent (LLM step C + deterministic fallback)."""

from __future__ import annotations

import json
from typing import Any

from app.services.llm_client import LLMClient

MAPPER_SYSTEM_PROMPT = """You are InsightForge Report Mapper Agent.
Map the verified query findings into the template's text placeholders.
STRICT RULES:
1. Return JSON ONLY: {"mappings": {"<placeholder_name>": "<value>", ...}}.
2. Respect the max_chars limit for each placeholder strictly.
3. ONLY use numbers that appear verbatim in the provided findings/lineage. NEVER fabricate or estimate numbers.
4. For chart or table placeholders, map them to the finding index string like "finding_0"."""


def map_content_to_template(
    llm: LLMClient,
    *,
    request_text: str,
    template_analysis: dict[str, Any],
    findings: list[dict[str, Any]],
) -> tuple[dict[str, str], int]:
    placeholders = template_analysis.get("placeholders", [])
    text_slots = [p for p in placeholders if p.get("kind") == "text"]
    chart_slots = [p for p in placeholders if p.get("kind") == "chart"]
    table_slots = [p for p in placeholders if p.get("kind") == "table"]

    mappings: dict[str, str] = {}
    tokens_used = 0

    if llm.is_configured and text_slots:
        compact_findings = [
            {
                "id": f"finding_{idx}",
                "question": f["question"],
                "answer": f["answer"],
                "columns": f.get("columns", []),
                "sample_rows": f.get("rows", [])[:10],
            }
            for idx, f in enumerate(findings)
        ]
        user_prompt = (
            f"User Report Request: {request_text}\n\n"
            f"Text Placeholders (with max_chars): {json.dumps(text_slots)}\n\n"
            f"Verified Findings: {json.dumps(compact_findings, default=str)}"
        )
        try:
            resp = llm.generate_json(
                system_prompt=MAPPER_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                use_lite=False,
            )
            tokens_used = resp.tokens_used
            raw_map = resp.data.get("mappings", {}) or {}
            for slot in text_slots:
                name = slot["name"]
                if name in raw_map and raw_map[name]:
                    limit = int(slot.get("max_chars") or 400)
                    mappings[name] = str(raw_map[name]).strip()[:limit]
        except Exception:
            pass

    # Deterministic fill for any unmapped text slots so no placeholder is left empty
    primary_answer = findings[0]["answer"] if findings else "No data findings were generated."
    all_answers = "\n".join(f"• {f['answer']}" for f in findings) if findings else primary_answer

    for slot in text_slots:
        name = slot["name"]
        if name in mappings and mappings[name]:
            continue
        limit = int(slot.get("max_chars") or 400)
        lower = name.lower()
        if "subtitle" in lower:
            val = f"Governed InsightForge Report — {request_text[:90]}"
        elif "title" in lower:
            val = request_text[:65].strip().rstrip(".")
        elif "takeaway" in lower or "chart" in lower:
            val = primary_answer[:limit]
        else:
            val = all_answers[:limit]
        mappings[name] = val

    for idx, slot in enumerate(chart_slots):
        f_idx = min(idx, max(0, len(findings) - 1))
        mappings[slot["name"]] = f"finding_{f_idx}"

    for idx, slot in enumerate(table_slots):
        f_idx = min(idx, max(0, len(findings) - 1))
        mappings[slot["name"]] = f"finding_{f_idx}"

    return mappings, tokens_used
