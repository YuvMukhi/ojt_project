"""Advanced Chat-with-Data Intelligence inspired by dsa-aiml-text-to-insight.

Provides:
  1. Dual-layer query context classifier (INDEPENDENT vs RELATED) to support
     multi-turn follow-ups while preventing context leakage.
  2. Structured entity & intent extractor (synonym resolution + conditions + output type).
  3. Instant deterministic summary & schema metadata query handler (0 LLM tokens).
  4. Relationship graph & pre-LLM join feasibility validator with normalized overlap checks.
  5. Safe duplicate-column sanitizer for tabular results.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import pandas as pd

from app.db.models import UploadedFile

# ==============================================================================
# 1. Dual-Layer Conversation Context Classifier (INDEPENDENT vs RELATED)
# ==============================================================================

CONTINUITY_LEAD_INS = [
    "and who",
    "or which",
    "what about",
    "how about",
    "which of them",
    "which of these",
    "which of those",
    "and which",
    "and whose",
    "among them",
    "among these",
    "from that result",
    "from those",
    "from these",
    "from that list",
    "same employees",
    "same dataset",
    "same people",
    "same records",
    "filtered result",
    "previous result",
    "above result",
    "above filter",
    "above query",
    "last result",
    "previous query",
    "prior result",
    "add a column",
    "add column",
    "add field",
    "add a field",
    "add filter",
    "add a filter",
    "also include",
    "also show",
    "also add",
    "also get",
    "also filter",
    "now add",
    "now filter",
    "now show",
    "now list",
    "and now",
    "and then",
    "along with",
    "include column",
    "include field",
    "with column",
    "plus column",
    "break it down",
    "break that down",
    "filter that",
    "sort that",
    "group that",
]

PRONOUN_TERMS = [
    "these",
    "those",
    "them",
    "their",
    "they",
    "above",
    "prior",
    "previous",
]


def classify_query_context(
    user_query: str,
    prior_turns: list[dict[str, str]] | None = None,
) -> tuple[bool, str]:
    """Return (is_standalone, reason).

    is_standalone == True  -> INDEPENDENT (reset active context chain)
    is_standalone == False -> RELATED (inherit active chain history)
    """
    if not prior_turns:
        return True, "INDEPENDENT: First turn in conversation."

    q_lower = user_query.strip().lower()

    for term in CONTINUITY_LEAD_INS:
        if term in q_lower:
            return False, f"RELATED: Continuity phrase '{term}'."

    followup_start_patterns = [
        r"^(add|include|also|now|with|along with|plus|and|or|so|what about|how about|which of|filter by|group by|sort by|only)\b",
    ]
    for pat in followup_start_patterns:
        if re.search(pat, q_lower):
            if not re.search(r"\b(create\s+a?\s*new\s+table|create\s+dataset)\b", q_lower):
                return False, f"RELATED: Follow-up opener matching '{pat}'."

    for term in PRONOUN_TERMS:
        if re.search(r"\b" + re.escape(term) + r"\b", q_lower):
            return False, f"RELATED: References prior result via '{term}'."

    standalone_patterns = [
        r"^(return|show|get|list|display|find|give)\s+(me\s+)?all\s+",
        r"^(select|fetch)\s+",
    ]
    for pat in standalone_patterns:
        if re.search(pat, q_lower):
            return True, "INDEPENDENT: Self-contained standalone query."

    return True, "INDEPENDENT: No explicit follow-up dependency detected."


def build_active_history_text(
    conversation_messages: list[Any],
    current_question: str,
    max_turns: int = 4,
) -> tuple[str, str]:
    """Walk recent conversation messages and return (classification, formatted_history_text)."""
    pairs: list[dict[str, str]] = []
    pending_user: str | None = None
    for msg in conversation_messages:
        if msg.role == "user":
            pending_user = msg.content
        elif msg.role == "assistant" and pending_user is not None:
            pairs.append(
                {
                    "user_query": pending_user,
                    "sql": msg.sql_text or "",
                    "answer": (msg.content or "")[:240],
                }
            )
            pending_user = None

    recent = pairs[-max_turns:]
    is_standalone, reason = classify_query_context(current_question, recent)
    if is_standalone or not recent:
        return "INDEPENDENT", ""

    # Include only the contiguous related chain leading up to now
    chain: list[dict[str, str]] = [recent[-1]]
    for idx in range(len(recent) - 2, -1, -1):
        prev_is_standalone, _ = classify_query_context(chain[0]["user_query"], recent[: idx + 1])
        if prev_is_standalone:
            break
        chain.insert(0, recent[idx])

    lines = []
    for i, turn in enumerate(chain, start=1):
        lines.append(
            f"Turn {i}:\n  User: {turn['user_query']}\n  SQL: {turn['sql']}\n  Summary: {turn['answer']}"
        )
    return "RELATED", "\n".join(lines)


# ==============================================================================
# 2. Structured Query Intent & Entity Extractor
# ==============================================================================

CONCEPT_SYNONYMS: dict[str, list[str]] = {
    "salary": ["salary", "annual salary", "ctc", "earnings", "gross pay", "base pay", "compensation", "pay"],
    "department_code": ["department", "dept", "division", "team", "unit", "talent", "finance", "engineering", "sales", "operations"],
    "region": ["region", "location", "office", "north america", "europe", "apac", "latam", "city"],
    "status": ["attrition", "resigned", "active", "headcount", "turnover", "churn", "status"],
    "performance_rating": ["performance", "rating", "performance score", "evaluation"],
    "job_satisfaction": ["satisfaction", "job satisfaction", "happiness", "morale"],
    "overtime": ["overtime", "extra hours", "overworked"],
    "years_at_company": ["tenure", "years at company", "longevity", "experience"],
    "allocated_amount": ["budget", "allocated", "allocation", "budget utilization", "budget variance"],
    "actual_amount": ["actual", "actual spend", "burn"],
    "amount": ["expense", "expenses", "spend", "invoice", "invoices", "overdue", "cost", "revenue"],
    "vendor": ["vendor", "supplier", "merchant"],
}


def extract_query_entities(user_query: str) -> dict[str, Any]:
    if not user_query:
        return {"attributes": [], "metrics": [], "conditions": [], "output_type": "records"}

    q_lower = user_query.lower()
    attributes: set[str] = set()
    metrics: list[str] = []
    conditions: list[str] = []

    for concept, syns in CONCEPT_SYNONYMS.items():
        for syn in syns:
            if re.search(r"\b" + re.escape(syn) + r"\b", q_lower):
                attributes.add(concept)
                break

    for field_pat, col_name in [
        (r"(salary|pay|ctc)\s*(is|above|below|greater than|less than|>|<|=)\s*(\d[\d,]*)", "salary"),
        (r"(rating|performance)\s*(is|above|below|greater than|less than|>|<|=)\s*(\d+)", "performance_rating"),
    ]:
        m = re.search(field_pat, q_lower)
        if m:
            conditions.append(f"{col_name} {m.group(2)} {m.group(3)}")
            attributes.add(col_name)

    if any(w in q_lower for w in ("average", "avg", "mean")):
        metrics.append("average")
    if any(w in q_lower for w in ("total", "sum")):
        metrics.append("sum")
    if any(w in q_lower for w in ("count", "how many", "headcount", "number of")):
        metrics.append("count")
    if any(w in q_lower for w in ("rate", "percentage", "ratio", "share", "utilization")):
        metrics.append("rate")

    output_type = "count" if "count" in metrics else ("aggregation" if metrics else "records")
    return {
        "attributes": sorted(attributes),
        "metrics": metrics,
        "conditions": conditions,
        "output_type": output_type,
    }


# ==============================================================================
# 3. Instant Deterministic Summary & Schema Metadata Query Handler
# ==============================================================================


def classify_metadata_intent(user_query: str) -> str:
    """Return INTENT_COLUMNS, INTENT_SUMMARY, or NONE."""
    q = user_query.lower().strip()

    # Data transformation requests must NEVER trigger metadata summary shortcuts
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
        "compare", "by department", "by region", "attrition", "budget", "expense", "invoice",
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


def handle_file_metadata_query(
    user_query: str,
    files: list[UploadedFile],
) -> dict[str, Any] | None:
    """Handle schema/column/summary questions over uploaded files deterministically (0 LLM tokens)."""
    if not files:
        return None
    intent = classify_metadata_intent(user_query)
    if intent == "NONE":
        return None

    q_lower = user_query.lower()
    matched = [
        f
        for f in files
        if f.original_name.lower() in q_lower
        or f.original_name.lower().rsplit(".", 1)[0] in q_lower
        or f.table_name.lower() in q_lower
    ]
    targets = matched or files

    if intent == "INTENT_COLUMNS":
        columns = ["file", "table_name", "column_name", "dtype", "null_count", "distinct_count"]
        rows: list[dict[str, Any]] = []
        for f in targets:
            for c in f.profile_json.get("columns", []):
                rows.append(
                    {
                        "file": f.original_name,
                        "table_name": f.table_name,
                        "column_name": c.get("name"),
                        "dtype": c.get("dtype"),
                        "null_count": c.get("null_count", 0),
                        "distinct_count": c.get("distinct_count", 0),
                    }
                )
        names = ", ".join(f.original_name for f in targets)
        return {
            "answer": f"Here is the column schema for **{names}** ({len(rows)} total columns).",
            "columns": columns,
            "rows": rows,
        }

    # INTENT_SUMMARY
    columns = ["file", "column", "dtype", "distinct", "nulls", "min", "max", "samples"]
    rows = []
    for f in targets:
        for c in f.profile_json.get("columns", []):
            samples = ", ".join(str(v) for v in (c.get("sample_values") or [])[:3])
            rows.append(
                {
                    "file": f.original_name,
                    "column": c.get("name"),
                    "dtype": c.get("dtype"),
                    "distinct": c.get("distinct_count", 0),
                    "nulls": c.get("null_count", 0),
                    "min": c.get("min", "—"),
                    "max": c.get("max", "—"),
                    "samples": samples or "—",
                }
            )
    file_summaries = "; ".join(
        f"**{f.original_name}** ({f.profile_json.get('row_count', 0)} rows, {f.profile_json.get('column_count', 0)} cols)"
        for f in targets
    )
    return {
        "answer": f"Dataset summary for {file_summaries}:",
        "columns": columns,
        "rows": rows,
    }


# ==============================================================================
# 4. Relationship Graph & Normalized Pre-LLM Join Validator
# ==============================================================================

IDENTIFIER_SYNONYMS: dict[str, str] = {
    "empid": "employee_id",
    "employeeid": "employee_id",
    "employeecode": "employee_id",
    "staffid": "employee_id",
    "workerid": "employee_id",
    "deptid": "department_id",
    "departmentid": "department_id",
    "deptcode": "department_code",
    "departmentcode": "department_code",
    "custid": "customer_id",
    "customerid": "customer_id",
    "clientid": "customer_id",
    "orderid": "order_id",
    "productid": "product_id",
    "sku": "product_id",
    "vendorid": "vendor_id",
}


def detect_identifier_family(col_name: str) -> str:
    norm = re.sub(r"[^a-z0-9]", "", str(col_name).lower())
    if norm in IDENTIFIER_SYNONYMS:
        return IDENTIFIER_SYNONYMS[norm]
    if "staff" in norm or "employee" in norm or norm.startswith("emp"):
        return "employee_id"
    if "dept" in norm or "department" in norm:
        return "department_code"
    if "customer" in norm or "client" in norm:
        return "customer_id"
    if "order" in norm:
        return "order_id"
    if "product" in norm or "item" in norm or "sku" in norm:
        return "product_id"
    if norm in ("id", "code", "key", "email"):
        return f"generic_{norm}"
    return norm


@dataclass
class JoinCandidate:
    left_table: str
    left_column: str
    right_table: str
    right_column: str
    overlap_count: int
    family: str


def validate_dataframe_pair_join(
    left_name: str,
    df_left: pd.DataFrame,
    right_name: str,
    df_right: pd.DataFrame,
) -> list[JoinCandidate]:
    """Find valid joins between two DataFrames using normalized identifier families + value overlap."""
    candidates: list[JoinCandidate] = []
    left_fams: dict[str, list[str]] = {}
    for c in df_left.columns:
        left_fams.setdefault(detect_identifier_family(c), []).append(c)

    right_fams: dict[str, list[str]] = {}
    for c in df_right.columns:
        right_fams.setdefault(detect_identifier_family(c), []).append(c)

    shared_families = set(left_fams.keys()) & set(right_fams.keys())
    for fam in sorted(shared_families):
        for lc in left_fams[fam]:
            v1 = set(df_left[lc].dropna().astype(str).str.strip().str.lower().unique())
            if not v1:
                continue
            for rc in right_fams[fam]:
                v2 = set(df_right[rc].dropna().astype(str).str.strip().str.lower().unique())
                overlap = len(v1 & v2)
                if overlap > 0:
                    candidates.append(
                        JoinCandidate(
                            left_table=left_name,
                            left_column=lc,
                            right_table=right_name,
                            right_column=rc,
                            overlap_count=overlap,
                            family=fam,
                        )
                    )

    candidates.sort(key=lambda c: c.overlap_count, reverse=True)
    return candidates


# ==============================================================================
# 5. Safe Duplicate Column Sanitizer
# ==============================================================================


def deduplicate_columns(columns: list[str]) -> list[str]:
    """Ensure SQL result column names are 100% unique (e.g. salary, salary_1, salary_2)."""
    seen: dict[str, int] = {}
    unique: list[str] = []
    for col in columns:
        name = str(col).strip() or "col"
        if name not in seen:
            seen[name] = 0
            unique.append(name)
        else:
            seen[name] += 1
            unique.append(f"{name}_{seen[name]}")
    return unique
