from dataclasses import dataclass
from typing import Any

import jwt
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import UserAccess
from app.db.session import get_db
from app.services.rate_limiter import chat_rate_limiter, report_rate_limiter

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class AuthenticatedUser:
    user_id: str
    email: str
    name: str
    email_verified: bool
    access_profile: UserAccess


class JWKSVerifier:
    """Verifies Better Auth RS256/EdDSA/ES256 JWTs using the JWKS endpoint."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._jwks_client: PyJWKClient | None = None

    def _get_client(self) -> PyJWKClient:
        if self._jwks_client is None:
            self._jwks_client = PyJWKClient(
                self._settings.jwks_url,
                cache_jwk_set=True,
                lifespan=self._settings.jwks_cache_ttl_seconds,
            )
        return self._jwks_client

    def verify_token(self, token: str) -> dict[str, Any]:
        try:
            signing_key = self._get_client().get_signing_key_from_jwt(token)
            header = jwt.get_unverified_header(token)
            alg = header.get("alg", "RS256")
            if alg not in ("RS256", "ES256", "EdDSA", "PS256"):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=f"Unsupported JWT algorithm: {alg}",
                )
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=[alg],
                issuer=self._settings.jwt_issuer,
                audience=self._settings.jwt_audience,
                options={"require": ["exp", "sub"]},
            )
            return payload
        except HTTPException:
            raise
        except jwt.ExpiredSignatureError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token has expired",
            ) from exc
        except jwt.InvalidIssuerError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token issuer",
            ) from exc
        except jwt.InvalidAudienceError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token audience",
            ) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or unverifiable authentication token",
            ) from exc


_default_verifier: JWKSVerifier | None = None


def get_jwt_verifier() -> JWKSVerifier:
    global _default_verifier
    if _default_verifier is None:
        _default_verifier = JWKSVerifier()
    return _default_verifier


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    x_demo_user: str | None = Header(default=None, alias="X-Demo-User"),
    db: Session = Depends(get_db),
    verifier: JWKSVerifier = Depends(get_jwt_verifier),
) -> AuthenticatedUser:
    settings = get_settings()

    if settings.auth_disabled and credentials is None:
        user_id = (x_demo_user or "demo-admin").strip() or "demo-admin"
        profile = db.get(UserAccess, user_id)
        if profile is None:
            profile = UserAccess(
                user_id=user_id,
                email=f"{user_id}@insightforge.local",
                name="InsightForge Admin",
                role="admin",
                level=1,
                department="all",
                updated_by="open_access",
            )
            db.add(profile)
            db.commit()
            db.refresh(profile)
        return AuthenticatedUser(
            user_id=profile.user_id,
            email=profile.email,
            name=profile.name or "InsightForge Admin",
            email_verified=True,
            access_profile=profile,
        )

    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token",
        )

    payload = verifier.verify_token(credentials.credentials)

    user_id = str(payload.get("sub") or payload.get("id") or "")
    email = str(payload.get("email") or "").strip().lower()
    name = str(payload.get("name") or email.split("@")[0] or "User")
    email_verified = bool(payload.get("emailVerified", payload.get("email_verified", False)))

    if not user_id or not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing required user claims",
        )

    if not email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email address must be verified before accessing InsightForge",
        )

    settings = get_settings()
    if settings.allowed_domain_list:
        domain = email.split("@")[-1].lower()
        if domain not in settings.allowed_domain_list:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your email domain is not authorized for this workspace",
            )

    profile = db.get(UserAccess, user_id)
    if profile is None:
        # New users always start with least-privilege profile:
        # role=viewer, level=3, department=none (file-upload analysis only)
        profile = UserAccess(
            user_id=user_id,
            email=email,
            name=name,
            role="viewer",
            level=3,
            department="none",
        )
        db.add(profile)
        db.commit()
        db.refresh(profile)
    else:
        changed = False
        if email and profile.email != email:
            profile.email = email
            changed = True
        if name and profile.name != name:
            profile.name = name
            changed = True
        if changed:
            db.commit()
            db.refresh(profile)

    return AuthenticatedUser(
        user_id=user_id,
        email=email,
        name=name,
        email_verified=email_verified,
        access_profile=profile,
    )


def require_roles(*allowed_roles: str):
    def _dep(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if user.access_profile.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires one of roles: {', '.join(allowed_roles)}",
            )
        return user

    return _dep


def enforce_chat_rate_limit(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if not chat_rate_limiter.allow(user.user_id):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Chat rate limit exceeded. Please wait a moment and try again.",
        )
    return user


def enforce_report_rate_limit(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if not report_rate_limiter.allow(user.user_id):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Report generation rate limit exceeded. Please wait a moment and try again.",
        )
    return user
