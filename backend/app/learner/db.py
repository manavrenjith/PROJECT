"""SQLAlchemy data loader for offline learner evaluation.

This is the ONLY module in ``app.learner`` allowed to touch SQLAlchemy or app DB models.
Student identifiers are strictly one-way hashed (SHA-256 with configurable salt) before
any ``AnswerObs`` object leaves this module.
"""

import asyncio
from collections import defaultdict
from datetime import datetime
import hashlib
from typing import Dict, List, Optional, Sequence, Union
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.models.answer_event import AnswerEvent
from app.db.models.concept import Concept
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.learner.events import AnswerObs


DEMO_EMAIL_SUFFIX: str = "@demo.padam.invalid"


def hash_student_id(user_id: Union[uuid.UUID, str], salt: str) -> str:
    """Return a deterministic one-way SHA-256 hex digest for a student user_id."""
    payload = f"{salt}:{str(user_id)}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _normalize_list(values: Optional[Union[str, Sequence[str]]]) -> Optional[List[str]]:
    if values is None:
        return None
    if isinstance(values, str):
        items = [v.strip().upper() for v in values.split(",") if v.strip()]
    else:
        items = [str(v).strip().upper() for v in values if str(v).strip()]
    return items or None


async def load_answer_observations(
    *,
    db: Optional[AsyncSession] = None,
    sources: Optional[Union[str, Sequence[str]]] = None,
    graders: Optional[Union[str, Sequence[str]]] = None,
    subject_id: Optional[uuid.UUID] = None,
    subject_code: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    min_events_per_student: int = 1,
    require_concept: bool = True,
    include_demo: bool = False,
    salt: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> Dict[str, List[AnswerObs]]:
    """Load AnswerEvent rows joined to concepts and users as anonymised AnswerObs per student.

    Excludes synthetic demo accounts (email ending in ``@demo.padam.invalid``) by default
    unless ``include_demo=True`` is explicitly passed.
    """
    cfg = settings or get_settings()
    effective_salt = salt if salt is not None else cfg.LEARNER_HASH_SALT

    norm_sources = _normalize_list(sources)
    norm_graders = _normalize_list(graders)
    norm_subject_code = subject_code.strip().upper() if subject_code else None
    min_events = max(1, int(min_events_per_student))

    async def _run(session: AsyncSession) -> Dict[str, List[AnswerObs]]:
        if require_concept:
            stmt = (
                select(AnswerEvent, Concept, User)
                .join(User, AnswerEvent.user_id == User.id)
                .join(Concept, AnswerEvent.concept_id == Concept.id)
            )
        else:
            stmt = (
                select(AnswerEvent, Concept, User)
                .join(User, AnswerEvent.user_id == User.id)
                .outerjoin(Concept, AnswerEvent.concept_id == Concept.id)
            )

        if norm_subject_code is not None:
            stmt = stmt.join(Subject, AnswerEvent.subject_id == Subject.id).where(
                Subject.code == norm_subject_code
            )
        if subject_id is not None:
            stmt = stmt.where(AnswerEvent.subject_id == subject_id)
        if norm_sources is not None:
            stmt = stmt.where(AnswerEvent.source.in_(norm_sources))
        if norm_graders is not None:
            stmt = stmt.where(AnswerEvent.grader.in_(norm_graders))
        if start_date is not None:
            stmt = stmt.where(AnswerEvent.created_at >= start_date)
        if end_date is not None:
            stmt = stmt.where(AnswerEvent.created_at <= end_date)
        if not include_demo:
            stmt = stmt.where(~func.lower(User.email).endswith(DEMO_EMAIL_SUFFIX))

        stmt = stmt.order_by(AnswerEvent.created_at.asc(), AnswerEvent.id.asc())
        rows = (await session.execute(stmt)).all()

        grouped: Dict[str, List[AnswerObs]] = defaultdict(list)
        for ae, concept, user in rows:
            hashed_student = hash_student_id(user.id, effective_salt)
            if concept is not None:
                concept_key = f"{concept.subject_id}:{concept.canonical_key}"
            else:
                concept_key = f"{ae.subject_id or 'none'}:__unmapped__"

            clamped_score = max(0.0, min(1.0, float(ae.score)))
            obs = AnswerObs(
                student=hashed_student,
                concept=concept_key,
                t=float(ae.created_at.timestamp()),
                score=clamped_score,
                correct=bool(ae.is_correct),
                hints_used=max(0, int(ae.hints_used)),
                source=str(ae.source),
                grader=str(ae.grader),
            )
            grouped[hashed_student].append(obs)

        return {
            stu: obs_list
            for stu, obs_list in grouped.items()
            if len(obs_list) >= min_events
        }

    if db is not None:
        return await _run(db)

    async with async_session_factory() as session:
        return await _run(session)


def load_answer_observations_sync(**kwargs) -> Dict[str, List[AnswerObs]]:
    """Synchronous convenience wrapper around ``load_answer_observations``."""
    return asyncio.run(load_answer_observations(**kwargs))
