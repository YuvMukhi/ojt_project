"""Structured Query Intent & Entity Extractor (ported from dsa-aiml-text-to-insight)."""

from __future__ import annotations

import re
from typing import Any

CONCEPT_SYNONYMS: dict[str, list[str]] = {
    "PerformanceRating": ["performance rating", "performance score", "rating", "evaluation score"],
    "Salary": ["salary", "annual salary", "ctc", "earnings", "gross pay", "base pay", "package", "compensation"],
    "NetPay": ["net pay", "take home", "paycheck", "net earnings"],
    "AnnualBonus": ["annual bonus", "bonus", "annual incentive", "yearly bonus"],
    "EmploymentType": ["employment type", "work type", "job type", "full time", "part time", "contract", "intern"],
    "FullName": ["full name", "employee name", "staff name", "name", "worker name"],
    "Department": ["department", "dept", "division", "team", "unit"],
    "Location": ["office location", "location", "office", "city", "region", "country"],
    "Revenue": ["revenue", "sales", "amount", "spend", "cost", "expense", "budget", "profit"],
    "Identifier": ["staff id", "employee id", "emp id", "customer id", "order id", "product id", "sku"],
}


def extract_query_entities(user_query: str) -> dict[str, Any]:
    if not user_query:
        return {"attributes": [], "metrics": [], "conditions": [], "output_type": "records"}

    q_lower = user_query.lower()
    attributes: set[str] = set()
    conditions: list[str] = []
    metrics: list[str] = []

    for concept, syns in CONCEPT_SYNONYMS.items():
        for syn in syns:
            if re.search(r"\b" + re.escape(syn) + r"\b", q_lower):
                attributes.add(concept)
                break

    for pat, label in [
        (r"(rating|performance)\s*(is|below|above|greater than|less than|>|<|=)\s*(\d+)", "PerformanceRating"),
        (r"(salary|pay|ctc|revenue|amount)\s*(is|below|above|greater than|less than|>|<|=)\s*(\d[\d,]*)", "NumericMetric"),
    ]:
        m = re.search(pat, q_lower)
        if m:
            conditions.append(f"{label} {m.group(2)} {m.group(3)}")

    if any(w in q_lower for w in ("average", "avg", "mean")):
        metrics.append("average")
    if any(w in q_lower for w in ("total", "sum")):
        metrics.append("sum")
    if any(w in q_lower for w in ("count", "how many", "number of")):
        metrics.append("count")
    if any(w in q_lower for w in ("top", "highest", "lowest", "bottom", "rank")):
        metrics.append("ranking")

    output_type = "count" if "count" in metrics else ("aggregation" if metrics else "records")
    return {
        "attributes": sorted(attributes),
        "metrics": metrics,
        "conditions": conditions,
        "output_type": output_type,
    }
