import uuid
from datetime import date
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
