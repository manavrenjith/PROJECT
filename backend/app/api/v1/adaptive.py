import logging
from datetime import date
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.adaptive import (
    AdaptiveConceptsResponse,
    AdaptiveFeaturesResponse,
    AdaptiveNextResponse,
    AdaptivePlanResponse,
    AdaptiveRecommendationsResponse,
    AdaptiveStudyPlanResponse,
    MasterySummaryResponse,
)
from app.services.adaptive_learning import (
    AdaptiveLearningService,
    get_adaptive_learning_service,
)
from app.services.adaptive_plan import (
    ADAPTIVE_PLAN_EXPERIMENT_NAME,
    SubjectNotFoundError,
    build_concepts_view,
    build_plan,
)
from app.services.experiments import get_effective_arm
from app.services.mastery_gamification import get_mastery_summary

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/adaptive", tags=["Adaptive Learning & Personalized Study Plan"])


@router.get(
    "/features",
    response_model=AdaptiveFeaturesResponse,
    status_code=status.HTTP_200_OK,
    summary="Get adaptive feature availability booleans",
    description="Authenticated read-only capability flags for adaptive plan, mastery gamification, hint tutor, and concept-targeted practice.",
)
async def get_adaptive_features(
    current_user: User = Depends(get_current_user),
) -> AdaptiveFeaturesResponse:
    """Return adaptive capability flags with zero side effects or DB writes."""
    settings = get_settings()
    return AdaptiveFeaturesResponse(
        adaptive_plan=bool(settings.ENABLE_ADAPTIVE_PLAN),
        mastery_gamification=bool(settings.ENABLE_MASTERY_GAMIFICATION),
        hint_tutor=bool(settings.ENABLE_HINT_TUTOR),
        concept_targeted_practice=bool(settings.ENABLE_CONCEPT_TARGETED_PRACTICE),
    )


@router.get(
    "/next",
    response_model=AdaptiveNextResponse,
    status_code=status.HTTP_200_OK,
    summary="Get personalized next learning recommendation",
    description="Deterministically computes the student's highest-priority next learning action based on weak topics, recent activity, and KTU curriculum.",
)
async def get_next_action(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    adaptive_service: AdaptiveLearningService = Depends(get_adaptive_learning_service),
) -> AdaptiveNextResponse:
    """Return the student's highest-priority recommended next learning action."""
    return await adaptive_service.get_next_recommendation(user=current_user, db=db)


@router.get(
    "/recommendations",
    response_model=AdaptiveRecommendationsResponse,
    status_code=status.HTTP_200_OK,
    summary="Get ordered personalized recommendations",
    description="Returns a prioritized, non-repeating list of study recommendations for the authenticated student.",
)
async def get_recommendations(
    limit: Optional[int] = Query(default=3, ge=1, le=10, description="Maximum number of recommendations to return"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    adaptive_service: AdaptiveLearningService = Depends(get_adaptive_learning_service),
) -> AdaptiveRecommendationsResponse:
    """Return a small ordered list of personalized recommendations."""
    return await adaptive_service.get_recommendations(user=current_user, db=db, limit=limit)


@router.get(
    "/study-plan",
    response_model=AdaptiveStudyPlanResponse,
    status_code=status.HTTP_200_OK,
    summary="Get personalized day-by-day study plan",
    description="Generates a deterministic study plan covering a short horizon (default 7 days) grounded in KTU curriculum and student history.",
)
async def get_study_plan(
    duration_days: Optional[int] = Query(default=7, ge=1, le=14, description="Horizon duration in days"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    adaptive_service: AdaptiveLearningService = Depends(get_adaptive_learning_service),
) -> AdaptiveStudyPlanResponse:
    """Return a lightweight personalized study plan for the authenticated student."""
    return await adaptive_service.get_study_plan(user=current_user, db=db, duration_days=duration_days)


@router.get(
    "/plan",
    response_model=AdaptivePlanResponse,
    status_code=status.HTTP_200_OK,
    summary="Get exam-aware adaptive study plan",
    description="Generates an explainable exam-aware study plan for a subject (gated by ENABLE_ADAPTIVE_PLAN).",
)
async def get_adaptive_plan(
    subject_id: uuid.UUID = Query(..., description="Target subject UUID"),
    minutes: Optional[float] = Query(
        default=None, gt=0, le=360, description="Study time budget in minutes"
    ),
    exam_date: Optional[date] = Query(
        default=None, description="Optional target exam date (YYYY-MM-DD)"
    ),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AdaptivePlanResponse:
    """Return an explainable exam-aware study plan (or 404 when ENABLE_ADAPTIVE_PLAN is False)."""
    settings = get_settings()
    if not settings.ENABLE_ADAPTIVE_PLAN:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Adaptive study plan is not enabled",
        )

    arm = await get_effective_arm(
        user_id=current_user.id,
        experiment=ADAPTIVE_PLAN_EXPERIMENT_NAME,
        db=db,
        settings=settings,
        default_arm="treatment",
    )

    try:
        return await build_plan(
            session=db,
            user_id=current_user.id,
            subject_id=subject_id,
            minutes=minutes,
            exam_date=exam_date,
            arm=arm,
            settings=settings,
            write_log=True,
        )
    except SubjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get(
    "/concepts",
    response_model=AdaptiveConceptsResponse,
    status_code=status.HTTP_200_OK,
    summary="Get per-concept mastery state and forgetting curves",
    description="Returns per-concept recall, exam probability, weight, review-due days, and forgetting curve (gated by ENABLE_ADAPTIVE_PLAN).",
)
async def get_adaptive_concepts(
    subject_id: uuid.UUID = Query(..., description="Target subject UUID"),
    exam_date: Optional[date] = Query(
        default=None, description="Optional target exam date (YYYY-MM-DD)"
    ),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AdaptiveConceptsResponse:
    """Return read-only per-concept state and forgetting curves (or 404 when ENABLE_ADAPTIVE_PLAN is False)."""
    settings = get_settings()
    if not settings.ENABLE_ADAPTIVE_PLAN:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Adaptive study plan is not enabled",
        )

    try:
        return await build_concepts_view(
            session=db,
            user_id=current_user.id,
            subject_id=subject_id,
            exam_date=exam_date,
            settings=settings,
        )
    except SubjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get(
    "/mastery",
    response_model=MasterySummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get mastery-based gamification summary",
    description="Returns projected exam score, reliability, review-day streak/freezes, mastered concepts count, calibration, and recent badges (gated by ENABLE_MASTERY_GAMIFICATION).",
)
async def get_adaptive_mastery(
    subject_id: uuid.UUID = Query(..., description="Target subject UUID"),
    exam_date: Optional[date] = Query(
        default=None, description="Optional target exam date (YYYY-MM-DD)"
    ),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MasterySummaryResponse:
    """Return mastery gamification summary (or 404 when ENABLE_MASTERY_GAMIFICATION is False)."""
    settings = get_settings()
    if not settings.ENABLE_MASTERY_GAMIFICATION:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Mastery gamification is not enabled",
        )

    try:
        return await get_mastery_summary(
            session=db,
            user_id=current_user.id,
            subject_id=subject_id,
            exam_date=exam_date,
            settings=settings,
        )
    except SubjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
