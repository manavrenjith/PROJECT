import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Optional
from sqlalchemy import select, text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models.answer_event import AnswerEvent
from app.db.session import async_session_factory
from app.services.concepts import is_usable_topic, resolve_concept

logger = logging.getLogger("app.services.answer_events")

VALID_SOURCES = {"QUIZ", "EXAM_PRACTICE", "PYQ_PRACTICE", "DAILY_TASK", "TUTOR", "LEGACY"}
VALID_GRADERS = {"DETERMINISTIC", "RULE", "LLM", "HUMAN", "LEGACY"}


def extract_targeted_concept_id(question_obj: Any) -> Optional[uuid.UUID]:
    """Extract deterministic targeted_concept_id from a QuizQuestion's metadata_json if present."""
    if question_obj is None:
        return None
    meta = (
        question_obj.get("metadata_json")
        if isinstance(question_obj, dict)
        else getattr(question_obj, "metadata_json", None)
    )
    if not isinstance(meta, dict):
        return None
    raw = meta.get("targeted_concept_id")
    if raw is None or raw == "":
        return None
    if isinstance(raw, uuid.UUID):
        return raw
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError):
        return None


def map_evaluated_by_to_grader(evaluated_by: Optional[str]) -> str:
    """Map QuizAnswer.evaluated_by values to AnswerEvent.grader enum values."""
    val = (evaluated_by or "").strip().upper()
    if val in VALID_GRADERS:
        return val
    return "DETERMINISTIC"


def map_quiz_type_to_source(quiz_type: Optional[str]) -> str:
    """Map Quiz.quiz_type values to AnswerEvent.source enum values."""
    qt = (quiz_type or "").strip().upper()
    if qt == "PYQ_PRACTICE":
        return "PYQ_PRACTICE"
    if qt == "EXAM_PRACTICE":
        return "EXAM_PRACTICE"
    if qt in ("DAILY_TASK_VERIFICATION", "DAILY_TASK"):
        return "DAILY_TASK"
    return "QUIZ"


async def _persist_answer_event(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    subject_id: Optional[uuid.UUID],
    concept_id: Optional[uuid.UUID],
    question_id: Optional[uuid.UUID],
    bank_item_id: Optional[uuid.UUID] = None,
    quiz_attempt_id: Optional[uuid.UUID],
    source: str,
    score: float,
    is_correct: bool,
    response_ms: Optional[int],
    hints_used: int,
    max_hint_level: int,
    confidence: Optional[int],
    grader: str,
    grader_model: Optional[str],
    created_at: datetime,
    module: Optional[str | int],
    topic: Optional[str],
) -> AnswerEvent:
    async with session.begin_nested():
        resolved_concept_id = concept_id
        if resolved_concept_id is None and subject_id is not None and is_usable_topic(topic):
            concept = await resolve_concept(
                subject_id=subject_id,
                module=module,
                topic=topic,
                db=session,
            )
            if concept is not None:
                resolved_concept_id = concept.id

        if quiz_attempt_id is not None and question_id is not None:
            existing_stmt = select(AnswerEvent).where(
                AnswerEvent.user_id == user_id,
                AnswerEvent.quiz_attempt_id == quiz_attempt_id,
                AnswerEvent.question_id == question_id,
            )
            existing = (await session.execute(existing_stmt)).scalar_one_or_none()
            if existing is not None:
                return existing

            bind = session.get_bind()
            dialect_name = bind.dialect.name if bind is not None else ""
            new_id = uuid.uuid4()

            if dialect_name in ("sqlite", "postgresql"):
                insert_fn = sqlite.insert if dialect_name == "sqlite" else postgresql.insert
                stmt = (
                    insert_fn(AnswerEvent)
                    .values(
                        id=new_id,
                        user_id=user_id,
                        subject_id=subject_id,
                        concept_id=resolved_concept_id,
                        question_id=question_id,
                        bank_item_id=bank_item_id,
                        quiz_attempt_id=quiz_attempt_id,
                        source=source,
                        score=score,
                        is_correct=is_correct,
                        response_ms=response_ms,
                        hints_used=hints_used,
                        max_hint_level=max_hint_level,
                        confidence=confidence,
                        grader=grader,
                        grader_model=grader_model,
                        created_at=created_at,
                    )
                    .on_conflict_do_nothing(
                        index_elements=["user_id", "quiz_attempt_id", "question_id"],
                        index_where=text("quiz_attempt_id IS NOT NULL AND question_id IS NOT NULL"),
                    )
                )
                await session.execute(stmt)
                return (await session.execute(existing_stmt)).scalar_one()

            event = AnswerEvent(
                id=new_id,
                user_id=user_id,
                subject_id=subject_id,
                concept_id=resolved_concept_id,
                question_id=question_id,
                bank_item_id=bank_item_id,
                quiz_attempt_id=quiz_attempt_id,
                source=source,
                score=score,
                is_correct=is_correct,
                response_ms=response_ms,
                hints_used=hints_used,
                max_hint_level=max_hint_level,
                confidence=confidence,
                grader=grader,
                grader_model=grader_model,
                created_at=created_at,
            )
            try:
                async with session.begin_nested():
                    session.add(event)
                    await session.flush()
                return event
            except IntegrityError:
                return (await session.execute(existing_stmt)).scalar_one()

        event = AnswerEvent(
            id=uuid.uuid4(),
            user_id=user_id,
            subject_id=subject_id,
            concept_id=resolved_concept_id,
            question_id=question_id,
            bank_item_id=bank_item_id,
            quiz_attempt_id=quiz_attempt_id,
            source=source,
            score=score,
            is_correct=is_correct,
            response_ms=response_ms,
            hints_used=hints_used,
            max_hint_level=max_hint_level,
            confidence=confidence,
            grader=grader,
            grader_model=grader_model,
            created_at=created_at,
        )
        session.add(event)
        await session.flush()
        return event


