from sqlalchemy.orm import Session

from app.db.models import QueryAudit


class AuditService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def log_query(
        self,
        *,
        user_id: str,
        question: str,
        status: str,
        generated_sql: str | None = None,
        validated_sql: str | None = None,
        block_reason: str | None = None,
        row_count: int = 0,
        latency_ms: int = 0,
        tokens_used: int = 0,
        source: str = "business",
    ) -> QueryAudit:
        entry = QueryAudit(
            user_id=user_id,
            question=question,
            generated_sql=generated_sql,
            validated_sql=validated_sql,
            status=status,
            block_reason=block_reason,
            row_count=row_count,
            latency_ms=latency_ms,
            tokens_used=tokens_used,
            source=source,
        )
        self.db.add(entry)
        self.db.commit()
        self.db.refresh(entry)
        return entry
