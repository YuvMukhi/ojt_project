from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from app.db.models import Conversation, Message, utcnow
from app.db.session import get_db, get_ro_db
from app.deps import AuthenticatedUser, enforce_chat_rate_limit, get_current_user
from app.schemas import (
    ChatQueryRequest,
    ChatQueryResponse,
    ConversationDetailOut,
    ConversationOut,
)
from app.services.nl2sql_service import NL2SQLService
from app.services.storage import StorageService, get_storage

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("/query", response_model=ChatQueryResponse)
def chat_query(
    body: ChatQueryRequest,
    user: AuthenticatedUser = Depends(enforce_chat_rate_limit),
    db: Session = Depends(get_db),
    ro_db: Session = Depends(get_ro_db),
    storage: StorageService = Depends(get_storage),
) -> ChatQueryResponse:
    conv: Conversation | None = None
    prior_messages = []
    if body.conversation_id:
        conv = db.scalar(
            select(Conversation)
            .options(selectinload(Conversation.messages))
            .where(
                Conversation.id == body.conversation_id,
                Conversation.user_id == user.user_id,
            )
        )
        if conv is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
        prior_messages = list(conv.messages)
    else:
        conv = Conversation(
            user_id=user.user_id,
            title=body.question[:80],
        )
        db.add(conv)
        db.flush()

    user_msg = Message(
        conversation_id=conv.id,
        role="user",
        content=body.question,
        file_ids=body.file_ids,
    )
    db.add(user_msg)
    db.commit()

    service = NL2SQLService(db=db, ro_db=ro_db, storage=storage)
    outcome = service.answer_question(
        profile=user.access_profile,
        question=body.question,
        file_ids=body.file_ids,
        conversation_messages=prior_messages,
    )

    result_payload = None
    if outcome.columns is not None and outcome.rows is not None:
        result_payload = {
            "columns": outcome.columns,
            "rows": outcome.rows[:200],
            "row_count": outcome.row_count,
        }

    assistant_msg = Message(
        conversation_id=conv.id,
        role="assistant",
        content=outcome.answer,
        sql_text=outcome.sql,
        result_json=result_payload,
        chart_spec=outcome.chart_spec.model_dump() if outcome.chart_spec else None,
        status=outcome.status,
        block_reason=outcome.block_reason,
        file_ids=body.file_ids,
    )
    conv.updated_at = utcnow()
    db.add(assistant_msg)
    db.commit()
    db.refresh(assistant_msg)

    return ChatQueryResponse(
        conversation_id=conv.id,
        message_id=assistant_msg.id,
        status=outcome.status,  # type: ignore[arg-type]
        answer=outcome.answer,
        sql=outcome.sql,
        columns=outcome.columns or [],
        rows=outcome.rows or [],
        row_count=outcome.row_count,
        chart_spec=outcome.chart_spec,
        block_reason=outcome.block_reason,
        source=outcome.source,  # type: ignore[arg-type]
        context_mode=outcome.context_mode,  # type: ignore[arg-type]
        join_summary=outcome.join_summary or [],
        latency_ms=outcome.latency_ms,
    )


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ConversationOut]:
    stmt = (
        select(Conversation)
        .where(Conversation.user_id == user.user_id)
        .order_by(desc(Conversation.updated_at))
        .limit(50)
    )
    convs = list(db.scalars(stmt))
    return [ConversationOut.model_validate(c) for c in convs]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailOut)
def get_conversation(
    conversation_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationDetailOut:
    stmt = (
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(Conversation.id == conversation_id, Conversation.user_id == user.user_id)
    )
    conv = db.scalar(stmt)
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    return ConversationDetailOut.model_validate(conv)
