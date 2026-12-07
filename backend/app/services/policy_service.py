from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import MetricDefinition, Policy, UserAccess

# Authoritative column metadata for schema "business" (used ONLY for describing allowed columns to LLM)
BUSINESS_TABLE_DESCRIPTIONS: dict[str, dict[str, str]] = {
    "departments": {
        "id": "integer PK",
        "code": "text (talent, finance, engineering, sales, operations)",
        "name": "text department name",
        "head_name": "text department head",
        "cost_center": "text cost center code",
    },
    "job_levels": {
        "id": "integer PK",
        "level_code": "text (L1..L6)",
        "title": "text level title",
        "min_salary": "numeric",
        "max_salary": "numeric",
    },
    "employees": {
        "id": "integer PK",
        "employee_code": "text unique code",
        "full_name": "text employee name",
        "email": "text work email",
        "department_id": "integer FK -> departments.id",
        "department_code": "text (talent, finance, engineering, sales, operations)",
        "job_level_id": "integer FK -> job_levels.id",
        "job_role": "text role title",
        "region": "text (North America, Europe, APAC, LATAM)",
        "gender": "text",
        "age": "integer",
        "hire_date": "date",
        "status": "text ('active' or 'resigned')",
        "salary": "numeric annual salary in USD",
        "performance_rating": "integer 1..5",
        "job_satisfaction": "integer 1..4",
        "overtime": "boolean",
        "years_at_company": "float",
    },
    "resignations": {
        "id": "integer PK",
        "employee_id": "integer FK -> employees.id",
        "department_code": "text",
        "region": "text",
        "resignation_date": "date",
        "reason": "text exit reason",
        "voluntary": "boolean",
        "exit_interview_score": "integer 1..5",
    },
    "budgets": {
        "id": "integer PK",
        "fiscal_year": "integer (e.g. 2024, 2025, 2026)",
        "quarter": "integer 1..4",
        "department_code": "text",
        "region": "text",
        "category": "text (Payroll, Cloud, Software, Marketing, Travel, Recruiting, Facilities)",
        "allocated_amount": "numeric USD",
        "actual_amount": "numeric USD",
    },
    "expenses": {
        "id": "integer PK",
        "expense_date": "date",
        "fiscal_month": "text YYYY-MM",
        "department_code": "text",
        "region": "text",
        "category": "text",
        "vendor": "text",
        "amount": "numeric USD",
        "status": "text ('approved', 'pending', 'rejected')",
    },
    "invoices": {
        "id": "integer PK",
        "invoice_number": "text",
        "invoice_date": "date",
        "due_date": "date",
        "department_code": "text",
        "region": "text",
        "vendor": "text",
        "amount": "numeric USD",
        "status": "text ('paid', 'unpaid', 'overdue')",
    },
}


@dataclass
class EffectivePolicy:
    user_id: str
    role: str
    level: int
    department: str
    region: str | None
    allowed_tables: set[str] = field(default_factory=set)
    allowed_columns: dict[str, set[str]] = field(default_factory=dict)
    masked_columns: dict[str, dict[str, str]] = field(default_factory=dict)
    row_filters: dict[str, str] = field(default_factory=dict)
    max_rows: int = 500
    matched_policy_names: list[str] = field(default_factory=list)

    @property
    def has_business_access(self) -> bool:
        return len(self.allowed_tables) > 0


def _safe_sql_literal(value: str) -> str:
    return value.replace("'", "''")


def _render_row_filter(template: str, profile: UserAccess) -> str | None:
    if not template:
        return None
    if "{region}" in template and not profile.region:
        return None
    if "{department}" in template and profile.department in ("all", "none", ""):
        return None
    rendered = template.format(
        department=_safe_sql_literal(profile.department),
        region=_safe_sql_literal(profile.region or ""),
        user_id=_safe_sql_literal(profile.user_id),
    )
    return rendered


