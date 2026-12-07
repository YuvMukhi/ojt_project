from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from app.doc_studio.pipeline import DocumentStudioPipeline

router = APIRouter(prefix="/api/studio", tags=["document-studio"])


@router.get("/jobs")
def list_jobs():
    return DocumentStudioPipeline().list_jobs()


@router.post("/run", status_code=status.HTTP_201_CREATED)
async def run_studio_workflow(
    workflow: str = Form(...),
    prompt: str = Form(default=""),
    primary_file: UploadFile | None = File(default=None),
    extra_files: list[UploadFile] | None = File(default=None),
):
    primary_tuple = None
    if primary_file is not None and primary_file.filename:
        primary_tuple = (primary_file.filename, await primary_file.read())

    extras: list[tuple[str, bytes]] = []
    for ef in extra_files or []:
        if ef.filename:
            extras.append((ef.filename, await ef.read()))

    try:
        return DocumentStudioPipeline().run_workflow(
            workflow=workflow,
            prompt=prompt.strip() or "Executive presentation",
            primary_file=primary_tuple,
            extra_files=extras,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc


@router.get("/jobs/{job_id}/download")
def download_job(job_id: str):
    job = DocumentStudioPipeline().get_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    p = Path(job["output_path"])
    if not p.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Generated file missing")
    media_type = (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        if p.suffix.lower() == ".pptx"
        else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    return FileResponse(path=str(p), media_type=media_type, filename=job["filename"])
