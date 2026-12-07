"""Instant deterministic summary & schema metadata query handler (0 LLM tokens).

Includes normalized + fuzzy token filename matching so typos, spaces vs underscores,
and missing spaces around '(1)' still resolve accurately to the requested file.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

GENERIC_FILENAME_TOKENS = {
    "file", "files", "dataset", "datasets", "table", "tables", "sheet", "sheets",
    "xlsx", "xls", "csv", "the", "of", "for", "in", "from", "to", "my", "all",
    "column", "columns", "name", "names", "tell", "me", "show", "give", "get",
    "list", "summary", "summarize", "summarise", "describe", "overview", "schema",
    "what", "are", "is", "data", "company", "joinable",
}


def _norm_text(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _tokens(s: str) -> list[str]:
    return [t for t in _norm_text(s).split() if t]


def _match_target_units(user_query: str, units: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Match a specific file (or sheet) mentioned in the query using normalized + fuzzy matching."""
    q_norm = _norm_text(user_query)
    q_tokens = [t for t in _tokens(user_query) if t not in GENERIC_FILENAME_TOKENS]

    # Group units by filename so we score each file cleanly
    by_file: dict[str, list[dict[str, Any]]] = {}
    for u in units:
        by_file.setdefault(u["filename"], []).append(u)

    if len(by_file) <= 1:
        return units

    file_scores: list[tuple[float, str]] = []
    for fname in by_file:
        stem = re.sub(r"\.(xlsx|xls|csv)$", "", fname, flags=re.IGNORECASE)
        stem_norm = _norm_text(stem)

        # 1. Exact normalized stem substring match -> immediate strong match
        if stem_norm and stem_norm in q_norm:
            file_scores.append((100.0, fname))
            continue

        # 2. Fuzzy token overlap (handles underscores/spaces and typos like "supplemntary")
        f_tokens_all = _tokens(stem)
        f_distinctive = [t for t in f_tokens_all if t not in GENERIC_FILENAME_TOKENS] or f_tokens_all
        score = 0.0
        matched_distinctive = 0

        for ft in f_distinctive:
            best_tok = 0.0
            for qt in q_tokens:
                if qt == ft:
                    best_tok = 1.0
                    break
                if len(ft) >= 4 and len(qt) >= 4:
                    ratio = SequenceMatcher(None, qt, ft).ratio()
                    if ratio >= 0.78:
                        best_tok = max(best_tok, ratio)
            if best_tok > 0:
                # Longer distinctive words (e.g. "supplementary", "benefits") weigh more than "hr" or "1"
                weight = 2.0 if len(ft) >= 5 else 1.0
                score += best_tok * weight
                matched_distinctive += 1

        # Small bonus if full stem similarity with query tail is high
        if matched_distinctive > 0:
            score += matched_distinctive / max(1, len(f_distinctive))

        file_scores.append((score, fname))

    file_scores.sort(key=lambda x: x[0], reverse=True)
    top_score, top_file = file_scores[0]
    second_score = file_scores[1][0] if len(file_scores) > 1 else 0.0

    # If a specific file clearly won, scope strictly to that file's units
    if top_score >= 1.5 and top_score > second_score * 1.15:
        selected_units = by_file[top_file]
        # Also check if user named a specific sheet inside that file
        sheet_hits = [
            u for u in selected_units
            if u.get("sheet_name") and _norm_text(u["sheet_name"]) in q_norm
        ]
        return sheet_hits or selected_units

    return units


def classify_metadata_intent(user_query: str) -> str:
    q = user_query.lower().strip()

    transform_phrases = [
        "add a column", "add column", "create a column", "create column",
        "new column", "derived column", "calculated column", "add a field", "add field",
    ]
    if any(p in q for p in transform_phrases):
        return "NONE"

    col_phrases = [
        "column name", "column names", "list of columns", "list columns",
        "show columns", "show the columns", "get columns", "what are the columns",
        "display columns", "schema of", "dataset schema", "table schema",
        "file schema", "all columns", "columns of", "column info",
    ]
    sum_kws = ["summary", "summarize", "summarise", "metadata", "describe", "overview"]
    analytical_kws = [
        "average", "avg", "min", "max", "sum of", "highest", "lowest", "group by",
        "filter", "percent", "greater than", "less than", "top ", "bottom ", "trend",
        "compare", "by department", "by region",
    ]

    has_col = any(p in q for p in col_phrases)
    has_sum = any(re.search(r"\b" + re.escape(k) + r"\b", q) for k in sum_kws)
    has_analytical = any(ak in q for ak in analytical_kws)

    if has_analytical and not has_col:
        return "NONE"
    if has_col:
        return "INTENT_COLUMNS"
    if has_sum:
        return "INTENT_SUMMARY"
    return "NONE"


def handle_metadata_query(user_query: str, units: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not units:
        return None
    intent = classify_metadata_intent(user_query)
    if intent == "NONE":
        return None

    targets = _match_target_units(user_query, units)

    if intent == "INTENT_COLUMNS":
        columns = ["file", "sheet", "table_name", "column_name", "dtype", "nulls", "distinct"]
        rows = []
        for u in targets:
            for c in u["profile"]["columns"]:
                rows.append(
                    {
                        "file": u["filename"],
                        "sheet": u.get("sheet_name") or "Sheet1",
                        "table_name": u["table_name"],
                        "column_name": c["name"],
                        "dtype": c["dtype"],
                        "nulls": c["null_count"],
                        "distinct": c["distinct_count"],
                    }
                )
        names = ", ".join(sorted({u["filename"] for u in targets}))
        return {
            "answer": f"Column schema for {names} ({len(rows)} columns across {len(targets)} sheet(s)).",
            "columns": columns,
            "rows": rows,
        }

    # INTENT_SUMMARY
    columns = ["file", "sheet", "column", "dtype", "distinct", "nulls", "min", "max", "samples"]
    rows = []
    for u in targets:
        for c in u["profile"]["columns"]:
            samples = ", ".join(str(v) for v in (c.get("sample_values") or [])[:3])
            rows.append(
                {
                    "file": u["filename"],
                    "sheet": u.get("sheet_name") or "Sheet1",
                    "column": c["name"],
                    "dtype": c["dtype"],
                    "distinct": c["distinct_count"],
                    "nulls": c["null_count"],
                    "min": c.get("min", "—"),
                    "max": c.get("max", "—"),
                    "samples": samples or "—",
                }
            )
    summary_parts = [
        f"{u['filename']}" + (f" [{u['sheet_name']}]" if u.get("sheet_name") else "")
        + f" ({u['profile']['row_count']} rows, {u['profile']['column_count']} cols)"
        for u in targets
    ]
    return {
        "answer": f"Dataset summary: {'; '.join(summary_parts)}.",
        "columns": columns,
        "rows": rows,
    }
