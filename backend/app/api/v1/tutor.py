from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.tutor import HintRequest, HintResponse
from app.services.hint_tutor import HintTutorService, get_hint_tutor_service

router = APIRouter(prefix="/tutor", tags=["Hint Tutor"])


@router.post(
    "/hint",
    response_model=HintResponse,
    status_code=status.HTTP_200_OK,
    summary="Request a grounded gradual hint (levels 1 to 4)",
    description=(
        "Returns a grounded hint at level 1 (nudge), 2 (principle with citation), "
        "3 (partial step), or 4 (full solution), gated by ENABLE_HINT_TUTOR."
    ),
)
async def request_hint(
    payload: HintRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    tutor_service: HintTutorService = Depends(get_hint_tutor_service),
) -> HintResponse:
    """Return a grounded hint for a question (or 404 when ENABLE_HINT_TUTOR is False)."""
    settings = get_settings()
    if not settings.ENABLE_HINT_TUTOR:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Hint tutor is not enabled",
        )

    return await tutor_service.get_hint(
        req=payload,
        user=current_user,
        db=db,
        settings=settings,
    )
