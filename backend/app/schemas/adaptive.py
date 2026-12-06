import uuid
from datetime import date, datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class AdaptiveSubjectInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: Optional[uuid.UUID] = None
    code: str
    name: str


class AdaptiveRecommendation(BaseModel):
    """Structured deterministic recommendation produced by the Adaptive Learning Engine."""

    model_config = ConfigDict(from_attributes=True)

    recommendation_type: str = Field(
        ...,
        description="Type of recommendation: REVIEW_WEAK_TOPIC, REINFORCE_RECENT_TOPIC, START_NEW_SUBJECT, REVIEW_OLD_TOPIC, PRACTICE_TOPIC",
    )
    priority: str = Field(
        ...,
        description="Priority level: HIGH, MEDIUM, LOW",
    )
    subject_id: Optional[uuid.UUID] = None
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    subject: Optional[AdaptiveSubjectInfo] = None
    module: Optional[str] = None
    topic: Optional[str] = None
    reason: str
    suggested_activity: str = Field(
        ...,
        description="Suggested activity: QUIZ, REVIEW, RECALL, EXPLAIN, APPLICATION",
    )
    estimated_minutes: int = 15
    source: str = Field(
        ...,
        description="Underlying source: QUIZ_PERFORMANCE, RECENT_LEARNING, CURRICULUM_SYLLABUS, HISTORICAL_ACTIVITY",
    )
    generated_from: Optional[str] = None


class AdaptiveNextResponse(BaseModel):
    """Student's highest-priority recommended next learning action."""

    model_config = ConfigDict(from_attributes=True)

    has_recommendation: bool = True
    recommendation_type: Optional[str] = None
    priority: Optional[str] = None
    subject_id: Optional[uuid.UUID] = None
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    subject: Optional[AdaptiveSubjectInfo] = None
    module: Optional[str] = None
    topic: Optional[str] = None
    reason: Optional[str] = None
    suggested_activity: Optional[str] = None
    estimated_minutes: int = 15
    source: Optional[str] = None
    generated_from: Optional[str] = None
    message: Optional[str] = None


class AdaptiveRecommendationsResponse(BaseModel):
    """Ordered list of personalized recommendations."""

    items: List[AdaptiveRecommendation]
    total: int


class AdaptiveStudyPlanDay(BaseModel):
    """Single-day recommendation in a multi-day personalized study plan."""

    day: int
    subject_code: str
    subject_name: Optional[str] = None
    module: Optional[str] = None
    topic: str
    activity: str
    estimated_minutes: int = 15
    reason: Optional[str] = None


class AdaptiveStudyPlanResponse(BaseModel):
    """Personalized day-by-day study plan covering a short horizon."""

    duration_days: int
    days: List[AdaptiveStudyPlanDay]


class AdaptivePlanItemResponse(BaseModel):
    """Single item in an exam-aware adaptive study plan (or wrapped fallback item)."""

    concept_id: Optional[uuid.UUID] = None
    concept_key: Optional[str] = None
    display_name: str
    module: Optional[str] = None
    activity_name: str
    minutes: float
    expected_marks_gained: float = 0.0
    p_exam_before: Optional[float] = None
    p_exam_after: Optional[float] = None
    predicted_recall_now: Optional[float] = None
    days_since_last_practice: Optional[float] = None
    weight: float = 0.0
    evidence_count: int = 0
    weight_papers_count: int = 0
    weight_items_count: int = 0
    reason: str


class AdaptivePlanResponse(BaseModel):
    """Explainable exam-aware adaptive study plan response (behind ENABLE_ADAPTIVE_PLAN)."""

    subject_id: uuid.UUID
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    minutes_budget: float
    minutes_used: float
    total_expected_marks_gained: float
    exam_date: Optional[date] = None
    assumed_exam_date: bool
    weights_confidence: str
    weights_papers_count: int = 0
    weights_tagged_items_count: int = 0
    student_events_count: int = 0
    reliability: str
    fallback_used: bool
    arm: str
    policy_name: str
    parameters_version: str
    reason: Optional[str] = None
    items: List[AdaptivePlanItemResponse]


class MasteryModuleBreakdownResponse(BaseModel):
    """Per-module projected exam score breakdown."""

    module: str
    projected_marks: float
    available_marks: float
    share: float
    concept_count: int


class MasteryStreakResponse(BaseModel):
    """Review-day streak and freeze counts."""

    current_streak: int = 0
    freezes_available: int = 0
    freezes_earned: int = 0
    freezes_used: int = 0
    total_review_days: int = 0


class MasteryBadgeResponse(BaseModel):
    """Unlocked mastery badge summary."""

    id: str
    name: str
    description: str
    rarity: str
    unlocked_at: datetime


class MasteryCalibrationResponse(BaseModel):
    """Brier-based confidence calibration summary over recent rated answers."""

    score: float
    rated_count: int
    window_size: int
    is_calibrated: bool


class MasterySummaryResponse(BaseModel):
    """Mastery-based gamification summary for a student and subject (behind ENABLE_MASTERY_GAMIFICATION)."""

    subject_id: uuid.UUID
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    exam_date: date
    assumed_exam_date: bool
    reliability: str
    weights_confidence: str
    student_events_count: int = 0
    min_events_required: int = 20
    projected_score: Optional[float] = None
    available_marks: Optional[float] = None
    projected_share: Optional[float] = None
    per_module: List[MasteryModuleBreakdownResponse] = Field(default_factory=list)
    uncertainty_note: str
    streak: MasteryStreakResponse
    mastered_concepts_count: int = 0
    mastery_xp_total: int = 0
    mastery_xp_today: int = 0
    daily_xp_cap: int = 100
    recent_badges: List[MasteryBadgeResponse] = Field(default_factory=list)
    calibration: Optional[MasteryCalibrationResponse] = None
    rated_answers_count: int = 0
    calibration_min_rated: int = 20


class ForgettingCurvePoint(BaseModel):
    """Single day-offset recall point assuming no further practice."""

    day_offset: int
    recall: float


class ConceptViewItemResponse(BaseModel):
    """Per-concept learner state, exam weight, forgetting curve, and review due days."""

    concept_id: Optional[uuid.UUID] = None
    concept_key: str
    display_name: str
    module: Optional[str] = None
    weight: float = 0.0
    evidence_count: int = 0
    last_practiced_at: Optional[datetime] = None
    predicted_recall_now: float
    p_exam: float
    has_history: bool
    forgetting_curve: List[ForgettingCurvePoint] = Field(default_factory=list)
    review_due_in_days: Optional[float] = None


class AdaptiveConceptsResponse(BaseModel):
    """Per-concept mastery and forgetting-curve view (behind ENABLE_ADAPTIVE_PLAN)."""

    subject_id: uuid.UUID
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    exam_date: date
    assumed_exam_date: bool
    horizon_days: int
    review_threshold: float = 0.8
    reliability: str
    weights_confidence: str
    weights_papers_count: int = 0
    weights_tagged_items_count: int = 0
    student_events_count: int = 0
    concepts: List[ConceptViewItemResponse] = Field(default_factory=list)


class AdaptiveFeaturesResponse(BaseModel):
    """Capabilities booleans for optional adaptive features (always 200, no DB writes)."""

    adaptive_plan: bool = False
    mastery_gamification: bool = False
    hint_tutor: bool = False
    concept_targeted_practice: bool = False
