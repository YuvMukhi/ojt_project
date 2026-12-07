from fastapi import APIRouter, Depends, File, UploadFile, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.deps import AuthenticatedUser, get_current_user
from app.schemas import UploadedFileOut
from app.services.file_service import FileService
from app.services.storage import StorageService, get_storage

router = APIRouter(prefix="/api/files", tags=["files"])


@router.post("", response_model=UploadedFileOut, status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: UploadFile = File(...),
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> UploadedFileOut:
    content = await file.read()
    service = FileService(db, storage)
    record = service.upload_file(
        user_id=user.user_id,
        filename=file.filename or "upload.csv",
        content=content,
    )
    return UploadedFileOut.model_validate(record)


@router.get("", response_model=list[UploadedFileOut])
def list_files(
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> list[UploadedFileOut]:
    service = FileService(db, storage)
    return [UploadedFileOut.model_validate(f) for f in service.list_user_files(user.user_id)]


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_file(
    file_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> None:
    service = FileService(db, storage)
    service.delete_file(user.user_id, file_id)
