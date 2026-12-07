"""Instant deterministic summary & schema metadata query handler (0 LLM tokens)."""

from __future__ import annotations

import re
from typing import Any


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

    q_lower = user_query.lower()
    matched = [
        u
        for u in units
        if u["filename"].lower() in q_lower
        or u["filename"].lower().rsplit(".", 1)[0] in q_lower
        or u["table_name"].lower() in q_lower
        or (u.get("sheet_name") and u["sheet_name"].lower() in q_lower)
    ]
    targets = matched or units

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
            "answer": f"Column schema for {names} ({len(rows)} columns across {len(targets)} table(s)).",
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
