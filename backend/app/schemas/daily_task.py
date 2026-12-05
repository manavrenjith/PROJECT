import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class DailyTaskResponse(BaseModel):
    """Schema representing a single AI-generated personalized daily study task."""

    id: uuid.UUID
    user_id: uuid.UUID
    subject_id: Optional[uuid.UUID] = None
    document_id: Optional[uuid.UUID] = None
    title: str
    description: str
    task_type: str = Field(..., description="Task classification: REVIEW, EXPLAIN, RECALL, APPLICATION")
    module: Optional[str] = None
    topic: Optional[str] = None
    estimated_minutes: int = 10
    status: str = Field("PENDING", description="Status: PENDING, COMPLETED, SKIPPED")
    generated_from_activity_id: Optional[uuid.UUID] = None
    metadata_json: Optional[Dict[str, Any]] = None
    created_at: datetime
    completed_at: Optional[datetime] = None
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    verification_required: bool = True
    passing_threshold: float = 70.0
    verification_score: Optional[float] = None
    verification_status: Optional[str] = None
    verification_quiz_id: Optional[uuid.UUID] = None

    model_config = ConfigDict(from_attributes=True)


class DailyTaskListResponse(BaseModel):
    """Paginated collection of daily tasks."""

    items: List[DailyTaskResponse]
    total: int
    limit: int
    offset: int


class DailyTaskGenerateResponse(BaseModel):
    """Response returned upon daily task generation request."""

    task: Optional[DailyTaskResponse] = None
    message: str
    already_existed: bool = False


class DailyTaskActionResponse(BaseModel):
    """Response returned upon completing or skipping a daily task."""

    task: DailyTaskResponse
    message: str


class DailyTaskVerificationAnswer(BaseModel):
    """Single question answer submission for daily task verification test."""

    question_id: uuid.UUID
    answer: str = Field(..., description="Student's submitted answer text or selected choice")
    confidence: Optional[int] = Field(
        default=None,
        ge=1,
        le=5,
        description="Optional self-reported confidence rating (1 to 5)",
    )
    response_ms: Optional[int] = Field(
        default=None,
        ge=0,
        description="Optional client-measured response time in milliseconds",
    )
    hints_used: Optional[int] = Field(
        default=None,
        ge=0,
        description="Optional number of hints used before submitting this answer",
    )


class DailyTaskVerificationSubmitRequest(BaseModel):
    """Payload to submit answers for daily task verification test."""

    answers: List[DailyTaskVerificationAnswer] = Field(..., min_length=1)


class DailyTaskVerificationResult(BaseModel):
    """Evaluation result for daily task verification test."""

    task: DailyTaskResponse
    passed: bool
    score: float
    total_questions: int
    percentage: float
    passing_threshold: float = 70.0
    results: List[Any] = Field(default_factory=list, description="Question evaluation results")
    weak_concepts: List[str] = Field(default_factory=list)
    earned_points: int = 0
    message: str
    gamification: Optional[Any] = None


class DailyTaskVerificationQuestion(BaseModel):
    id: uuid.UUID
    question_order: int
    question_type: str
    question_text: str
    options: Optional[List[str]] = None

    model_config = ConfigDict(from_attributes=True)


class DailyTaskVerificationQuizResponse(BaseModel):
    quiz_id: uuid.UUID
    task_id: uuid.UUID
    title: str
    description: str
    question_count: int
    estimated_minutes: int
    questions: List[DailyTaskVerificationQuestion]
    message: str

    model_config = ConfigDict(from_attributes=True)


