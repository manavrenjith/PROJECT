import uuid
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.quiz import QuizSubmitAnswerItem
from app.schemas.adaptive import AdaptiveRecommendation


class ExamPracticeGenerateRequest(BaseModel):
    """Request payload to generate an exam practice session."""

    subject_id: uuid.UUID = Field(..., description="ID of the KTU subject")
    mode: str = Field(
        default="SUBJECT_PRACTICE",
        description="Exam practice mode: 'SUBJECT_PRACTICE', 'MODULE_PRACTICE', 'WEAK_TOPIC_PRACTICE', or 'PYQ_PRACTICE'",
    )
    module: Optional[str] = Field(None, description="Optional module restriction (e.g. 'Module 1')")
    topic: Optional[str] = Field(None, description="Optional specific topic to practice")
    question_count: int = Field(default=10, ge=5, le=20, description="Target question count (5-20)")
    year: Optional[int] = Field(None, description="Optional exam year for PYQ practice")
    concept_id: Optional[uuid.UUID] = Field(
        default=None,
        description="Optional syllabus concept UUID to focus generation when ENABLE_CONCEPT_TARGETED_PRACTICE is enabled",
    )


class ExamPracticeQuestionResponse(BaseModel):
    """Student-safe exam practice question (answers and explanations hidden)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    question_order: int
    question_type: str
    question_text: str
    options: Optional[List[str]] = None
    subject_code: Optional[str] = None
    module: Optional[str] = None
    topic: Optional[str] = None
    concept: Optional[str] = None
    source_type: str = Field(default="AI_GENERATED", description="'PYQ' or 'AI_GENERATED'")
    source_document_id: Optional[uuid.UUID] = None
    source_reference: Optional[str] = None
    exam_year: Optional[int] = None
    estimated_minutes: Optional[int] = None
    possible_points: int = Field(default=2, description="Possible XP points for this question")
    question_source: Optional[Literal["bank", "generated"]] = Field(
        default=None,
        description="Question origin when bank serving is enabled ('bank' or 'generated'), else None",
    )


class ExamPracticeResponse(BaseModel):
    """Student-facing exam practice response."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    description: str
    subject_id: Optional[uuid.UUID] = None
    subject_code: Optional[str] = None
    module: Optional[str] = None
    topic: Optional[str] = None
    quiz_type: str = "EXAM_PRACTICE"
    mode: str = "SUBJECT_PRACTICE"
    status: str
    question_count: int
    estimated_minutes: int
    created_at: datetime
    concept_targeting: Literal["targeted", "fallback_module", "off"] = Field(
        default="off",
        description="Concept targeting status applied for this session: 'targeted', 'fallback_module', or 'off'",
    )
    question_source: Optional[Literal["bank", "generated", "mixed"]] = Field(
        default=None,
        description="Origin mix when ENABLE_BANK_SERVING is active: 'bank', 'generated', 'mixed', or None when off",
    )
    questions: List[ExamPracticeQuestionResponse] = Field(default_factory=list)


class ExamPracticeQuestionResultResponse(BaseModel):
    """Per-question evaluation breakdown shown after submission."""

    question_id: uuid.UUID
    question_order: int
    question_type: str
    question_text: str
    student_answer: Optional[str] = None
    correct_answer: str
    is_correct: bool
    score: float
    feedback: Optional[str] = None
    explanation: Optional[str] = None
    source_type: str = "AI_GENERATED"
    exam_year: Optional[int] = None
    module: Optional[str] = None
    topic: Optional[str] = None
    subject_code: Optional[str] = None
    source_document: Optional[str] = None
    why_it_matters: Optional[str] = None
    possible_points: int = Field(default=2, description="Possible XP points for this question")
    earned_points: int = Field(default=0, description="Earned XP points for this question")


class ExamPracticeSubmitResponse(BaseModel):
    """Result returned after submitting an exam practice session."""

    attempt_id: uuid.UUID
    practice_id: uuid.UUID
    score: float
    total_questions: int
    correct_answers: int
    percentage: float
    results: List[ExamPracticeQuestionResultResponse]
    weak_topics: List[str] = Field(default_factory=list)
    recommended_next: Optional[AdaptiveRecommendation] = None
    message: str
    earned_points: int = 0
    streak_bonus: int = 0
    new_streak: int = 0
    updated_total_points: int = 0
    newly_unlocked_badges: List[Any] = Field(default_factory=list)


class ExamPracticeHistoryItemResponse(BaseModel):
    """Item in student's exam practice history feed."""

    id: uuid.UUID
    title: str
    subject_code: Optional[str] = None
    mode: str
    status: str
    question_count: int
    score: Optional[float] = None
    percentage: Optional[float] = None
    source_type: Optional[str] = None
    exam_year: Optional[int] = None
    created_at: datetime
    completed_at: Optional[datetime] = None


class ExamPracticeHistoryResponse(BaseModel):
    """Paginated list of exam practice sessions."""

    items: List[ExamPracticeHistoryItemResponse]
    total: int


class ExamPracticeSubjectAvailabilityResponse(BaseModel):
    """Academic material and PYQ availability for a KTU subject."""

    subject_id: uuid.UUID
    subject_code: str
    subject_name: str
    semester: Optional[str] = None
    branch: Optional[str] = None
    modules: List[str] = Field(default_factory=list)
    has_notes: bool = False
    has_pyqs: bool = False
    available_years: List[int] = Field(default_factory=list)


class ExamPracticeWeakTopicItem(BaseModel):
    """Weak topic available for targeted exam practice."""

    topic: str
    subject_code: Optional[str] = None
    module: Optional[str] = None
    quiz_average_percentage: Optional[float] = None
    incorrect_answers: int = 0
    reason: Optional[str] = None
    detected_at: Optional[datetime] = None


class ExamPracticeWeakTopicsResponse(BaseModel):
    """List of weak topics for exam practice targeting."""

    items: List[ExamPracticeWeakTopicItem]
    total: int
