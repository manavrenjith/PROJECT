"""create_recommendation_log_table

Revision ID: a6c8e2f5d706
Revises: f5b7d1e4c605
Create Date: 2026-12-05 19:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a6c8e2f5d706"
down_revision: Union[str, None] = "f5b7d1e4c605"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "recommendation_log",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("arm", sa.String(length=64), nullable=False),
        sa.Column("policy_name", sa.String(length=32), nullable=False),
        sa.Column("reliability", sa.String(length=32), nullable=False),
        sa.Column("weights_confidence", sa.String(length=16), nullable=False),
        sa.Column("assumed_exam_date", sa.Boolean(), nullable=False),
        sa.Column("parameters_version", sa.String(length=64), nullable=False),
        sa.Column("plan_json", sa.JSON(none_as_null=True), nullable=False),
        sa.CheckConstraint(
            "policy_name IN ('scheduler', 'fallback')",
            name="ck_recommendation_log_policy_name",
        ),
        sa.CheckConstraint(
            "reliability IN ('ok', 'insufficient_evidence', 'no_weights')",
            name="ck_recommendation_log_reliability",
        ),
        sa.CheckConstraint(
            "weights_confidence IN ('high', 'low', 'none')",
            name="ck_recommendation_log_weights_confidence",
        ),
        sa.ForeignKeyConstraint(["subject_id"], ["subjects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_recommendation_log_user_generated",
        "recommendation_log",
        ["user_id", "generated_at"],
        unique=False,
    )
    op.create_index(
        "ix_recommendation_log_user_subject_generated",
        "recommendation_log",
        ["user_id", "subject_id", "generated_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_recommendation_log_user_subject_generated", table_name="recommendation_log")
    op.drop_index("ix_recommendation_log_user_generated", table_name="recommendation_log")
    op.drop_table("recommendation_log")
