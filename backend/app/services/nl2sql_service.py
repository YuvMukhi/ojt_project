"""End-to-end NL2SQL orchestration for both business data (Postgres RO) and uploaded files (DuckDB).

Enhanced with dsa-aiml-text-to-insight chat-with-data intelligence:
  - Dual-layer INDEPENDENT vs RELATED conversation context chaining
  - Structured entity & intent extraction
  - Instant deterministic summary & schema metadata answers (0 LLM tokens)
  - Relationship-graph + normalized overlap pre-LLM join validation
  - Safe duplicate-column deduplication
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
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
from app.services.chat_intelligence import (
    build_active_history_text,
    deduplicate_columns,
    extract_query_entities,
    handle_file_metadata_query,
    validate_dataframe_pair_join,
)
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
    context_mode: str = "INDEPENDENT"
    join_summary: list[str] = field(default_factory=list)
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
        conversation_messages: list[Any] | None = None,
    ) -> QueryOutcome:
        start = time.perf_counter()
        policy = self.policy_service.get_effective_policy(profile)

        context_mode, history_text = build_active_history_text(
            conversation_messages or [], question
        )
        extracted_entities = extract_query_entities(question)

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
                context_mode=context_mode,
                history_text=history_text,
                extracted_entities=extracted_entities,
            )

        return self._run_business_query(
            profile=profile,
            policy=policy,
            question=question,
            start=start,
            context_mode=context_mode,
            history_text=history_text,
            extracted_entities=extracted_entities,
        )

    def _run_business_query(
        self,
        *,
        profile: UserAccess,
        policy: EffectivePolicy,
        question: str,
        start: float,
        context_mode: str = "INDEPENDENT",
        history_text: str = "",
        extracted_entities: dict[str, Any] | None = None,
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
                context_mode=context_mode,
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
                conversation_context=history_text or None,
                extracted_entities=extracted_entities,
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
                context_mode=context_mode,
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
                context_mode=context_mode,
                latency_ms=latency_ms,
                tokens_used=total_tokens,
                audit_id=audit.id,
            )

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
                    context_mode=context_mode,
                    latency_ms=latency_ms,
                    tokens_used=total_tokens,
                    audit_id=audit.id,
                )

            try:
                result = self.ro_db.execute(text(validated_sql))
                columns = deduplicate_columns(list(result.keys()))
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
                context_mode=context_mode,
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
            context_mode=context_mode,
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
        context_mode: str = "INDEPENDENT",
        history_text: str = "",
        extracted_entities: dict[str, Any] | None = None,
    ) -> QueryOutcome:
        # 1. Instant deterministic summary/schema metadata shortcut (0 LLM tokens)
        meta_shortcut = handle_file_metadata_query(question, files)
        if meta_shortcut is not None:
            latency_ms = int((time.perf_counter() - start) * 1000)
            audit = self.audit_service.log_query(
                user_id=profile.user_id,
                question=question,
                status="ok",
                row_count=len(meta_shortcut["rows"]),
                latency_ms=latency_ms,
                tokens_used=0,
                source="files",
            )
            return QueryOutcome(
                status="ok",
                answer=meta_shortcut["answer"],
                columns=meta_shortcut["columns"],
                rows=meta_shortcut["rows"],
                row_count=len(meta_shortcut["rows"]),
                source="files",
                context_mode=context_mode,
                latency_ms=latency_ms,
                audit_id=audit.id,
            )

        conn, dfs = self.file_service.build_duckdb_connection(files)
        total_tokens = 0
        join_summary: list[str] = []
        try:
            # Build temporary EffectivePolicy scoped strictly to this user's uploaded tables (including multi-sheet tables)
            allowed_tables = {t.lower() for t in dfs.keys()}
            allowed_columns = {
                t.lower(): {str(c).lower() for c in df.columns}
                for t, df in dfs.items()
            }
            file_policy = EffectivePolicy(
                user_id=profile.user_id,
                role=profile.role,
                level=profile.level,
                department=profile.department,
                region=profile.region,
                allowed_tables=allowed_tables,
                allowed_columns=allowed_columns,
                max_rows=self.settings.sql_max_rows,
            )

            # 2. Pre-LLM relationship graph + normalized overlap join validation
            join_hint_lines: list[str] = []
            table_names = list(dfs.keys())
            if len(table_names) >= 2:
                for i in range(len(table_names)):
                    for j in range(i + 1, len(table_names)):
                        candidates = validate_dataframe_pair_join(
                            table_names[i], dfs[table_names[i]], table_names[j], dfs[table_names[j]]
                        )
                        if candidates:
                            best = candidates[0]
                            line = (
                                f"{best.left_table}.{best.left_column} = {best.right_table}.{best.right_column} "
                                f"(family={best.family}, {best.overlap_count} matching values)"
                            )
                            join_hint_lines.append(f"- {line}")
                            join_summary.append(line)

                if not join_hint_lines:
                    joins, join_tokens = plan_and_validate_joins(conn, files, question, self.llm)
                    total_tokens += join_tokens
                    for jn in joins:
                        line = (
                            f"{jn.left_table}.{jn.left_column} = {jn.right_table}.{jn.right_column} "
                            f"({jn.overlap_count} matching rows)"
                        )
                        join_hint_lines.append(f"- {line}")
                        join_summary.append(line)

            join_hints = "\n".join(join_hint_lines) if join_hint_lines else None

            schema_lines = []
            for t_name, df in dfs.items():
                cols = [f"  - {c} ({df[c].dtype}, nulls={int(df[c].isna().sum())})" for c in df.columns]
                schema_lines.append(f"Table {t_name} ({len(df)} rows):\n" + "\n".join(cols))
            schema_text = "\n\n".join(schema_lines)

            gen = generate_sql(
                self.llm,
                question=question,
                schema_text=schema_text,
                metrics_text="None (ad-hoc uploaded files)",
                dialect="duckdb",
                join_hints=join_hints,
                conversation_context=history_text or None,
                extracted_entities=extracted_entities,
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
                    context_mode=context_mode,
                    join_summary=join_summary,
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
                        context_mode=context_mode,
                        join_summary=join_summary,
                        latency_ms=latency_ms,
                        tokens_used=total_tokens,
                        audit_id=audit.id,
                    )

                try:
                    cursor = conn.execute(validated_sql)
                    columns = deduplicate_columns([desc[0] for desc in cursor.description])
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
                    context_mode=context_mode,
                    join_summary=join_summary,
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
                context_mode=context_mode,
                join_summary=join_summary,
                latency_ms=latency_ms,
                tokens_used=total_tokens,
                audit_id=audit.id,
            )
        finally:
            conn.close()
