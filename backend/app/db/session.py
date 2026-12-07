from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings


def _build_engine(url: str, *, is_readonly: bool = False) -> Engine:
    is_sqlite = url.startswith("sqlite")
    kwargs: dict = {
        "pool_pre_ping": True,
        "future": True,
    }
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
        kwargs["execution_options"] = {"schema_translate_map": {"app": None, "business": None}}
    else:
        kwargs["pool_size"] = 5
        kwargs["max_overflow"] = 10
        if is_readonly:
            settings = get_settings()
            kwargs["connect_args"] = {
                "options": f"-c default_transaction_read_only=on -c statement_timeout={settings.sql_statement_timeout_ms}"
            }
    return create_engine(url, **kwargs)


_settings = get_settings()
engine = _build_engine(_settings.database_url, is_readonly=False)
ro_engine = _build_engine(_settings.query_ro_database_url, is_readonly=True)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
ROSessionLocal = sessionmaker(bind=ro_engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_ro_db() -> Generator[Session, None, None]:
    db = ROSessionLocal()
    try:
        yield db
    finally:
        db.close()
