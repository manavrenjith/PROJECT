import uuid
from typing import List, Literal, Optional
from pydantic import BaseModel, Field, model_validator


class HintQuestionRef(BaseModel):
    """Server-side reference to an existing stored question owned by the calling student."""

    source: Literal["quiz", "exam_practice", "daily_task"] = Field(
        ...,
        description="Assessment flow owning this question",
    )
    id: uuid.UUID = Field(..., description="Stored QuizQuestion UUID")


class HintRequest(BaseModel):
    """Request payload for grounded hint-ladder tutoring."""

    subject_id: Optional[uuid.UUID] = Field(
        default=None,
        description="Target KTU subject UUID (required in free-text mode; optional when question_ref is set)",
    )
    question_ref: Optional[HintQuestionRef] = Field(
        default=None,
        description="Optional server-side question reference; overrides client stem/options/correct_answer",
    )
    concept: Optional[str] = Field(
        default=None,
        max_length=255,
        description="Optional concept/topic name to sharpen retrieval",
    )
    question_id: Optional[uuid.UUID] = Field(
        default=None,
        description="Optional question UUID for per-question rate limiting and max_level_reached tracking",
    )
    question_stem: Optional[str] = Field(
        default=None,
        max_length=4000,
        description="The question text in free-text mode (ignored when question_ref is present)",
    )
    options: Optional[List[str]] = Field(
        default=None,
        description="Optional answer choices in free-text mode (ignored when question_ref is present)",
    )
    correct_answer: Optional[str] = Field(
        default=None,
        max_length=1000,
        description="Optional caller-supplied answer in free-text mode (ignored when question_ref is present)",
    )
    level: int = Field(
        ...,
        ge=1,
        le=4,
        description="Hint level 1 (nudge), 2 (principle+citation), 3 (partial step), or 4 (full solution)",
    )

    @model_validator(mode="after")
    def validate_mode_inputs(self) -> "HintRequest":
        if self.question_ref is None:
            if self.subject_id is None:
                raise ValueError("subject_id is required when question_ref is not provided")
            if not self.question_stem or not self.question_stem.strip():
                raise ValueError("question_stem is required when question_ref is not provided")
        return self


class HintCitation(BaseModel):
    """Source citation extracted from validated retrieval chunks."""

    document_id: Optional[str] = None
    document_title: Optional[str] = None
    subject_code: Optional[str] = None
    module: Optional[str] = None
    page: Optional[int] = None
    slide: Optional[int] = None
    chunk_id: Optional[str] = None
    chunk_index: Optional[int] = None
    score: Optional[float] = None


class HintResponse(BaseModel):
    """Grounded hint response with citations, abstention state, and max level reached."""

    level: int
    hint: str
    citations: List[HintCitation] = Field(default_factory=list)
    grounded: bool
    reason: Optional[str] = None
    max_level_reached: int = 0
    max_level_allowed: int = 4
    leakage_checked: bool = False
    fallback_used: bool = False
