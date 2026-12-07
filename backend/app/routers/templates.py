from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.agents.template_analyst import analyze_template
from app.db.models import Template
from app.db.session import get_db
from app.deps import AuthenticatedUser, get_current_user, require_roles
from app.schemas import TemplateOut
from app.services.storage import StorageService, get_storage

router = APIRouter(prefix="/api/templates", tags=["templates"])
manager_or_admin = require_roles("manager", "admin")


@router.get("", response_model=list[TemplateOut])
def list_templates(
    _: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TemplateOut]:
    items = list(db.scalars(select(Template).order_by(desc(Template.created_at))))
    return [TemplateOut.model_validate(t) for t in items]


@router.post("", response_model=TemplateOut, status_code=status.HTTP_201_CREATED)
async def upload_template(
    file: UploadFile = File(...),
    name: str | None = Form(default=None),
    user: AuthenticatedUser = Depends(manager_or_admin),
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> TemplateOut:
    original = file.filename or "template.pptx"
    ext = Path(original).suffix.lower()
    if ext not in (".pptx", ".docx"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only .pptx and .docx templates are supported.",
        )

    content = await file.read()
    if not content or len(content) > 20 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Template file must be non-empty and under 20 MB.",
        )

    tpl_id = str(uuid4())
    rel_path = f"templates/{tpl_id}{ext}"
    stored = storage.save_bytes(rel_path, content)
    local_path = storage.resolve_local_path(stored)

    try:
        analysis = analyze_template(local_path, ext.lstrip("."))
    except Exception as exc:
        storage.delete(stored)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to parse template: {exc}",
        ) from exc

    record = Template(
        id=tpl_id,
        name=(name or Path(original).stem)[:255],
        file_type=ext.lstrip("."),
        storage_path=stored,
        analysis_json=analysis,
        uploaded_by=user.user_id,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return TemplateOut.model_validate(record)
