from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

RoleType = Literal["viewer", "analyst", "manager", "admin"]
DepartmentType = Literal["none", "talent", "finance", "all"]


class AccessProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    email: str
    name: str
    role: str
    level: int
    department: str
    region: str | None = None
    updated_by: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class MeResponse(BaseModel):
    user_id: str
    email: str
    name: str
    email_verified: bool
    access_profile: AccessProfileOut


class HealthResponse(BaseModel):
    status: str
    service: str
    database: str


# --- Chat ---


class ChartSpec(BaseModel):
    type: Literal["bar", "line", "pie", "area", "kpi"]
    title: str
    x_key: str | None = None
    y_keys: list[str] = Field(default_factory=list)
    data: list[dict[str, Any]] = Field(default_factory=list)


class ChatQueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = None
    file_ids: list[str] | None = None


class ChatQueryResponse(BaseModel):
    conversation_id: str
    message_id: str
    status: Literal["ok", "blocked", "error"]
    answer: str
    sql: str | None = None
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    chart_spec: ChartSpec | None = None
    block_reason: str | None = None
    source: Literal["business", "files"] = "business"
    context_mode: Literal["INDEPENDENT", "RELATED"] = "INDEPENDENT"
    join_summary: list[str] = Field(default_factory=list)
    latency_ms: int = 0


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    conversation_id: str
    role: str
    content: str
    sql_text: str | None = None
    result_json: dict[str, Any] | None = None
    chart_spec: dict[str, Any] | None = None
    status: str
    block_reason: str | None = None
    file_ids: list[str] | None = None
    created_at: datetime


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationDetailOut(ConversationOut):
    messages: list[MessageOut] = Field(default_factory=list)


# --- Files ---


class UploadedFileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    original_name: str
    table_name: str
    size_bytes: int
    profile_json: dict[str, Any]
    created_at: datetime
    expires_at: datetime


# --- Templates ---


class TemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    file_type: str
    analysis_json: dict[str, Any]
    uploaded_by: str
    created_at: datetime


# --- Reports ---


class ReportCreateRequest(BaseModel):
    template_id: str
    request: str = Field(min_length=3, max_length=4000)
    file_ids: list[str] | None = None


class ReportJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    template_id: str
    request_text: str
    file_ids: list[str] | None = None
    status: str
    progress: int
    lineage_json: dict[str, Any] | None = None
    warnings_json: list[str] | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime


# --- Admin ---


class AdminUserUpdate(BaseModel):
    role: RoleType | None = None
    level: int | None = Field(default=None, ge=1, le=3)
    department: DepartmentType | None = None
    region: str | None = None


class PolicyUpsert(BaseModel):
    id: str | None = None
    name: str
    role: RoleType
    level: int = Field(ge=1, le=3)
    department: DepartmentType
    allowed_tables: list[str] = Field(default_factory=list)
    allowed_columns: dict[str, list[str]] = Field(default_factory=dict)
    masked_columns: dict[str, dict[str, str]] = Field(default_factory=dict)
    row_filter_template: dict[str, str] = Field(default_factory=dict)
    max_rows: int = Field(default=500, ge=1, le=5000)
    is_active: bool = True


class PolicyOut(PolicyUpsert):
    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


class MetricUpsert(BaseModel):
    id: str | None = None
    name: str
    synonyms: list[str] = Field(default_factory=list)
    sql_expression: str
    description: str = ""
    table_hint: str | None = None


class MetricOut(MetricUpsert):
    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


class QueryAuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    question: str
    generated_sql: str | None = None
    validated_sql: str | None = None
    status: str
    block_reason: str | None = None
    row_count: int
    latency_ms: int
    tokens_used: int
    source: str
    created_at: datetime
