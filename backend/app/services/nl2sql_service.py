"""End-to-end NL2SQL orchestration for both business data (Postgres RO) and uploaded files (DuckDB)."""

from __future__ import annotations

import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.agents.insight_agent import build_chart_spec, narrate_insight
from app.agents.join_planner import plan_and_validate_joins
from app.agents.router_agent import route_question
from app.agents.sql_agent import generate_sql, repair_sql
from app.config import get_settings
from app.db.models import UploadedFile, UserAccess
from app.schemas import ChartSpec
from app.services.audit_service import AuditService
from app.services.file_service import FileService
from app.services.llm_client import LLMClient
from app.services.policy_service import EffectivePolicy, PolicyService
from app.services.sql_guard import SQLGuardError, validate_and_rewrite_sql
from app.services.storage import StorageService


def _serialize_value(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


@dataclass
class QueryOutcome:
    status: str  # ok | blocked | error
    answer: str
    sql: str | None = None
    columns: list[str] | None = None
    rows: list[dict[str, Any]] | None = None
    row_count: int = 0
    chart_spec: ChartSpec | None = None
    block_reason: str | None = None
    source: str = "business"
    latency_ms: int = 0
    tokens_used: int = 0
    audit_id: str | None = None


class NL2SQLService:
    def __init__(
        self,
        *,
        db: Session,
        ro_db: Session,
        storage: StorageService,
        llm: LLMClient | None = None,
    ) -> None:
        self.db = db
        self.ro_db = ro_db
        self.storage = storage
        self.llm = llm or LLMClient(db=db)
        self.policy_service = PolicyService(db)
        self.audit_service = AuditService(db)
        self.file_service = FileService(db, storage)
        self.settings = get_settings()

    def answer_question(
        self,
        *,
        profile: UserAccess,
        question: str,
        file_ids: list[str] | None = None,
    ) -> QueryOutcome:
        start = time.perf_counter()
        policy = self.policy_service.get_effective_policy(profile)

        attached_files: list[UploadedFile] = []
        if file_ids:
            attached_files = self.file_service.get_user_files_by_ids(profile.user_id, file_ids)

        decision = route_question(question, attached_files, policy.has_business_access)

        if decision.source == "files":
            return self._run_file_query(
                profile=profile,
                question=question,
                files=decision.selected_files,
                start=start,
            )

        return self._run_business_query(
            profile=profile,
            policy=policy,
            question=question,
            start=start,
        )

    def _run_business_query(
        self,
        *,
        profile: UserAccess,
        policy: EffectivePolicy,
        question: str,
        start: float,
    ) -> QueryOutcome:
        if not policy.has_business_access:
            reason = (
                "Your current access profile (role=viewer, department=none) does not have permission "
                "to query company business data. You can upload CSV/Excel files on the Files page for "
                "ad-hoc analysis, or ask an Admin to upgrade your access profile."
            )
            latency_ms = int((time.perf_counter() - start) * 1000)
            audit = self.audit_service.log_query(
                user_id=profile.user_id,
                question=question,
                status="blocked",
                block_reason=reason,
                latency_ms=latency_ms,
                source="business",
            )
            return QueryOutcome(
                status="blocked",
                answer=reason,
                block_reason=reason,
                source="business",
                latency_ms=latency_ms,
                audit_id=audit.id,
            )

        dialect = self.ro_db.bind.dialect.name if self.ro_db.bind is not None else "postgresql"
        expected_schema = "business" if dialect == "postgresql" else None
        schema_bundle = self.policy_service.build_allowed_schema_prompt(policy, question, dialect=dialect)

        total_tokens = 0
        generated_sql = ""
        validated_sql = ""

        try:
            gen = generate_sql(
                self.llm,
                question=question,
                schema_text=schema_bundle["schema_text"],
                metrics_text=schema_bundle["metrics_text"],
                dialect=dialect,
            )
            total_tokens += gen.tokens_used
            generated_sql = gen.sql
            explanation = gen.explanation
        except Exception as exc:
            latency_ms = int((time.perf_counter() - start) * 1000)
            err = f"Failed to generate SQL: {exc}"
            audit = self.audit_service.log_query(
                user_id=profile.user_id,
                question=question,
                status="error",
                block_reason=err,
                latency_ms=latency_ms,
                tokens_used=total_tokens,
                source="business",
            )
            return QueryOutcome(
                status="error",
                answer=err,
                source="business",
                latency_ms=latency_ms,
                tokens_used=total_tokens,
                audit_id=audit.id,
            )

        if not generated_sql:
            reason = explanation or "This question cannot be answered with the tables permitted by your policy."
            latency_ms = int((time.perf_counter() - start) * 1000)
            audit = self.audit_service.log_query(
                user_id=profile.user_id,
                question=question,
                status="blocked",
                block_reason=reason,
                latency_ms=latency_ms,
                tokens_used=total_tokens,
                source="business",
            )
            return QueryOutcome(
                status="blocked",
                answer=reason,
                block_reason=reason,
                source="business",
                latency_ms=latency_ms,
                tokens_used=total_tokens,
                audit_id=audit.id,
            )

        # Validate + execute with up to 2 repair attempts on DB execution error
        columns: list[str] = []
        rows: list[dict[str, Any]] = []
        last_error: str | None = None

        for attempt in range(3):
            try:
                guard = validate_and_rewrite_sql(
                    generated_sql,
                    policy,
                    dialect=dialect,
                    expected_schema=expected_schema,
                )
                validated_sql = guard.validated_sql
            except SQLGuardError as exc:
                reason = f"Blocked by SQL policy guard: {exc}"
                latency_ms = int((time.perf_counter() - start) * 1000)
                audit = self.audit_service.log_query(
                    user_id=profile.user_id,
                    question=question,
                    generated_sql=generated_sql,
                    status="blocked",
                    block_reason=reason,
                    latency_ms=latency_ms,
                    tokens_used=total_tokens,
                    source="business",
                )
                return QueryOutcome(
                    status="blocked",
                    answer=reason,
                    sql=generated_sql,
                    block_reason=reason,
                    source="business",
                    latency_ms=latency_ms,
                    tokens_used=total_tokens,
                    audit_id=audit.id,
                )

            try:
                result = self.ro_db.execute(text(validated_sql))
                columns = list(result.keys())
                rows = [
                    {k: _serialize_value(v) for k, v in zip(columns, raw_row)}
                    for raw_row in result.fetchall()
                ]
                last_error = None
                break
            except Exception as exc:
                self.ro_db.rollback()
                last_error = str(exc)
                if attempt < 2:
                    try:
                        repaired = repair_sql(
                            self.llm,
                            question=question,
                            schema_text=schema_bundle["schema_text"],
                            failed_sql=validated_sql,
                            error_message=last_error,
                            dialect=dialect,
                        )
                        total_tokens += repaired.tokens_used
                        if repaired.sql:
                            generated_sql = repaired.sql
                            continue
                    except Exception:
                        break
                break

        if last_error is not None:
            latency_ms = int((time.perf_counter() - start) * 1000)
            audit = self.audit_service.log_query(
                user_id=profile.user_id,
                question=question,
                generated_sql=generated_sql,
                validated_sql=validated_sql,
                status="error",
                block_reason=last_error,
                latency_ms=latency_ms,
                tokens_used=total_tokens,
                source="business",
            )
            return QueryOutcome(
                status="error",
                answer=f"Query execution failed after repair attempts: {last_error}",
                sql=validated_sql,
                source="business",
                latency_ms=latency_ms,
                tokens_used=total_tokens,
                audit_id=audit.id,
            )

        chart_spec = build_chart_spec(question, columns, rows)
        insight_text, insight_tokens = narrate_insight(
            self.llm,
            question=question,
            columns=columns,
            rows=rows,
            fallback_explanation=explanation,
        )
        total_tokens += insight_tokens
        latency_ms = int((time.perf_counter() - start) * 1000)

        audit = self.audit_service.log_query(
            user_id=profile.user_id,
            question=question,
            generated_sql=generated_sql,
            validated_sql=validated_sql,
            status="ok",
            row_count=len(rows),
            latency_ms=latency_ms,
            tokens_used=total_tokens,
            source="business",
        )
        return QueryOutcome(
            status="ok",
            answer=insight_text,
            sql=validated_sql,
            columns=columns,
            rows=rows,
            row_count=len(rows),
            chart_spec=chart_spec,
            source="business",
            latency_ms=latency_ms,
            tokens_used=total_tokens,
            audit_id=audit.id,
        )

    def _run_file_query(
        self,
        *,
        profile: UserAccess,
        question: str,
        files: list[UploadedFile],
        start: float,
    ) -> QueryOutcome:
        conn = self.file_service.build_duckdb_connection(files)
        total_tokens = 0
        try:
            # Build temporary EffectivePolicy scoped strictly to this user's uploaded tables
            file_policy = EffectivePolicy(
                user_id=profile.user_id,
                role=profile.role,
                level=profile.level,
                department=profile.department,
                region=profile.region,
                allowed_tables={f.table_name.lower() for f in files},
                allowed_columns={
                    f.table_name.lower(): {c["name"].lower() for c in f.profile_json.get("columns", [])}
                    for f in files
                },
                max_rows=self.settings.sql_max_rows,
            )

            join_hints = None
            if len(files) >= 2:
                joins, join_tokens = plan_and_validate_joins(conn, files, question, self.llm)
                total_tokens += join_tokens
                if joins:
                    join_hints = "\n".join(
                        f"- {j.left_table}.{j.left_column} = {j.right_table}.{j.right_column} "
                        f"(verified {j.overlap_count} matching rows)"
                        for j in joins
                    )

            schema_lines = []
            for f in files:
                cols = [
                    f"  - {c['name']} ({c['dtype']}, nulls={c.get('null_count', 0)})"
                    for c in f.profile_json.get("columns", [])
                ]
                schema_lines.append(
                    f"Table {f.table_name} (uploaded file '{f.original_name}', {f.profile_json.get('row_count', 0)} rows):\n"
                    + "\n".join(cols)
                )
            schema_text = "\n\n".join(schema_lines)

            gen = generate_sql(
                self.llm,
                question=question,
                schema_text=schema_text,
                metrics_text="None (ad-hoc uploaded files)",
                dialect="duckdb",
                join_hints=join_hints,
            )
            total_tokens += gen.tokens_used
            generated_sql = gen.sql
            explanation = gen.explanation

            if not generated_sql:
                reason = explanation or "Could not generate a query for the selected uploaded files."
                latency_ms = int((time.perf_counter() - start) * 1000)
                audit = self.audit_service.log_query(
                    user_id=profile.user_id,
                    question=question,
                    status="blocked",
                    block_reason=reason,
                    latency_ms=latency_ms,
                    tokens_used=total_tokens,
                    source="files",
                )
                return QueryOutcome(
                    status="blocked",
                    answer=reason,
                    block_reason=reason,
                    source="files",
                    latency_ms=latency_ms,
                    tokens_used=total_tokens,
                    audit_id=audit.id,
                )

            validated_sql = ""
            columns: list[str] = []
            rows: list[dict[str, Any]] = []
            last_error: str | None = None

            for attempt in range(3):
                try:
                    guard = validate_and_rewrite_sql(
                        generated_sql,
                        file_policy,
                        dialect="duckdb",
                        expected_schema=None,
                    )
                    validated_sql = guard.validated_sql
                except SQLGuardError as exc:
                    reason = f"Blocked by SQL policy guard: {exc}"
                    latency_ms = int((time.perf_counter() - start) * 1000)
                    audit = self.audit_service.log_query(
                        user_id=profile.user_id,
                        question=question,
                        generated_sql=generated_sql,
                        status="blocked",
                        block_reason=reason,
                        latency_ms=latency_ms,
                        tokens_used=total_tokens,
                        source="files",
                    )
                    return QueryOutcome(
                        status="blocked",
                        answer=reason,
                        sql=generated_sql,
                        block_reason=reason,
                        source="files",
                        latency_ms=latency_ms,
                        tokens_used=total_tokens,
                        audit_id=audit.id,
                    )

                try:
                    cursor = conn.execute(validated_sql)
                    columns = [desc[0] for desc in cursor.description]
                    rows = [
                        {k: _serialize_value(v) for k, v in zip(columns, raw_row)}
                        for raw_row in cursor.fetchall()
                    ]
                    last_error = None
                    break
                except Exception as exc:
                    last_error = str(exc)
                    if attempt < 2:
                        try:
                            repaired = repair_sql(
                                self.llm,
                                question=question,
                                schema_text=schema_text,
                                failed_sql=validated_sql,
                                error_message=last_error,
                                dialect="duckdb",
                            )
                            total_tokens += repaired.tokens_used
                            if repaired.sql:
                                generated_sql = repaired.sql
                                continue
                        except Exception:
                            break
                    break

            if last_error is not None:
                latency_ms = int((time.perf_counter() - start) * 1000)
                audit = self.audit_service.log_query(
                    user_id=profile.user_id,
                    question=question,
                    generated_sql=generated_sql,
                    validated_sql=validated_sql,
                    status="error",
                    block_reason=last_error,
                    latency_ms=latency_ms,
                    tokens_used=total_tokens,
                    source="files",
                )
                return QueryOutcome(
                    status="error",
                    answer=f"DuckDB query failed: {last_error}",
                    sql=validated_sql,
                    source="files",
                    latency_ms=latency_ms,
                    tokens_used=total_tokens,
                    audit_id=audit.id,
                )

            chart_spec = build_chart_spec(question, columns, rows)
            insight_text, insight_tokens = narrate_insight(
                self.llm,
                question=question,
                columns=columns,
                rows=rows,
                fallback_explanation=explanation,
            )
            total_tokens += insight_tokens
            latency_ms = int((time.perf_counter() - start) * 1000)

            audit = self.audit_service.log_query(
                user_id=profile.user_id,
                question=question,
                generated_sql=generated_sql,
                validated_sql=validated_sql,
                status="ok",
                row_count=len(rows),
                latency_ms=latency_ms,
                tokens_used=total_tokens,
                source="files",
            )
            return QueryOutcome(
                status="ok",
                answer=insight_text,
                sql=validated_sql,
                columns=columns,
                rows=rows,
                row_count=len(rows),
                chart_spec=chart_spec,
                source="files",
                latency_ms=latency_ms,
                tokens_used=total_tokens,
                audit_id=audit.id,
            )
        finally:
            conn.close()
