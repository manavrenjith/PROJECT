"""create_pyq_items_table

Revision ID: e4f6c0d3a504
Revises: d3e5b9c2f403
Create Date: 2026-12-04 23:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e4f6c0d3a504'
down_revision: Union[str, None] = 'd3e5b9c2f403'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'pyq_items',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('subject_id', sa.Uuid(), nullable=False),
        sa.Column('concept_id', sa.Uuid(), nullable=True),
        sa.Column('source_document_id', sa.Uuid(), nullable=True),
        sa.Column('exam_year', sa.Integer(), nullable=False),
        sa.Column('exam_session', sa.String(length=50), nullable=True),
        sa.Column('paper_code', sa.String(length=50), nullable=True),
        sa.Column('part', sa.String(length=1), nullable=False),
        sa.Column('module', sa.String(length=100), nullable=True),
        sa.Column('question_no', sa.String(length=30), nullable=False),
        sa.Column('sub_part', sa.String(length=30), nullable=True),
        sa.Column('marks', sa.Integer(), nullable=False),
        sa.Column('choice_group', sa.String(length=64), nullable=True),
        sa.Column('question_text', sa.Text(), nullable=False),
        sa.Column('review_status', sa.String(length=20), nullable=False, server_default='DRAFT'),
        sa.Column('reviewed_by', sa.String(length=100), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("part IN ('A', 'B')", name='ck_pyq_items_part'),
        sa.CheckConstraint('marks > 0', name='ck_pyq_items_marks_positive'),
        sa.CheckConstraint("review_status IN ('DRAFT', 'REVIEWED')", name='ck_pyq_items_review_status'),
        sa.ForeignKeyConstraint(['concept_id'], ['concepts.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['source_document_id'], ['academic_documents.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['subject_id'], ['subjects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_pyq_items_subject_id'), 'pyq_items', ['subject_id'], unique=False)
    op.create_index(op.f('ix_pyq_items_concept_id'), 'pyq_items', ['concept_id'], unique=False)
    op.create_index(op.f('ix_pyq_items_source_document_id'), 'pyq_items', ['source_document_id'], unique=False)
    op.create_index('ix_pyq_items_subject_year', 'pyq_items', ['subject_id', 'exam_year'], unique=False)
    op.create_index('ix_pyq_items_subject_concept', 'pyq_items', ['subject_id', 'concept_id'], unique=False)
    op.create_index('ix_pyq_items_review_status', 'pyq_items', ['review_status'], unique=False)
    op.create_index(
        'uq_pyq_items_identity',
        'pyq_items',
        [
            'subject_id',
            'exam_year',
            sa.text("COALESCE(exam_session, '')"),
            'question_no',
            sa.text("COALESCE(sub_part, '')"),
        ],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index('uq_pyq_items_identity', table_name='pyq_items')
    op.drop_index('ix_pyq_items_review_status', table_name='pyq_items')
    op.drop_index('ix_pyq_items_subject_concept', table_name='pyq_items')
    op.drop_index('ix_pyq_items_subject_year', table_name='pyq_items')
    op.drop_index(op.f('ix_pyq_items_source_document_id'), table_name='pyq_items')
    op.drop_index(op.f('ix_pyq_items_concept_id'), table_name='pyq_items')
    op.drop_index(op.f('ix_pyq_items_subject_id'), table_name='pyq_items')
    op.drop_table('pyq_items')
