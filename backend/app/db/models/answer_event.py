import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.concept import Concept
    from app.db.models.question_bank_item import QuestionBankItem
    from app.db.models.subject import Subject
    from app.db.models.user import User


class AnswerEvent(Base):
    """Granular, append-only learner answer event log for adaptive learner modelling."""

    __tablename__ = "answer_events"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    subject_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("subjects.id", ondelete="SET NULL"),
        nullable=True,
    )
    concept_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("concepts.id", ondelete="SET NULL"),
        nullable=True,
    )
    question_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
    )
    bank_item_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("question_bank_items.id", ondelete="SET NULL"),
        nullable=True,
    )
    quiz_attempt_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
    )
    source: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )  # QUIZ | EXAM_PRACTICE | DAILY_TASK | TUTOR | LEGACY
    score: Mapped[float] = mapped_column(
        Float,
        nullable=False,
    )
    is_correct: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
    )
    response_ms: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )
    hints_used: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )
    max_hint_level: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )
    confidence: Mapped[Optional[int]] = mapped_column(
        SmallInteger,
        nullable=True,
    )
    grader: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )  # RULE | LLM | HUMAN | LEGACY
    grader_model: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    user: Mapped["User"] = relationship("User", lazy="select")
    subject: Mapped[Optional["Subject"]] = relationship("Subject", lazy="select")
    concept: Mapped[Optional["Concept"]] = relationship("Concept", lazy="select")
    bank_item: Mapped[Optional["QuestionBankItem"]] = relationship("QuestionBankItem", lazy="select")

    __table_args__ = (
        CheckConstraint(
            "source IN ('QUIZ', 'EXAM_PRACTICE', 'PYQ_PRACTICE', 'DAILY_TASK', 'TUTOR', 'LEGACY')",
            name="ck_answer_events_source",
        ),
        CheckConstraint(
            "grader IN ('DETERMINISTIC', 'RULE', 'LLM', 'HUMAN', 'LEGACY')",
            name="ck_answer_events_grader",
        ),
        CheckConstraint(
            "score >= 0.0 AND score <= 1.0",
            name="ck_answer_events_score_range",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 1 AND confidence <= 5)",
            name="ck_answer_events_confidence_range",
        ),
        Index("ix_answer_events_user_created", "user_id", "created_at"),
        Index("ix_answer_events_concept_id", "concept_id"),
        Index("ix_answer_events_bank_item_id", "bank_item_id"),
        Index("ix_answer_events_user_concept_created", "user_id", "concept_id", "created_at"),
        Index(
            "uq_answer_events_user_attempt_question",
            "user_id",
            "quiz_attempt_id",
            "question_id",
            unique=True,
            postgresql_where=text("quiz_attempt_id IS NOT NULL AND question_id IS NOT NULL"),
            sqlite_where=text("quiz_attempt_id IS NOT NULL AND question_id IS NOT NULL"),
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<AnswerEvent id={self.id} user={self.user_id} "
            f"source='{self.source}' score={self.score} is_correct={self.is_correct}>"
        )
