import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    String,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.subject import Subject
    from app.db.models.user import User


class RecommendationLog(Base):
    """Append-only log of adaptive study plans generated for students."""

    __tablename__ = "recommendation_log"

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
    subject_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=False,
    )
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    arm: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )
    policy_name: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )
    reliability: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )
    weights_confidence: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )
    assumed_exam_date: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
    )
    parameters_version: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )
    plan_json: Mapped[Dict[str, Any]] = mapped_column(
        JSON(none_as_null=True),
        nullable=False,
    )

    user: Mapped["User"] = relationship("User", lazy="select")
    subject: Mapped["Subject"] = relationship("Subject", lazy="select")

    __table_args__ = (
        CheckConstraint(
            "policy_name IN ('scheduler', 'fallback')",
            name="ck_recommendation_log_policy_name",
        ),
        CheckConstraint(
            "reliability IN ('ok', 'insufficient_evidence', 'no_weights')",
            name="ck_recommendation_log_reliability",
        ),
        CheckConstraint(
            "weights_confidence IN ('high', 'low', 'none')",
            name="ck_recommendation_log_weights_confidence",
        ),
        Index("ix_recommendation_log_user_generated", "user_id", "generated_at"),
        Index(
            "ix_recommendation_log_user_subject_generated",
            "user_id",
            "subject_id",
            "generated_at",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<RecommendationLog id={self.id} user_id={self.user_id} "
            f"subject_id={self.subject_id} policy='{self.policy_name}' arm='{self.arm}'>"
        )
