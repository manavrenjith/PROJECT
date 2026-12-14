import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.concept import Concept
    from app.db.models.pyq_item import PyqItem
    from app.db.models.subject import Subject


class QuestionBankItem(Base):
    """Curated question bank item supporting review workflows, held-out sets, and reuse."""

    __tablename__ = "question_bank_items"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    subject_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=False,
    )
    concept_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("concepts.id", ondelete="SET NULL"),
        nullable=True,
    )
    module: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
    )
    source: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )  # PYQ | LLM_DRAFT | MANUAL
    pyq_item_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("pyq_items.id", ondelete="SET NULL"),
        nullable=True,
    )
    question_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )  # MCQ | SHORT | LONG
    stem: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    options: Mapped[Optional[List[str]]] = mapped_column(
        JSON(none_as_null=True),
        nullable=True,
    )
    correct_answer: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )
    key_points: Mapped[Optional[List[str]]] = mapped_column(
        JSON(none_as_null=True),
        nullable=True,
    )
    marks: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(6, 2),
        nullable=True,
    )
    citation: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON(none_as_null=True),
        nullable=True,
    )
    content_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default="DRAFT",
        server_default="DRAFT",
        nullable=False,
    )  # DRAFT | REVIEWED | RETIRED
    reviewed_by: Mapped[Optional[str]] = mapped_column(
        String(128),
        nullable=True,
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    held_out: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )
    frozen_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    subject: Mapped["Subject"] = relationship("Subject", lazy="select")
    concept: Mapped[Optional["Concept"]] = relationship("Concept", lazy="select")
    pyq_item: Mapped[Optional["PyqItem"]] = relationship("PyqItem", lazy="select")

    __table_args__ = (
        UniqueConstraint(
            "subject_id",
            "content_hash",
            name="uq_question_bank_items_subject_hash",
        ),
        CheckConstraint(
            "source IN ('PYQ', 'LLM_DRAFT', 'MANUAL')",
            name="ck_question_bank_items_source",
        ),
        CheckConstraint(
            "question_type IN ('MCQ', 'SHORT', 'LONG')",
            name="ck_question_bank_items_type",
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'REVIEWED', 'RETIRED')",
            name="ck_question_bank_items_status",
        ),
        CheckConstraint(
            "length(trim(stem)) > 0",
            name="ck_question_bank_items_stem_nonempty",
        ),
        CheckConstraint(
            "marks IS NULL OR marks > 0",
            name="ck_question_bank_items_marks_positive",
        ),
        CheckConstraint(
            "question_type != 'MCQ' OR (options IS NOT NULL AND correct_answer IS NOT NULL AND length(trim(correct_answer)) > 0)",
            name="ck_question_bank_items_mcq_requires_options_answer",
        ),
        CheckConstraint(
            "NOT held_out OR frozen_at IS NOT NULL",
            name="ck_question_bank_items_held_out_requires_frozen_at",
        ),
        Index("ix_question_bank_items_subject_id", "subject_id"),
        Index("ix_question_bank_items_concept_id", "concept_id"),
        Index("ix_question_bank_items_pyq_item_id", "pyq_item_id"),
        Index("ix_question_bank_items_subject_status_held", "subject_id", "status", "held_out"),
        Index("ix_question_bank_items_subject_concept", "subject_id", "concept_id"),
    )

    def __repr__(self) -> str:
        return (
            f"<QuestionBankItem id={self.id} subject={self.subject_id} "
            f"type='{self.question_type}' status='{self.status}' held_out={self.held_out}>"
        )
