"""Seed clearly labelled synthetic demo student(s) into a DEV database only.

WARNING: Demo student histories created by this script are SYNTHETIC and must NEVER
be reported as real student evaluation results. Demo accounts use the reserved
``@demo.padam.invalid`` email suffix and are excluded by default from research
loaders and replay/evaluation scripts.

Usage:
    cd backend
    python -m scripts.seed_demo_student --i-know-this-is-dev [--count 2] [--subject-code CST401]
"""

import argparse
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
import random
import sys
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.models.answer_event import AnswerEvent  # noqa: E402
from app.db.models.concept import Concept  # noqa: E402
from app.db.models.student_profile import StudentProfile  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.models.user import User  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.learner.db import DEMO_EMAIL_SUFFIX  # noqa: E402
from app.learner.events import AnswerObs  # noqa: E402
from app.learner.models.bkt_forget import BktForgetPredictor  # noqa: E402
from app.learner.synthetic import (  # noqa: E402
    TRUE_MATCHING_PARAMS,
    _sample_irregular_gap_seconds,
)

_FORBIDDEN_DB_SUBSTRINGS = (
    "supabase",
    "rds.amazonaws",
    "neon.tech",
    "render.com",
    "railway.app",
    "herokuapp",
    "cloudsql",
    "azure",
    "production",
    "prod",
)
_ALLOWED_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "postgres", "db"}
DEMO_USER_PASSWORD = "DemoOnlyPass123!"  # Dev-only password for synthetic demo accounts

DEFAULT_DEMO_CONCEPTS: Tuple[Tuple[str, str], ...] = (
    ("Module 1", "A Star Search"),
    ("Module 1", "Heuristic Admissibility"),
    ("Module 2", "Alpha Beta Pruning"),
    ("Module 2", "Constraint Satisfaction"),
    ("Module 3", "Propositional Resolution"),
    ("Module 3", "First Order Logic"),
    ("Module 4", "Bayesian Networks"),
    ("Module 5", "Decision Tree Learning"),
)


def assert_dev_database(
    database_url: str,
    *,
    i_know_this_is_dev: bool,
    app_env: Optional[str] = None,
) -> None:
    """Refuse to run unless --i-know-this-is-dev is passed and DB URL is clearly non-production."""
    if not i_know_this_is_dev:
        raise RuntimeError(
            "Refusing to seed demo data without explicit --i-know-this-is-dev flag."
        )

    env_norm = (app_env or "").strip().lower()
    if env_norm in {"production", "prod", "staging"}:
        raise RuntimeError(
            f"Refusing to seed demo data when APP_ENV='{app_env}'."
        )

    url_clean = (database_url or "").strip()
    if not url_clean:
        raise RuntimeError("Refusing to seed demo data: DATABASE_URL is empty.")

    url_lower = url_clean.lower()
    for bad in _FORBIDDEN_DB_SUBSTRINGS:
        if bad in url_lower:
            raise RuntimeError(
                f"Refusing to seed demo data: DATABASE_URL contains forbidden production/cloud token '{bad}'."
            )

    if url_lower.startswith("sqlite"):
        return

    parsed = urlparse(url_clean.replace("+asyncpg", "").replace("+psycopg", ""))
    host = (parsed.hostname or "").strip().lower()
    if host not in _ALLOWED_LOCAL_HOSTS:
        raise RuntimeError(
            f"Refusing to seed demo data against non-local database host '{host or '<empty>'}'."
        )


