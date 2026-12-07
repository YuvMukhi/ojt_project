"""Deterministic router for choosing business warehouse vs user-uploaded files."""

from __future__ import annotations

from dataclasses import dataclass

from app.db.models import UploadedFile


@dataclass
class RouteDecision:
    source: str  # "business" | "files"
    selected_files: list[UploadedFile]
    reason: str


def route_question(
    question: str,
    attached_files: list[UploadedFile],
    has_business_access: bool,
) -> RouteDecision:
    """Choose whether to query uploaded files (DuckDB) or business warehouse (Postgres)."""
    if not attached_files:
        return RouteDecision(
            source="business",
            selected_files=[],
            reason="No uploaded files attached; routing to business warehouse.",
        )

    # If user explicitly attached files (or has no business access), select relevant files by profile match
    q_tokens = set(question.lower().replace(",", " ").replace("?", " ").split())
    scored: list[tuple[int, UploadedFile]] = []
    for f in attached_files:
        score = 1  # baseline since user attached it
        name_lower = f.original_name.lower()
        if any(tok in name_lower for tok in q_tokens if len(tok) > 2):
            score += 3
        cols = [str(c.get("name", "")).lower() for c in f.profile_json.get("columns", [])]
        for c in cols:
            if c in question.lower() or any(part in q_tokens for part in c.split("_") if len(part) > 2):
                score += 2
        scored.append((score, f))

    scored.sort(key=lambda item: item[0], reverse=True)
    # Keep all files with score >= 2, or all attached files if none matched strongly
    relevant = [f for s, f in scored if s >= 2] or [f for _, f in scored]

    return RouteDecision(
        source="files",
        selected_files=relevant,
        reason=f"Selected {len(relevant)} uploaded file(s) for DuckDB analysis.",
    )
