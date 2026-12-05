import uuid
from typing import List, Optional
from pydantic import BaseModel, Field


class HintRequest(BaseModel):
    """Request payload for grounded hint-ladder tutoring."""

    subject_id: uuid.UUID = Field(..., description="Target KTU subject UUID")
    concept: Optional[str] = Field(
        default=None,
        max_length=255,
        description="Optional concept/topic name to sharpen retrieval",
    )
    question_id: Optional[uuid.UUID] = Field(
        default=None,
        description="Optional question UUID for per-question rate limiting and max_level_reached tracking",
    )
    question_stem: str = Field(
        ...,
        min_length=1,
        max_length=4000,
        description="The question text the student needs a hint for",
    )
    options: Optional[List[str]] = Field(
        default=None,
        description="Optional answer choices for MCQ/True-False questions",
    )
    correct_answer: Optional[str] = Field(
        default=None,
        max_length=1000,
        description="Optional caller-supplied answer used strictly for leakage checks on levels 1-3",
    )
    level: int = Field(
        ...,
        ge=1,
        le=4,
        description="Hint level 1 (nudge), 2 (principle+citation), 3 (partial step), or 4 (full solution)",
    )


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
    fallback_used: bool = False
