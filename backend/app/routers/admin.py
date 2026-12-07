from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.db.models import MetricDefinition, Policy, QueryAudit, UserAccess
from app.db.session import get_db
from app.deps import AuthenticatedUser, require_roles
from app.schemas import (
    AccessProfileOut,
    AdminUserUpdate,
    MetricOut,
    MetricUpsert,
    PolicyOut,
    PolicyUpsert,
    QueryAuditOut,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])
admin_only = require_roles("admin")


@router.get("/users", response_model=list[AccessProfileOut])
def list_users(
    _: AuthenticatedUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> list[AccessProfileOut]:
    users = list(db.scalars(select(UserAccess).order_by(desc(UserAccess.created_at))))
    return [AccessProfileOut.model_validate(u) for u in users]


@router.patch("/users/{user_id}", response_model=AccessProfileOut)
def update_user_access(
    user_id: str,
    body: AdminUserUpdate,
    admin: AuthenticatedUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> AccessProfileOut:
    profile = db.get(UserAccess, user_id)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if body.role is not None:
        profile.role = body.role
    if body.level is not None:
        profile.level = body.level
    if body.department is not None:
        profile.department = body.department
    if body.region is not None:
        profile.region = body.region or None
    profile.updated_by = admin.user_id

    db.commit()
    db.refresh(profile)
    return AccessProfileOut.model_validate(profile)


@router.get("/policies", response_model=list[PolicyOut])
def list_policies(
    _: AuthenticatedUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> list[PolicyOut]:
    policies = list(db.scalars(select(Policy).order_by(Policy.role, Policy.level, Policy.name)))
    return [PolicyOut.model_validate(p) for p in policies]


@router.put("/policies", response_model=PolicyOut)
def upsert_policy(
    body: PolicyUpsert,
    _: AuthenticatedUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> PolicyOut:
    policy = db.get(Policy, body.id) if body.id else None
    if policy is None:
        policy = db.scalar(select(Policy).where(Policy.name == body.name))

    if policy is None:
        policy = Policy(
            name=body.name,
            role=body.role,
            level=body.level,
            department=body.department,
            allowed_tables=body.allowed_tables,
            allowed_columns=body.allowed_columns,
            masked_columns=body.masked_columns,
            row_filter_template=body.row_filter_template,
            max_rows=body.max_rows,
            is_active=body.is_active,
        )
        db.add(policy)
    else:
        policy.name = body.name
        policy.role = body.role
        policy.level = body.level
        policy.department = body.department
        policy.allowed_tables = body.allowed_tables
        policy.allowed_columns = body.allowed_columns
        policy.masked_columns = body.masked_columns
        policy.row_filter_template = body.row_filter_template
        policy.max_rows = body.max_rows
        policy.is_active = body.is_active

    db.commit()
    db.refresh(policy)
    return PolicyOut.model_validate(policy)


@router.get("/metrics", response_model=list[MetricOut])
def list_metrics(
    _: AuthenticatedUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> list[MetricOut]:
    metrics = list(db.scalars(select(MetricDefinition).order_by(MetricDefinition.name)))
    return [MetricOut.model_validate(m) for m in metrics]


@router.put("/metrics", response_model=MetricOut)
def upsert_metric(
    body: MetricUpsert,
    _: AuthenticatedUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> MetricOut:
    metric = db.get(MetricDefinition, body.id) if body.id else None
    if metric is None:
        metric = db.scalar(select(MetricDefinition).where(MetricDefinition.name == body.name))

    if metric is None:
        metric = MetricDefinition(
            name=body.name,
            synonyms=body.synonyms,
            sql_expression=body.sql_expression,
            description=body.description,
            table_hint=body.table_hint,
        )
        db.add(metric)
    else:
        metric.name = body.name
        metric.synonyms = body.synonyms
        metric.sql_expression = body.sql_expression
        metric.description = body.description
        metric.table_hint = body.table_hint

    db.commit()
    db.refresh(metric)
    return MetricOut.model_validate(metric)


@router.get("/audit", response_model=list[QueryAuditOut])
def list_audit_logs(
    status_filter: str | None = Query(default=None, alias="status"),
    user_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _: AuthenticatedUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> list[QueryAuditOut]:
    stmt = select(QueryAudit).order_by(desc(QueryAudit.created_at)).limit(limit)
    if status_filter:
        stmt = stmt.where(QueryAudit.status == status_filter)
    if user_id:
        stmt = stmt.where(QueryAudit.user_id == user_id)
    rows = list(db.scalars(stmt))
    return [QueryAuditOut.model_validate(r) for r in rows]
