import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING
from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.user import User


class ExperimentAssignment(Base):
    """Deterministic experiment arm assignment per user and experiment."""

    __tablename__ = "experiment_assignments"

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
        index=True,
    )
    experiment: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    arm: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    user: Mapped["User"] = relationship("User", lazy="select")

    __table_args__ = (
        UniqueConstraint("user_id", "experiment", name="uq_experiment_assignments_user_experiment"),
    )

    def __repr__(self) -> str:
        return (
            f"<ExperimentAssignment id={self.id} user={self.user_id} "
            f"experiment='{self.experiment}' arm='{self.arm}'>"
        )
