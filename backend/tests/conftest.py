from __future__ import annotations

from pathlib import Path
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import Base
from app.db.session import get_db, get_ro_db
from app.deps import JWKSVerifier, get_jwt_verifier
from app.main import create_app
from app.services.rate_limiter import chat_rate_limiter, report_rate_limiter
from app.services.storage import LocalStorageService, get_storage
from scripts.seed_data import seed_business_data, seed_demo_users, seed_metrics, seed_policies


class LocalRSAJWKSVerifier(JWKSVerifier):
    """Test verifier backed by a real RSA keypair (tests full signature/exp/iss/aud checks)."""

    def __init__(self, issuer: str = "http://localhost:3000", audience: str = "http://localhost:3000") -> None:
        self.private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.public_key = self.private_key.public_key()
        self.issuer = issuer
        self.audience = audience
        self.kid = "test-key-1"

    def issue_token(self, claims: dict[str, Any], *, key=None) -> str:
        signing_key = key or self.private_key
        return jwt.encode(
            claims,
            signing_key,
            algorithm="RS256",
            headers={"kid": self.kid},
        )

    def verify_token(self, token: str) -> dict[str, Any]:
        from fastapi import HTTPException, status

        try:
            return jwt.decode(
                token,
                self.public_key,
                algorithms=["RS256"],
                issuer=self.issuer,
                audience=self.audience,
                options={"require": ["exp", "sub"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token has expired") from exc
        except jwt.InvalidIssuerError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token issuer") from exc
        except jwt.InvalidAudienceError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token audience") from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from exc

    def jwks_dict(self) -> dict[str, Any]:
        jwk = RSAAlgorithm.to_jwk(self.public_key, as_dict=True)
        jwk["kid"] = self.kid
        jwk["alg"] = "RS256"
        jwk["use"] = "sig"
        return {"keys": [jwk]}


@pytest.fixture()
def db_session(tmp_path: Path) -> Session:
    db_file = tmp_path / "test_insightforge.sqlite"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        execution_options={"schema_translate_map": {"app": None, "business": None}},
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = TestingSession()
    seed_business_data(session, employee_count=60)
    seed_policies(session)
    seed_metrics(session)
    seed_demo_users(session)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def rsa_verifier() -> LocalRSAJWKSVerifier:
    return LocalRSAJWKSVerifier()


@pytest.fixture()
def storage_service(tmp_path: Path) -> LocalStorageService:
    return LocalStorageService(root=tmp_path / "storage")


@pytest.fixture()
def client(
    db_session: Session,
    rsa_verifier: LocalRSAJWKSVerifier,
    storage_service: LocalStorageService,
    monkeypatch: pytest.MonkeyPatch,
) -> TestClient:
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "auth_disabled", False)
    chat_rate_limiter.reset()
    report_rate_limiter.reset()
    app = create_app()

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_ro_db] = _override_db
    app.dependency_overrides[get_jwt_verifier] = lambda: rsa_verifier
    app.dependency_overrides[get_storage] = lambda: storage_service

    return TestClient(app)


def make_auth_header(
    verifier: LocalRSAJWKSVerifier,
    *,
    sub: str = "demo-admin",
    email: str = "admin@insightforge.local",
    name: str = "Admin User",
    email_verified: bool = True,
    exp_offset: int = 3600,
    iss: str = "http://localhost:3000",
    aud: str = "http://localhost:3000",
) -> dict[str, str]:
    import time

    token = verifier.issue_token(
        {
            "sub": sub,
            "email": email,
            "name": name,
            "emailVerified": email_verified,
            "iss": iss,
            "aud": aud,
            "iat": int(time.time()),
            "exp": int(time.time()) + exp_offset,
        }
    )
    return {"Authorization": f"Bearer {token}"}
