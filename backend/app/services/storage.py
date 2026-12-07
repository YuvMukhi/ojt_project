from abc import ABC, abstractmethod
from pathlib import Path

from app.config import get_settings


class StorageService(ABC):
    """Abstract storage interface (local disk today, swappable to S3/Azure Blob later)."""

    @abstractmethod
    def save_bytes(self, relative_path: str, content: bytes) -> str:
        """Persist bytes at relative_path and return the stored key/path."""

    @abstractmethod
    def read_bytes(self, relative_path: str) -> bytes:
        """Read bytes from relative_path."""

    @abstractmethod
    def delete(self, relative_path: str) -> None:
        """Delete file at relative_path if it exists."""

    @abstractmethod
    def resolve_local_path(self, relative_path: str) -> Path:
        """Return a local filesystem path for libraries requiring a file path."""

    @abstractmethod
    def exists(self, relative_path: str) -> bool:
        """Check whether relative_path exists."""


class LocalStorageService(StorageService):
    def __init__(self, root: str | Path | None = None) -> None:
        base = Path(root) if root is not None else Path(get_settings().storage_root)
        self.root = base.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, relative_path: str) -> Path:
        cleaned = relative_path.lstrip("/\\")
        target = (self.root / cleaned).resolve()
        if self.root not in target.parents and target != self.root:
            raise ValueError("Path traversal detected in storage path")
        return target

    def save_bytes(self, relative_path: str, content: bytes) -> str:
        target = self._safe_path(relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return relative_path.replace("\\", "/")

    def read_bytes(self, relative_path: str) -> bytes:
        target = self._safe_path(relative_path)
        return target.read_bytes()

    def delete(self, relative_path: str) -> None:
        target = self._safe_path(relative_path)
        if target.exists():
            target.unlink()

    def resolve_local_path(self, relative_path: str) -> Path:
        return self._safe_path(relative_path)

    def exists(self, relative_path: str) -> bool:
        return self._safe_path(relative_path).exists()


def get_storage() -> StorageService:
    return LocalStorageService()