async def record_answer_event(
    *,
    user_id: uuid.UUID,
    source: str,
    score: float,
    is_correct: bool,
    grader: str,
    subject_id: Optional[uuid.UUID] = None,
    concept_id: Optional[uuid.UUID] = None,
    question_id: Optional[uuid.UUID] = None,
    bank_item_id: Optional[uuid.UUID] = None,
    quiz_attempt_id: Optional[uuid.UUID] = None,
    response_ms: Optional[int] = None,
    hints_used: int = 0,
    max_hint_level: int = 0,
    confidence: Optional[int] = None,
    grader_model: Optional[str] = None,
    created_at: Optional[datetime] = None,
    module: Optional[str | int] = None,
    topic: Optional[str] = None,
    db: Optional[AsyncSession] = None,
) -> Optional[AnswerEvent]:
    """Record an AnswerEvent idempotently on (user_id, quiz_attempt_id, question_id).

    Uses a savepoint so callers can safely log events without aborting an outer transaction.
    Returns None when ENABLE_ANSWER_EVENT_LOGGING is disabled.
    """
    settings = get_settings()
    if not settings.ENABLE_ANSWER_EVENT_LOGGING:
        return None

    norm_source = source.strip().upper()
    if norm_source not in VALID_SOURCES:
        raise ValueError(f"Invalid answer event source: '{source}'")

    norm_grader = grader.strip().upper()
    if norm_grader not in VALID_GRADERS:
        raise ValueError(f"Invalid answer event grader: '{grader}'")

    clamped_score = max(0.0, min(1.0, float(score)))
    if confidence is not None and not (1 <= int(confidence) <= 5):
        raise ValueError(f"confidence must be between 1 and 5, got {confidence}")

    event_time = created_at or datetime.now(timezone.utc)

    kwargs = dict(
        user_id=user_id,
        subject_id=subject_id,
        concept_id=concept_id,
        question_id=question_id,
        bank_item_id=bank_item_id,
        quiz_attempt_id=quiz_attempt_id,
        source=norm_source,
        score=clamped_score,
        is_correct=bool(is_correct),
        response_ms=response_ms,
        hints_used=max(0, int(hints_used)),
        max_hint_level=max(0, int(max_hint_level)),
        confidence=int(confidence) if confidence is not None else None,
        grader=norm_grader,
        grader_model=grader_model,
        created_at=event_time,
        module=module,
        topic=topic,
    )

    if db is not None:
        return await _persist_answer_event(db, **kwargs)

    async with async_session_factory() as session:
        event = await _persist_answer_event(session, **kwargs)
        await session.commit()
        return event
