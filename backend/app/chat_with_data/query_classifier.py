"""Dual-layer conversation context classifier (ported from dsa-aiml-text-to-insight)."""

from __future__ import annotations

import re

CONTINUITY_LEAD_INS = [
    "and who", "or which", "what about", "how about", "which of them",
    "which of these", "which of those", "and which", "and whose",
    "among them", "among these", "from that result", "from those",
    "from these", "from that list", "same employees", "same dataset",
    "same people", "same records", "filtered result", "previous result",
    "above result", "above filter", "above query", "last result",
    "previous query", "prior result", "add a column", "add column",
    "add field", "add a field", "add filter", "add a filter",
    "also include", "also show", "also add", "also get", "also filter",
    "now add", "now filter", "now show", "now list", "and now",
    "and then", "along with", "include column", "include field",
    "with column", "plus column", "break it down", "break that down",
    "sort that", "filter that", "group that",
]

PRONOUN_TERMS = ["these", "those", "them", "their", "they", "above", "prior", "previous"]


def classify_query_context(user_query: str, history: list | None = None) -> tuple[bool, str]:
    """Return (is_standalone, reason). True -> INDEPENDENT, False -> RELATED."""
    if not history:
        return True, "INDEPENDENT: No previous conversation history."

    q_lower = user_query.strip().lower()

    for term in CONTINUITY_LEAD_INS:
        if term in q_lower:
            return False, f"RELATED: Contains continuity phrase '{term}'."

    followup_starts = [
        r"^(add|include|also|now|with|along with|plus|and|or|so|what about|how about|which of|filter by|group by|sort by|only)\b",
    ]
    for pat in followup_starts:
        if re.search(pat, q_lower):
            if not re.search(r"\b(create\s+a?\s*new\s+table|create\s+dataset)\b", q_lower):
                return False, f"RELATED: Follow-up opener '{pat}'."

    for term in PRONOUN_TERMS:
        if re.search(r"\b" + re.escape(term) + r"\b", q_lower):
            return False, f"RELATED: References prior context via '{term}'."

    standalone_starts = [
        r"^(return|show|get|list|display|find|give)\s+(me\s+)?all\s+",
        r"^(select|fetch)\s+",
    ]
    for pat in standalone_starts:
        if re.search(pat, q_lower):
            return True, "INDEPENDENT: Self-contained standalone query."

    return True, "INDEPENDENT: No explicit context dependency detected."
