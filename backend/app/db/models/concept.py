import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional
from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.subject import Subject


class Concept(Base):
    """Normalized syllabus concept scoped to an academic subject."""

    __tablename__ = "concepts"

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
    module: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
    )
    topic: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    canonical_key: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    subject: Mapped["Subject"] = relationship(
        "Subject",
        lazy="selectin",
    )

    __table_args__ = (
        UniqueConstraint("subject_id", "canonical_key", name="uq_concepts_subject_canonical_key"),
        Index("ix_concepts_subject_module", "subject_id", "module"),
    )

    def __repr__(self) -> str:
        return (
            f"<Concept id={self.id} subject_id={self.subject_id} "
            f"canonical_key='{self.canonical_key}' module='{self.module}'>"
        )
