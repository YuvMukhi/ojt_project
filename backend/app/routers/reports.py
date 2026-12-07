from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.db.models import ReportJob, Template
from app.db.session import get_db
from app.deps import AuthenticatedUser, enforce_report_rate_limit, get_current_user
from app.schemas import ReportCreateRequest, ReportJobOut
from app.services.report_service import execute_report_job
from app.services.storage import StorageService, get_storage

router = APIRouter(prefix="/api/reports", tags=["reports"])


@router.get("", response_model=list[ReportJobOut])
def list_reports(
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ReportJobOut]:
    stmt = (
        select(ReportJob)
        .where(ReportJob.user_id == user.user_id)
        .order_by(desc(ReportJob.created_at))
        .limit(50)
    )
    jobs = list(db.scalars(stmt))
    return [ReportJobOut.model_validate(j) for j in jobs]


@router.post("", response_model=ReportJobOut, status_code=status.HTTP_202_ACCEPTED)
def create_report(
    body: ReportCreateRequest,
    background_tasks: BackgroundTasks,
    user: AuthenticatedUser = Depends(enforce_report_rate_limit),
    db: Session = Depends(get_db),
) -> ReportJobOut:
    template = db.get(Template, body.template_id)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found.")

    job = ReportJob(
        user_id=user.user_id,
        template_id=body.template_id,
        request_text=body.request,
        file_ids=body.file_ids,
        status="queued",
        progress=0,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    background_tasks.add_task(execute_report_job, job.id)
    return ReportJobOut.model_validate(job)


@router.get("/{job_id}", response_model=ReportJobOut)
def get_report(
    job_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReportJobOut:
    job = db.scalar(
        select(ReportJob).where(ReportJob.id == job_id, ReportJob.user_id == user.user_id)
    )
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report job not found.")
    return ReportJobOut.model_validate(job)


@router.get("/{job_id}/download")
def download_report(
    job_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> FileResponse:
    job = db.scalar(
        select(ReportJob).where(ReportJob.id == job_id, ReportJob.user_id == user.user_id)
    )
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report job not found.")
    if job.status != "done" or not job.output_path:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Report is not ready for download (status={job.status}).",
        )
    local_path = storage.resolve_local_path(job.output_path)
    if not local_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report output file missing.")

    media_type = (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        if local_path.suffix.lower() == ".pptx"
        else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    return FileResponse(
        path=str(local_path),
        media_type=media_type,
        filename=f"insightforge-report-{job.id[:8]}{local_path.suffix}",
    )
