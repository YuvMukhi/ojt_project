from fastapi import APIRouter, File, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from app.chat_with_data.context_manager import context_manager
from app.chat_with_data.engine import DataWorkspaceEngine

router = APIRouter(prefix="/api/data", tags=["chat-with-data"])


class DataQueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    session_id: str = Field(default="default")
    file_ids: list[str] | None = None


@router.get("/files")
def list_files():
    return DataWorkspaceEngine().list_files()


@router.post("/files", status_code=status.HTTP_201_CREATED)
async def upload_file(file: UploadFile = File(...)):
    content = await file.read()
    try:
        return DataWorkspaceEngine().upload_file(file.filename or "dataset.csv", content)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Failed to parse file: {exc}") from exc


@router.delete("/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_file(file_id: str):
    DataWorkspaceEngine().delete_file(file_id)


@router.post("/query")
def query_data(body: DataQueryRequest):
    return DataWorkspaceEngine().query(
        question=body.question,
        session_id=body.session_id,
        file_ids=body.file_ids,
    )


@router.post("/sessions/{session_id}/reset", status_code=status.HTTP_204_NO_CONTENT)
def reset_session(session_id: str):
    context_manager.clear_session(session_id)
