"""Identifier Family Relationship Graph & Pre-LLM Join Validator (ported from dsa-aiml-text-to-insight)."""

from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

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
class ValidatedJoin:
    left_table: str
    left_column: str
    right_table: str
    right_column: str
    overlap_count: int
    family: str


def find_validated_joins(dataframes: dict[str, pd.DataFrame]) -> list[ValidatedJoin]:
    """Detect all compatible join paths across loaded tables with normalized overlap > 0."""
    names = list(dataframes.keys())
    found: list[ValidatedJoin] = []

    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            lt, rt = names[i], names[j]
            df_l, df_r = dataframes[lt], dataframes[rt]

            l_fams: dict[str, list[str]] = {}
            for c in df_l.columns:
                l_fams.setdefault(detect_identifier_family(c), []).append(c)
            r_fams: dict[str, list[str]] = {}
            for c in df_r.columns:
                r_fams.setdefault(detect_identifier_family(c), []).append(c)

            pair_best: ValidatedJoin | None = None
            for fam in sorted(set(l_fams.keys()) & set(r_fams.keys())):
                for lc in l_fams[fam]:
                    v1 = set(df_l[lc].dropna().astype(str).str.strip().str.lower().unique())
                    if not v1:
                        continue
                    for rc in r_fams[fam]:
                        v2 = set(df_r[rc].dropna().astype(str).str.strip().str.lower().unique())
                        overlap = len(v1 & v2)
                        if overlap > 0:
                            cand = ValidatedJoin(
                                left_table=lt,
                                left_column=lc,
                                right_table=rt,
                                right_column=rc,
                                overlap_count=overlap,
                                family=fam,
                            )
                            if pair_best is None or cand.overlap_count > pair_best.overlap_count:
                                pair_best = cand
            if pair_best is not None:
                found.append(pair_best)

    return found


def deduplicate_columns(columns: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out: list[str] = []
    for c in columns:
        name = str(c).strip() or "col"
        if name not in seen:
            seen[name] = 0
            out.append(name)
        else:
            seen[name] += 1
            out.append(f"{name}_{seen[name]}")
    return out
