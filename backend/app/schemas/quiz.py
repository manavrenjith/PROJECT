import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class QuizQuestionResponse(BaseModel):
    """Student-safe representation of an individual quiz question (answers hidden)."""

    id: uuid.UUID
    question_order: int
    question_type: str = Field(..., description="MCQ, TRUE_FALSE, SHORT_ANSWER")
    question_text: str
    options: Optional[List[str]] = Field(None, description="Available choices for MCQ or True/False")
    module: Optional[str] = None
    topic: Optional[str] = None
    possible_points: int = Field(default=4, description="Possible XP points for this question")

    model_config = ConfigDict(from_attributes=True)


class QuizResponse(BaseModel):
    """Student-safe representation of a complete quiz."""

    id: uuid.UUID
    title: str
    description: str
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    module: Optional[str] = None
    topic: Optional[str] = None
    status: str = Field("PENDING", description="PENDING, IN_PROGRESS, COMPLETED, EXPIRED, SKIPPED")
    question_count: int = 5
    estimated_minutes: int = 15
    created_at: datetime
    completed_at: Optional[datetime] = None
    questions: List[QuizQuestionResponse] = []

    model_config = ConfigDict(from_attributes=True)


class QuizGenerateResponse(BaseModel):
    """Response returned upon quiz generation request."""

    quiz: Optional[QuizResponse] = None
    message: str
    already_existed: bool = False


class QuizSubmitAnswerItem(BaseModel):
    """Single question answer submitted by student."""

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


class QuizSubmitRequest(BaseModel):
    """Request payload containing student answers for a quiz."""

    answers: List[QuizSubmitAnswerItem] = Field(..., min_length=1)


class StageAnswerRequest(BaseModel):
    """Payload to stage and pre-evaluate a student answer in the background."""

    question_id: uuid.UUID
    answer: str = Field(..., description="Student's selected choice or drafted answer")


class StageAnswerResponse(BaseModel):
    """Security-safe acknowledgement for staged answer (never leaks correct answers)."""

    question_id: uuid.UUID
    status: str = "staged"



class QuizQuestionResultResponse(BaseModel):
    """Detailed evaluation result for a single question post-submission."""

    question_id: uuid.UUID
    question_order: int
    question_type: str
    question_text: str
    student_answer: str
    correct_answer: str
    is_correct: bool
    score: float = Field(..., ge=0.0, le=1.0)
    feedback: Optional[str] = None
    explanation: Optional[str] = None
    possible_points: int = Field(default=4, description="Possible XP points for this question")
    earned_points: int = Field(default=0, description="Earned XP points for this question")


class QuizSubmitResponse(BaseModel):
    """Evaluation result and feedback returned after quiz submission."""

    attempt_id: uuid.UUID
    quiz_id: uuid.UUID
    score: float
    total_questions: int
    correct_answers: int
    percentage: float
    results: List[QuizQuestionResultResponse]
    weak_topics: List[str] = Field(default_factory=list, description="Topics where student scored below threshold")
    message: str
    earned_points: int = Field(default=0, description="Base XP points awarded for this quiz")
    streak_bonus: int = Field(default=0, description="Bonus XP awarded for daily study streak")
    new_streak: int = Field(default=0, description="Updated consecutive days of study streak")
    updated_total_points: int = Field(default=0, description="Student cumulative points total")
    newly_unlocked_badges: List[Any] = Field(default_factory=list, description="Badges unlocked by this submission")


class QuizHistoryItemResponse(BaseModel):
    """Summary of a past quiz for student history view."""

    id: uuid.UUID
    title: str
    subject_code: Optional[str] = None
    module: Optional[str] = None
    topic: Optional[str] = None
    status: str
    question_count: int
    score: Optional[float] = None
    percentage: Optional[float] = None
    created_at: datetime
    completed_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class QuizHistoryResponse(BaseModel):
    """Paginated or listed history of student quizzes."""

    items: List[QuizHistoryItemResponse]
    total: int
