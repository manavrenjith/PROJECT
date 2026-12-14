"""create_question_bank_items_table

Revision ID: f5b7d1e4c605
Revises: e4f6c0d3a504
Create Date: 2026-12-05 17:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f5b7d1e4c605'
down_revision: Union[str, None] = 'e4f6c0d3a504'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'question_bank_items',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('subject_id', sa.Uuid(), nullable=False),
        sa.Column('concept_id', sa.Uuid(), nullable=True),
        sa.Column('module', sa.String(length=100), nullable=True),
        sa.Column('source', sa.String(length=20), nullable=False),
        sa.Column('pyq_item_id', sa.Uuid(), nullable=True),
        sa.Column('question_type', sa.String(length=20), nullable=False),
        sa.Column('stem', sa.Text(), nullable=False),
        sa.Column('options', sa.JSON(none_as_null=True), nullable=True),
        sa.Column('correct_answer', sa.Text(), nullable=True),
        sa.Column('key_points', sa.JSON(none_as_null=True), nullable=True),
        sa.Column('marks', sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column('citation', sa.JSON(none_as_null=True), nullable=True),
        sa.Column('content_hash', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='DRAFT'),
        sa.Column('reviewed_by', sa.String(length=128), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('held_out', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('frozen_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "source IN ('PYQ', 'LLM_DRAFT', 'MANUAL')",
            name='ck_question_bank_items_source',
        ),
        sa.CheckConstraint(
            "question_type IN ('MCQ', 'SHORT', 'LONG')",
            name='ck_question_bank_items_type',
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'REVIEWED', 'RETIRED')",
            name='ck_question_bank_items_status',
        ),
        sa.CheckConstraint(
            'length(trim(stem)) > 0',
            name='ck_question_bank_items_stem_nonempty',
        ),
        sa.CheckConstraint(
            'marks IS NULL OR marks > 0',
            name='ck_question_bank_items_marks_positive',
        ),
        sa.CheckConstraint(
            "question_type != 'MCQ' OR (options IS NOT NULL AND correct_answer IS NOT NULL AND length(trim(correct_answer)) > 0)",
            name='ck_question_bank_items_mcq_requires_options_answer',
        ),
        sa.CheckConstraint(
            'NOT held_out OR frozen_at IS NOT NULL',
            name='ck_question_bank_items_held_out_requires_frozen_at',
        ),
        sa.ForeignKeyConstraint(['concept_id'], ['concepts.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['pyq_item_id'], ['pyq_items.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['subject_id'], ['subjects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('subject_id', 'content_hash', name='uq_question_bank_items_subject_hash'),
    )
    op.create_index('ix_question_bank_items_subject_id', 'question_bank_items', ['subject_id'], unique=False)
    op.create_index('ix_question_bank_items_concept_id', 'question_bank_items', ['concept_id'], unique=False)
    op.create_index('ix_question_bank_items_pyq_item_id', 'question_bank_items', ['pyq_item_id'], unique=False)
    op.create_index(
        'ix_question_bank_items_subject_status_held',
        'question_bank_items',
        ['subject_id', 'status', 'held_out'],
        unique=False,
    )
    op.create_index(
        'ix_question_bank_items_subject_concept',
        'question_bank_items',
        ['subject_id', 'concept_id'],
        unique=False,
    )

    with op.batch_alter_table('answer_events') as batch_op:
        batch_op.add_column(sa.Column('bank_item_id', sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(
            'fk_answer_events_bank_item_id',
            'question_bank_items',
            ['bank_item_id'],
            ['id'],
            ondelete='SET NULL',
        )
        batch_op.create_index('ix_answer_events_bank_item_id', ['bank_item_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('answer_events') as batch_op:
        batch_op.drop_index('ix_answer_events_bank_item_id')
        batch_op.drop_constraint('fk_answer_events_bank_item_id', type_='foreignkey')
        batch_op.drop_column('bank_item_id')

    op.drop_index('ix_question_bank_items_subject_concept', table_name='question_bank_items')
    op.drop_index('ix_question_bank_items_subject_status_held', table_name='question_bank_items')
    op.drop_index('ix_question_bank_items_pyq_item_id', table_name='question_bank_items')
    op.drop_index('ix_question_bank_items_concept_id', table_name='question_bank_items')
    op.drop_index('ix_question_bank_items_subject_id', table_name='question_bank_items')
    op.drop_table('question_bank_items')
