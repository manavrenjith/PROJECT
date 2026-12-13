"""Idempotent backfill script converting existing QuizAnswer rows into LEGACY AnswerEvents.

Usage:
    cd backend
    python -m scripts.backfill_answer_events [--dry-run]
"""
import argparse
import asyncio
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

# Ensure backend/ is importable when invoked directly
_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.models.answer_event import AnswerEvent  # noqa: E402
from app.db.models.quiz import Quiz, QuizAnswer, QuizAttempt, QuizQuestion  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.services.answer_events import record_answer_event  # noqa: E402
from app.services.concepts import is_usable_topic  # noqa: E402


@dataclass
class BackfillSummary:
    total_quiz_answers: int = 0
    already_present: int = 0
    inserted: int = 0
    would_insert: int = 0
    mapped_to_concept: int = 0
    unmapped_concept: int = 0
    dry_run: bool = False


async def backfill_answer_events(
    dry_run: bool = False,
    db: Optional[AsyncSession] = None,
) -> BackfillSummary:
    """Convert historical QuizAnswer rows to AnswerEvent rows with source='LEGACY' and grader='LEGACY'."""

    async def _run(session: AsyncSession) -> BackfillSummary:
        summary = BackfillSummary(dry_run=dry_run)

        existing_keys: set[tuple[uuid.UUID, uuid.UUID, uuid.UUID]] = set(
            (
                await session.execute(
                    select(
                        AnswerEvent.user_id,
                        AnswerEvent.quiz_attempt_id,
                        AnswerEvent.question_id,
                    ).where(
                        AnswerEvent.quiz_attempt_id.isnot(None),
                        AnswerEvent.question_id.isnot(None),
                    )
                )
            ).all()
        )

        stmt = (
            select(QuizAnswer, QuizAttempt, QuizQuestion, Quiz)
            .join(QuizAttempt, QuizAnswer.attempt_id == QuizAttempt.id)
            .join(QuizQuestion, QuizAnswer.question_id == QuizQuestion.id)
            .join(Quiz, QuizAttempt.quiz_id == Quiz.id)
            .order_by(QuizAnswer.created_at.asc())
        )
        rows = (await session.execute(stmt)).all()

        for ans, attempt, question, quiz in rows:
            summary.total_quiz_answers += 1
            key = (attempt.user_id, ans.attempt_id, ans.question_id)
            if key in existing_keys:
                summary.already_present += 1
                continue

            topic = question.topic or quiz.topic
            module = question.module or quiz.module
            can_map = quiz.subject_id is not None and is_usable_topic(topic)

            if dry_run:
                summary.would_insert += 1
                if can_map:
                    summary.mapped_to_concept += 1
                else:
                    summary.unmapped_concept += 1
                existing_keys.add(key)
                continue

            event = await record_answer_event(
                user_id=attempt.user_id,
                subject_id=quiz.subject_id,
                question_id=ans.question_id,
                quiz_attempt_id=ans.attempt_id,
                source="LEGACY",
                score=ans.score,
                is_correct=ans.is_correct,
                grader="LEGACY",
                grader_model=None,
                created_at=ans.created_at,
                module=module,
                topic=topic,
                db=session,
            )
            if event is not None:
                summary.inserted += 1
                if event.concept_id is not None:
                    summary.mapped_to_concept += 1
                else:
                    summary.unmapped_concept += 1
                existing_keys.add(key)

        return summary

    if db is not None:
        return await _run(db)

    async with async_session_factory() as session:
        summary = await _run(session)
        if not dry_run:
            await session.commit()
        return summary


def print_summary(summary: BackfillSummary) -> None:
    mode = "DRY-RUN" if summary.dry_run else "APPLY"
    print(f"=== AnswerEvent Legacy Backfill ({mode}) ===")
    print(f"Total QuizAnswer rows inspected : {summary.total_quiz_answers}")
    print(f"Already present (skipped)       : {summary.already_present}")
    if summary.dry_run:
        print(f"Would insert                    : {summary.would_insert}")
    else:
        print(f"Inserted                        : {summary.inserted}")
    print(f"Mapped to concept               : {summary.mapped_to_concept}")
    print(f"Without concept                 : {summary.unmapped_concept}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill QuizAnswer rows into answer_events as LEGACY.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect rows and report counts without modifying the database.",
    )
    args = parser.parse_args()
    from scripts._target_guard import guard_target

    guard_target(write=not args.dry_run)
    summary = asyncio.run(backfill_answer_events(dry_run=args.dry_run))
    print_summary(summary)


if __name__ == "__main__":
    main()
