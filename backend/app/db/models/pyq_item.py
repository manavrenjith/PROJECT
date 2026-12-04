import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.academic_document import AcademicDocument
    from app.db.models.concept import Concept
    from app.db.models.subject import Subject


class PyqItem(Base):
    """Structured item extracted from a KTU Previous Year Question (PYQ) paper."""

    __tablename__ = "pyq_items"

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
        index=True,
    )
    concept_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("concepts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source_document_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("academic_documents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    exam_year: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    exam_session: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
    )
    paper_code: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
    )
    part: Mapped[str] = mapped_column(
        String(1),
        nullable=False,
    )  # A or B
    module: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
    )
    question_no: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )
    sub_part: Mapped[Optional[str]] = mapped_column(
        String(30),
        nullable=True,
    )
    marks: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    choice_group: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
    )
    question_text: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    review_status: Mapped[str] = mapped_column(
        String(20),
        default="DRAFT",
        server_default="DRAFT",
        nullable=False,
    )  # DRAFT | REVIEWED
    reviewed_by: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    subject: Mapped["Subject"] = relationship("Subject", lazy="select")
    concept: Mapped[Optional["Concept"]] = relationship("Concept", lazy="select")
    source_document: Mapped[Optional["AcademicDocument"]] = relationship("AcademicDocument", lazy="select")

    __table_args__ = (
        CheckConstraint("part IN ('A', 'B')", name="ck_pyq_items_part"),
        CheckConstraint("marks > 0", name="ck_pyq_items_marks_positive"),
        CheckConstraint("review_status IN ('DRAFT', 'REVIEWED')", name="ck_pyq_items_review_status"),
        Index("ix_pyq_items_subject_year", "subject_id", "exam_year"),
        Index("ix_pyq_items_subject_concept", "subject_id", "concept_id"),
        Index("ix_pyq_items_review_status", "review_status"),
        # COALESCE normalizes NULL exam_session / sub_part to '' so duplicate detection
        # behaves identically across SQLite and PostgreSQL without relying on PG15+ NULLS NOT DISTINCT.
        Index(
            "uq_pyq_items_identity",
            subject_id,
            exam_year,
            func.coalesce(exam_session, ""),
            question_no,
            func.coalesce(sub_part, ""),
            unique=True,
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<PyqItem id={self.id} subject={self.subject_id} year={self.exam_year} "
            f"q={self.question_no}{self.sub_part or ''} marks={self.marks} status='{self.review_status}'>"
        )
