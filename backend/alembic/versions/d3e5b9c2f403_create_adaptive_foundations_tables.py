"""create_adaptive_foundations_tables

Revision ID: d3e5b9c2f403
Revises: c2f4a8b1d902
Create Date: 2026-12-04 22:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd3e5b9c2f403'
down_revision: Union[str, None] = 'c2f4a8b1d902'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. concepts table
    op.create_table(
        'concepts',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('subject_id', sa.Uuid(), nullable=False),
        sa.Column('module', sa.String(length=100), nullable=True),
        sa.Column('topic', sa.String(length=255), nullable=False),
        sa.Column('canonical_key', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['subject_id'], ['subjects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('subject_id', 'canonical_key', name='uq_concepts_subject_canonical_key'),
    )
    op.create_index(op.f('ix_concepts_subject_id'), 'concepts', ['subject_id'], unique=False)
    op.create_index('ix_concepts_subject_module', 'concepts', ['subject_id', 'module'], unique=False)

    # 2. answer_events table
    op.create_table(
        'answer_events',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('subject_id', sa.Uuid(), nullable=True),
        sa.Column('concept_id', sa.Uuid(), nullable=True),
        sa.Column('question_id', sa.Uuid(), nullable=True),
        sa.Column('quiz_attempt_id', sa.Uuid(), nullable=True),
        sa.Column('source', sa.String(length=32), nullable=False),
        sa.Column('score', sa.Float(), nullable=False),
        sa.Column('is_correct', sa.Boolean(), nullable=False),
        sa.Column('response_ms', sa.Integer(), nullable=True),
        sa.Column('hints_used', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('max_hint_level', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('confidence', sa.SmallInteger(), nullable=True),
        sa.Column('grader', sa.String(length=32), nullable=False),
        sa.Column('grader_model', sa.String(length=100), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "source IN ('QUIZ', 'EXAM_PRACTICE', 'PYQ_PRACTICE', 'DAILY_TASK', 'TUTOR', 'LEGACY')",
            name='ck_answer_events_source',
        ),
        sa.CheckConstraint(
            "grader IN ('DETERMINISTIC', 'RULE', 'LLM', 'HUMAN', 'LEGACY')",
            name='ck_answer_events_grader',
        ),
        sa.CheckConstraint(
            'score >= 0.0 AND score <= 1.0',
            name='ck_answer_events_score_range',
        ),
        sa.CheckConstraint(
            'confidence IS NULL OR (confidence >= 1 AND confidence <= 5)',
            name='ck_answer_events_confidence_range',
        ),
        sa.ForeignKeyConstraint(['concept_id'], ['concepts.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['subject_id'], ['subjects.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_answer_events_user_created', 'answer_events', ['user_id', 'created_at'], unique=False)
    op.create_index('ix_answer_events_concept_id', 'answer_events', ['concept_id'], unique=False)
    op.create_index(
        'ix_answer_events_user_concept_created',
        'answer_events',
        ['user_id', 'concept_id', 'created_at'],
        unique=False,
    )
    op.create_index(
        'uq_answer_events_user_attempt_question',
        'answer_events',
        ['user_id', 'quiz_attempt_id', 'question_id'],
        unique=True,
        postgresql_where=sa.text('quiz_attempt_id IS NOT NULL AND question_id IS NOT NULL'),
        sqlite_where=sa.text('quiz_attempt_id IS NOT NULL AND question_id IS NOT NULL'),
    )

    # 3. experiment_assignments table
    op.create_table(
        'experiment_assignments',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('experiment', sa.String(length=100), nullable=False),
        sa.Column('arm', sa.String(length=100), nullable=False),
        sa.Column('assigned_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'experiment', name='uq_experiment_assignments_user_experiment'),
    )
    op.create_index(
        op.f('ix_experiment_assignments_user_id'),
        'experiment_assignments',
        ['user_id'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_experiment_assignments_user_id'), table_name='experiment_assignments')
    op.drop_table('experiment_assignments')

    op.drop_index('uq_answer_events_user_attempt_question', table_name='answer_events')
    op.drop_index('ix_answer_events_user_concept_created', table_name='answer_events')
    op.drop_index('ix_answer_events_concept_id', table_name='answer_events')
    op.drop_index('ix_answer_events_user_created', table_name='answer_events')
    op.drop_table('answer_events')

    op.drop_index('ix_concepts_subject_module', table_name='concepts')
    op.drop_index(op.f('ix_concepts_subject_id'), table_name='concepts')
    op.drop_table('concepts')
