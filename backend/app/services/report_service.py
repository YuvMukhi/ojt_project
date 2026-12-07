"""Async Report Job orchestration (Flow C)."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from app.agents.builder_agent import build_report
from app.agents.mapper_agent import map_content_to_template
from app.agents.qa_agent import run_qa_and_autofix
from app.agents.template_analyst import analyze_template
from app.db.models import ReportJob, Template, UserAccess, utcnow
from app.db.session import ROSessionLocal, SessionLocal
from app.services.llm_client import LLMClient
from app.services.nl2sql_service import NL2SQLService
from app.services.storage import StorageService, get_storage

NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])(\d+(?:,\d{3})*(?:\.\d+)?)")


def _extract_sub_questions(request_text: str) -> list[str]:
    """Split a multi-part report request into 1-3 concrete data questions."""
    parts = [p.strip() for p in re.split(r"[;\n]+|\band also\b", request_text) if len(p.strip()) > 6]
    if not parts:
        return [request_text]
    return parts[:3]


def _collect_numbers_from_rows(rows: list[dict[str, Any]]) -> list[str]:
    nums: list[str] = []
    for row in rows[:50]:
        for v in row.values():
            for m in NUMBER_RE.findall(str(v)):
                if m not in nums:
                    nums.append(m)
    return nums


def execute_report_job(
    job_id: str,
    *,
    db: Session | None = None,
    ro_db: Session | None = None,
    storage: StorageService | None = None,
    llm: LLMClient | None = None,
) -> None:
    """Runs the full report pipeline and updates ReportJob progress in the DB."""
    own_db = db is None
    own_ro = ro_db is None
    session = db or SessionLocal()
    ro_session = ro_db or ROSessionLocal()
    store = storage or get_storage()

    try:
        job = session.get(ReportJob, job_id)
        if job is None:
            return

        def _update(status: str, progress: int, **extra: Any) -> None:
            job.status = status
            job.progress = progress
            job.updated_at = utcnow()
            for k, v in extra.items():
                setattr(job, k, v)
            session.commit()

        _update("running", 10)

        template = session.get(Template, job.template_id)
        profile = session.get(UserAccess, job.user_id)
        if template is None or profile is None:
            _update("failed", 100, error="Template or user profile not found.")
            return

        template_local = store.resolve_local_path(template.storage_path)
        analysis = template.analysis_json or analyze_template(template_local, template.file_type)
        _update("running", 25)

        # Step 3: Run governed data queries for each requested section
        llm_client = llm or LLMClient(db=session)
        nl2sql = NL2SQLService(db=session, ro_db=ro_session, storage=store, llm=llm_client)

        questions = _extract_sub_questions(job.request_text)
        findings: list[dict[str, Any]] = []
        lineage_queries: list[dict[str, Any]] = []

        for idx, q in enumerate(questions):
            outcome = nl2sql.answer_question(
                profile=profile,
                question=q,
                file_ids=job.file_ids,
            )
            finding = {
                "question": q,
                "status": outcome.status,
                "answer": outcome.answer,
                "sql": outcome.sql,
                "columns": outcome.columns or [],
                "rows": outcome.rows or [],
                "chart_spec": outcome.chart_spec.model_dump() if outcome.chart_spec else None,
            }
            findings.append(finding)
            lineage_queries.append(
                {
                    "query_id": outcome.audit_id or f"q_{idx}",
                    "question": q,
                    "sql": outcome.sql,
                    "status": outcome.status,
                    "row_count": outcome.row_count,
                    "numbers": _collect_numbers_from_rows(outcome.rows or []),
                    "rows_preview": (outcome.rows or [])[:10],
                }
            )
            _update("running", 25 + int(35 * (idx + 1) / len(questions)))

        # Step 4: Map content to template placeholders
        mappings, _ = map_content_to_template(
            llm_client,
            request_text=job.request_text,
            template_analysis=analysis,
            findings=findings,
        )
        _update("running", 72)

        # Step 5: Build PPTX/DOCX output
        ext = template.file_type.lower().lstrip(".")
        rel_output = f"outputs/{job.id}.{ext}"
        output_local = store.resolve_local_path(rel_output)
        build_report(
            file_type=ext,
            template_path=template_local,
            output_path=output_local,
            mappings=mappings,
            findings=findings,
        )
        _update("running", 88)

        # Step 6: QA agent checks & auto-fixes
        lineage_payload = {
            "template_id": template.id,
            "template_name": template.name,
            "queries": lineage_queries,
            "mappings": mappings,
        }
        qa = run_qa_and_autofix(
            output_path=output_local,
            file_type=ext,
            lineage=lineage_payload,
        )
        lineage_payload["qa_passed"] = qa.passed
        lineage_payload["qa_auto_fixes"] = qa.auto_fixes

        _update(
            "done",
            100,
            output_path=rel_output,
            lineage_json=lineage_payload,
            warnings_json=qa.warnings,
            error=None,
        )
    except Exception as exc:
        try:
            job = session.get(ReportJob, job_id)
            if job is not None:
                job.status = "failed"
                job.progress = 100
                job.error = str(exc)
                job.updated_at = utcnow()
                session.commit()
        except Exception:
            session.rollback()
    finally:
        if own_db:
            session.close()
        if own_ro:
            ro_session.close()
