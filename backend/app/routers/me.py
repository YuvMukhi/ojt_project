from fastapi import APIRouter, Depends

from app.deps import AuthenticatedUser, get_current_user
from app.schemas import AccessProfileOut, MeResponse

router = APIRouter(prefix="/api", tags=["auth"])


@router.get("/me", response_model=MeResponse)
def get_me(user: AuthenticatedUser = Depends(get_current_user)) -> MeResponse:
    return MeResponse(
        user_id=user.user_id,
        email=user.email,
        name=user.name,
        email_verified=user.email_verified,
        access_profile=AccessProfileOut.model_validate(user.access_profile),
    )