async def seed_demo_students(
    session: AsyncSession,
    *,
    count: int = 2,
    subject_code: str = "CST401",
    seed: int = 2026,
    now: Optional[datetime] = None,
) -> Dict[str, object]:
    """Create labelled @demo.padam.invalid student(s) with multi-week synthetic AnswerEvents."""
    rng = random.Random(seed)
    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)

    # 1. Ensure subject and concepts exist
    subj = (
        await session.execute(select(Subject).where(Subject.code == subject_code.upper()))
    ).scalar_one_or_none()
    if subj is None:
        subj = Subject(
            code=subject_code.upper(),
            name="Artificial Intelligence (Demo)",
            branch="CSE",
            semester="S7",
            description="Synthetic demo subject seeded for local development.",
        )
        session.add(subj)
        await session.flush()

    existing_concepts = list(
        (
            await session.execute(
                select(Concept)
                .where(Concept.subject_id == subj.id)
                .order_by(Concept.canonical_key.asc())
            )
        )
        .scalars()
        .all()
    )
    if not existing_concepts:
        for mod, topic in DEFAULT_DEMO_CONCEPTS:
            c = Concept(
                subject_id=subj.id,
                module=mod,
                topic=topic,
                canonical_key=topic.lower(),
            )
            session.add(c)
            existing_concepts.append(c)
        await session.flush()

    created_emails: List[str] = []
    events_inserted = 0
    model = BktForgetPredictor(params=TRUE_MATCHING_PARAMS)

    for idx in range(1, max(1, count) + 1):
        username = f"demo_student_{idx}"
        email = f"{username}{DEMO_EMAIL_SUFFIX}"

        user = (
            await session.execute(select(User).where(User.email == email))
        ).scalar_one_or_none()
        if user is None:
            user = User(
                username=username,
                email=email,
                password_hash=hash_password(DEMO_USER_PASSWORD),
                role="student",
                is_active=True,
                is_verified=True,
            )
            session.add(user)
            await session.flush()
            session.add(
                StudentProfile(
                    user_id=user.id,
                    branch=subj.branch or "CSE",
                    active_semester=subj.semester or "S7",
                    total_points=0,
                    current_streak=0,
                )
            )
            await session.flush()

        existing_cnt = (
            await session.execute(
                select(func.count(AnswerEvent.id)).where(
                    AnswerEvent.user_id == user.id,
                    AnswerEvent.subject_id == subj.id,
                )
            )
        ).scalar_one()
        if existing_cnt > 0:
            created_emails.append(email)
            continue

        # Partition concepts into strong (first half) and weak/forgotten (second half)
        split = max(1, len(existing_concepts) // 2)
        strong_concepts = existing_concepts[:split]
        weak_concepts = existing_concepts[split:] or existing_concepts

        state = model.new_state()
        t_cursor = (now_dt - timedelta(days=28)).timestamp()
        t_end = now_dt.timestamp() - 3600.0

        # Build ~4 weeks of irregular practice using synthetic generator spacing + M1 dynamics
        step = 0
        while t_cursor < t_end and step < 48:
            is_strong_turn = (step % 3 != 0)
            target_pool = strong_concepts if is_strong_turn else weak_concepts
            concept = rng.choice(target_pool)
            ckey = f"{subj.id}:{concept.canonical_key}"

            p_pred = model.predict(state, ckey, t_cursor)
            # Bias strong concepts upward and weak concepts downward to guarantee realistic contrast
            if concept in strong_concepts:
                is_corr = rng.random() < max(0.78, p_pred)
            else:
                is_corr = rng.random() < min(0.38, p_pred)

            score = 1.0 if is_corr else 0.0
            hints_used = 1 if (not is_strong_turn and rng.random() < 0.35) else (2 if rng.random() < 0.08 else 0)
            confidence = (
                rng.choice((4, 5)) if is_corr and rng.random() < 0.8 else rng.choice((1, 2, 3))
            )

            obs = AnswerObs(
                student=str(user.id),
                concept=ckey,
                t=t_cursor,
                score=score,
                correct=is_corr,
                hints_used=hints_used,
                source="EXAM_PRACTICE" if step % 4 == 0 else "QUIZ",
                grader="DETERMINISTIC",
            )
            state = model.update(state, obs)

            session.add(
                AnswerEvent(
                    id=uuid.uuid4(),
                    user_id=user.id,
                    subject_id=subj.id,
                    concept_id=concept.id,
                    source=obs.source,
                    score=score,
                    is_correct=is_corr,
                    response_ms=rng.randint(2500, 18000),
                    hints_used=hints_used,
                    max_hint_level=hints_used,
                    confidence=confidence,
                    grader=obs.grader,
                    created_at=datetime.fromtimestamp(t_cursor, tz=timezone.utc),
                )
            )
            events_inserted += 1
            step += 1

            gap = _sample_irregular_gap_seconds(rng)
            # Scale gap slightly so 45-48 steps span ~24-28 days cleanly
            t_cursor += min(gap, 2.5 * 86400.0) * 0.35

        created_emails.append(email)

    await session.flush()
    return {
        "subject_code": subj.code,
        "subject_id": str(subj.id),
        "demo_users": created_emails,
        "demo_password": DEMO_USER_PASSWORD,
        "events_inserted": events_inserted,
    }


async def _async_main(count: int, subject_code: str, seed: int) -> Dict[str, object]:
    async with async_session_factory() as session:
        summary = await seed_demo_students(
            session, count=count, subject_code=subject_code, seed=seed
        )
        await session.commit()
        return summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Seed synthetic @demo.padam.invalid demo students into a DEV database only."
    )
    parser.add_argument(
        "--i-know-this-is-dev",
        action="store_true",
        help="Required safety acknowledgement confirming the target database is a DEV database.",
    )
    parser.add_argument("--count", type=int, default=2, help="Number of demo students to ensure.")
    parser.add_argument("--subject-code", default="CST401", help="Target subject code.")
    parser.add_argument("--seed", type=int, default=2026, help="PRNG seed.")
    args = parser.parse_args()

    settings = get_settings()
    try:
        assert_dev_database(
            settings.DATABASE_URL,
            i_know_this_is_dev=args.i_know_this_is_dev,
            app_env=settings.APP_ENV,
        )
    except RuntimeError as exc:
        print(f"SAFETY REFUSAL: {exc}", file=sys.stderr)
        return 1

    summary = asyncio.run(_async_main(args.count, args.subject_code, args.seed))
    print(
        "SYNTHETIC DEMO DATA SEEDED (NEVER REPORT AS REAL EVALUATION RESULTS):\n"
        f"  Subject:  {summary['subject_code']} ({summary['subject_id']})\n"
        f"  Users:    {summary['demo_users']}\n"
        f"  Password: {summary['demo_password']} (DEV-ONLY synthetic demo credential)\n"
        f"  Events:   {summary['events_inserted']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