class PolicyService:
    """Resolves database-stored RBAC/ABAC policies and builds the allowed schema for the LLM."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_effective_policy(self, profile: UserAccess) -> EffectivePolicy:
        settings = get_settings()
        eff = EffectivePolicy(
            user_id=profile.user_id,
            role=profile.role,
            level=profile.level,
            department=profile.department,
            region=profile.region,
            max_rows=settings.sql_max_rows,
        )

        # Viewer with department='none' explicitly has no business data access
        if profile.role == "viewer" and profile.department == "none":
            return eff

        stmt = select(Policy).where(Policy.is_active.is_(True), Policy.role == profile.role)
        candidates = list(self.db.scalars(stmt))

        matched: list[Policy] = []
        for pol in candidates:
            level_ok = pol.level == profile.level
            dept_ok = (
                pol.department == profile.department
                or pol.department == "all"
                or (profile.department == "all" and pol.department == "all")
            )
            if level_ok and dept_ok:
                matched.append(pol)

        # Fallback: match role + department if exact level didn't match, picking most restrictive level >= profile.level
        if not matched:
            for pol in candidates:
                dept_ok = pol.department == profile.department or pol.department == "all"
                if pol.level >= profile.level and dept_ok:
                    matched.append(pol)

        if not matched:
            return eff

        min_max_rows = settings.sql_max_rows
        for pol in matched:
            eff.matched_policy_names.append(pol.name)
            min_max_rows = min(min_max_rows, pol.max_rows or settings.sql_max_rows)

            for tbl in pol.allowed_tables or []:
                t = tbl.lower()
                eff.allowed_tables.add(t)
                eff.allowed_columns.setdefault(t, set())

            for tbl, cols in (pol.allowed_columns or {}).items():
                t = tbl.lower()
                if t in eff.allowed_tables:
                    eff.allowed_columns.setdefault(t, set()).update(c.lower() for c in cols)

            for tbl, mask_map in (pol.masked_columns or {}).items():
                t = tbl.lower()
                if t in eff.allowed_tables:
                    eff.masked_columns.setdefault(t, {}).update(
                        {col.lower(): expr for col, expr in mask_map.items()}
                    )

            for tbl, tmpl in (pol.row_filter_template or {}).items():
                t = tbl.lower()
                if t in eff.allowed_tables:
                    rendered = _render_row_filter(tmpl, profile)
                    if rendered:
                        if t in eff.row_filters and rendered not in eff.row_filters[t]:
                            eff.row_filters[t] = f"({eff.row_filters[t]}) AND ({rendered})"
                        else:
                            eff.row_filters[t] = rendered

        eff.max_rows = min_max_rows
        return eff

    def get_matching_metrics(self, question: str, allowed_tables: set[str]) -> list[MetricDefinition]:
        q_lower = question.lower()
        all_metrics = list(self.db.scalars(select(MetricDefinition)))
        matched: list[MetricDefinition] = []
        for m in all_metrics:
            if m.table_hint and m.table_hint.lower() not in allowed_tables:
                continue
            terms = [m.name.lower()] + [str(s).lower() for s in (m.synonyms or [])]
            if any(term in q_lower for term in terms if term):
                matched.append(m)
        if not matched:
            # Include up to 5 metrics relevant to the allowed tables for helpful context
            for m in all_metrics:
                if not m.table_hint or m.table_hint.lower() in allowed_tables:
                    matched.append(m)
                if len(matched) >= 5:
                    break
        return matched

    def build_allowed_schema_prompt(
        self,
        policy: EffectivePolicy,
        question: str,
        dialect: str = "postgresql",
    ) -> dict[str, Any]:
        """Return ONLY permitted tables/columns and matching metric definitions."""
        schema_lines: list[str] = []
        prefix = "business." if dialect == "postgresql" else ""
        for tbl in sorted(policy.allowed_tables):
            cols = sorted(policy.allowed_columns.get(tbl, set()))
            col_meta = BUSINESS_TABLE_DESCRIPTIONS.get(tbl, {})
            masked = policy.masked_columns.get(tbl, {})
            col_descs = []
            for c in cols:
                desc = col_meta.get(c, "")
                if c in masked:
                    desc = f"{desc} [MASKED for your access level]".strip()
                col_descs.append(f"  - {c}: {desc}" if desc else f"  - {c}")
            schema_lines.append(f"Table {prefix}{tbl}:\n" + "\n".join(col_descs))

        metrics = self.get_matching_metrics(question, policy.allowed_tables)
        metric_lines = [
            f"- {m.name} (synonyms: {', '.join(m.synonyms or [])}): {m.description} | SQL: {m.sql_expression}"
            for m in metrics
        ]

        return {
            "schema_text": "\n\n".join(schema_lines),
            "metrics_text": "\n".join(metric_lines) if metric_lines else "None",
            "allowed_tables": sorted(policy.allowed_tables),
            "max_rows": policy.max_rows,
        }
