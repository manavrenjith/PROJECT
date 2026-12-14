"""create_notifications_table

Revision ID: c2f4a8b1d902
Revises: a1e5c2b9f301
Create Date: 2026-12-04 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import context as alembic_context
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c2f4a8b1d902'
down_revision: Union[str, None] = 'a1e5c2b9f301'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if alembic_context.is_offline_mode():
        has_notifications = False
        existing_indexes: set[str] = set()
    else:
        bind = op.get_bind()
        inspector = sa.inspect(bind)
        has_notifications = inspector.has_table('notifications')
        existing_indexes = (
            {idx['name'] for idx in inspector.get_indexes('notifications') if idx.get('name')}
            if has_notifications
            else set()
        )

    if not has_notifications:
        op.create_table(
            'notifications',
            sa.Column('id', sa.Uuid(), nullable=False),
            sa.Column('user_id', sa.Uuid(), nullable=False),
            sa.Column('type', sa.String(length=50), nullable=False, server_default='GENERAL'),
            sa.Column('title', sa.String(length=200), nullable=False),
            sa.Column('message', sa.Text(), nullable=False),
            sa.Column('link', sa.String(length=255), nullable=True),
            sa.Column('reference_id', sa.String(length=100), nullable=True),
            sa.Column('is_read', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )

    indexes_to_create = [
        (op.f('ix_notifications_user_id'), ['user_id']),
        (op.f('ix_notifications_reference_id'), ['reference_id']),
        (op.f('ix_notifications_is_read'), ['is_read']),
        ('ix_notifications_user_read', ['user_id', 'is_read', 'created_at']),
    ]
    for idx_name, cols in indexes_to_create:
        if idx_name not in existing_indexes:
            op.create_index(idx_name, 'notifications', cols, unique=False)


def downgrade() -> None:
    # Intentional no-op: the `notifications` table may have existed via
    # Base.metadata.create_all() before Alembic managed it, so downgrading
    # must not drop potentially pre-existing production notification data.
    pass
