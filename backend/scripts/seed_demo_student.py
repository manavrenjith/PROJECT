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
from app.db.models.pyq_item import PyqItem  # noqa: E402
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
DEFAULT_DEMO_SUBJECT_CODE = "DEMO101"
SYNTHETIC_PAPER_PREFIX = "DEMO-SYNTHETIC"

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


async def _seed_synthetic_pyq_items(
    session: AsyncSession,
    subj: Subject,
    concepts: List[Concept],
) -> int:
    """Seed uneven synthetic REVIEWED pyq_items across 4 DEMO-SYNTHETIC papers for DEMO* subjects."""
    if not subj.code.upper().startswith("DEMO"):
        return 0

    by_key = {c.canonical_key.lower(): c for c in concepts}
    # Uneven marks schedule across 4 papers (2021..2024) -> ~23 items, weights_confidence='high'
    blueprint: List[Tuple[int, str, str, str, int, str]] = [
        # (year, q_no, sub_part, canonical_key, marks, part)
        (2021, "Q1", "a", "a star search", 3, "A"),
        (2021, "Q2", "a", "heuristic admissibility", 8, "B"),
        (2021, "Q3", "a", "alpha beta pruning", 12, "B"),
        (2021, "Q4", "a", "propositional resolution", 6, "B"),
        (2021, "Q5", "a", "bayesian networks", 10, "B"),
        (2021, "Q6", "a", "decision tree learning", 8, "B"),
        (2022, "Q1", "a", "first order logic", 3, "A"),
        (2022, "Q2", "a", "heuristic admissibility", 8, "B"),
        (2022, "Q3", "a", "alpha beta pruning", 12, "B"),
        (2022, "Q4", "a", "constraint satisfaction", 6, "B"),
        (2022, "Q5", "a", "bayesian networks", 10, "B"),
        (2022, "Q6", "a", "decision tree learning", 8, "B"),
        (2023, "Q1", "a", "a star search", 3, "A"),
        (2023, "Q2", "a", "heuristic admissibility", 8, "B"),
        (2023, "Q3", "a", "alpha beta pruning", 10, "B"),
        (2023, "Q4", "a", "propositional resolution", 6, "B"),
        (2023, "Q5", "a", "bayesian networks", 8, "B"),
        (2024, "Q1", "a", "first order logic", 3, "A"),
        (2024, "Q2", "a", "heuristic admissibility", 8, "B"),
        (2024, "Q3", "a", "alpha beta pruning", 12, "B"),
        (2024, "Q4", "a", "constraint satisfaction", 6, "B"),
        (2024, "Q5", "a", "propositional resolution", 6, "B"),
        (2024, "Q6", "a", "bayesian networks", 10, "B"),
        (2024, "Q7", "a", "decision tree learning", 8, "B"),
    ]

    existing_rows = (
        await session.execute(
            select(PyqItem.exam_year, PyqItem.exam_session, PyqItem.question_no, PyqItem.sub_part)
            .where(PyqItem.subject_id == subj.id)
        )
    ).all()
    existing_keys = {(y, s or "", q, sp or "") for y, s, q, sp in existing_rows}

    inserted = 0
    for year, q_no, sub_part, c_key, marks, part in blueprint:
        ident = (year, "DEC", q_no, sub_part)
        if ident in existing_keys:
            continue
        concept = by_key.get(c_key)
        if concept is None:
            continue
        session.add(
            PyqItem(
                subject_id=subj.id,
                concept_id=concept.id,
                exam_year=year,
                exam_session="DEC",
                paper_code=f"{SYNTHETIC_PAPER_PREFIX}-{year}",
                part=part,
                module=concept.module,
                question_no=q_no,
                sub_part=sub_part,
                marks=marks,
                question_text=f"[{SYNTHETIC_PAPER_PREFIX}] Synthetic exam item covering {concept.topic} ({marks} marks).",
                review_status="REVIEWED",
                reviewed_by=SYNTHETIC_PAPER_PREFIX.lower(),
            )
        )
        existing_keys.add(ident)
        inserted += 1

    if inserted:
        await session.flush()
    return inserted


async def seed_demo_students(
    session: AsyncSession,
    *,
    count: int = 2,
    subject_code: str = DEFAULT_DEMO_SUBJECT_CODE,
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
            name="Demo Adaptive Foundations (Synthetic)",
            branch="CSE",
            semester="S7",
            description="Dedicated synthetic demo subject for local scheduler/smoke runs (never real coursework).",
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

    pyq_items_inserted = await _seed_synthetic_pyq_items(session, subj, existing_concepts)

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
        "pyq_items_inserted": pyq_items_inserted,
    }


async def _ensure_demo_user_with_profile(
    session: AsyncSession,
    *,
    username: str,
    branch: str,
    semester: str,
) -> User:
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
                branch=branch,
                active_semester=semester,
                total_points=0,
                current_streak=0,
            )
        )
        await session.flush()
    else:
        prof = (
            await session.execute(
                select(StudentProfile).where(StudentProfile.user_id == user.id)
            )
        ).scalar_one_or_none()
        if prof is None:
            session.add(
                StudentProfile(
                    user_id=user.id,
                    branch=branch,
                    active_semester=semester,
                    total_points=0,
                    current_streak=0,
                )
            )
            await session.flush()
        else:
            prof.branch = branch
            prof.active_semester = semester
    return user


async def seed_prepared_and_fresh_demo_accounts(
    session: AsyncSession,
    *,
    subject_code: str,
    seed: int = 2026,
    now: Optional[datetime] = None,
) -> Dict[str, object]:
    """Create dev-only `demo_prepared` (6 weeks synthetic history) and `demo_fresh` (0 events)."""
    rng = random.Random(seed)
    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)

    norm_code = subject_code.strip().upper()
    subj = (
        await session.execute(select(Subject).where(Subject.code == norm_code))
    ).scalar_one_or_none()
    if subj is None:
        raise ValueError(
            f"Subject '{norm_code}' not found. Import syllabus concepts first."
        )

    concepts = list(
        (
            await session.execute(
                select(Concept)
                .where(Concept.subject_id == subj.id)
                .order_by(Concept.module.asc(), Concept.canonical_key.asc())
            )
        )
        .scalars()
        .all()
    )
    if not concepts:
        raise ValueError(f"Subject '{norm_code}' has no concepts to seed.")

    branch = subj.branch or "CSE"
    semester = subj.semester or "S3"

    fresh_user = await _ensure_demo_user_with_profile(
        session, username="demo_fresh", branch=branch, semester=semester
    )
    prepared_user = await _ensure_demo_user_with_profile(
        session, username="demo_prepared", branch=branch, semester=semester
    )

    existing_cnt = (
        await session.execute(
            select(func.count(AnswerEvent.id)).where(
                AnswerEvent.user_id == prepared_user.id,
                AnswerEvent.subject_id == subj.id,
            )
        )
    ).scalar_one()

    events_inserted = 0
    concepts_covered = set()
    if existing_cnt == 0:
        model = BktForgetPredictor(params=TRUE_MATCHING_PARAMS)
        state = model.new_state()

        # Schedule 6 weeks (42 days) covering every concept at least 3 times:
        # - Modules 1 & 2: strong (~85-92% correct, rare hints, spread through recent days)
        # - Module 3: moderate (~60% correct, occasional hints)
        # - Modules 4 & 5: weak (~28-35% correct, frequent hints, older timestamps to trigger forgetting)
        schedule: List[Tuple[Concept, float]] = []
        t_start = (now_dt - timedelta(days=42)).timestamp()
        t_end = now_dt.timestamp() - 3600.0
        span = t_end - t_start

        for c in concepts:
            mod = (c.module or "").strip()
            if mod in {"Module 1", "Module 2"}:
                n_obs = 4
                # Spread across the 6 weeks including recent week
                fracs = [0.10, 0.38, 0.70, 0.94]
            elif mod == "Module 3":
                n_obs = 4
                fracs = [0.15, 0.42, 0.68, 0.85]
            else:
                # Modules 4 & 5: mostly earlier (forgetting) with one recent miss/review
                n_obs = 3
                fracs = [0.05, 0.25, 0.55]
            for fr in fracs[:n_obs]:
                jitter = rng.uniform(-0.03, 0.03)
                ts = max(t_start, min(t_end, t_start + (fr + jitter) * span))
                schedule.append((c, ts))

        schedule.sort(key=lambda pair: pair[1])
        for step, (concept, ts) in enumerate(schedule):
            mod = (concept.module or "").strip()
            ckey = f"{subj.id}:{concept.canonical_key}"
            p_pred = model.predict(state, ckey, ts)

            if mod in {"Module 1", "Module 2"}:
                is_corr = rng.random() < max(0.85, p_pred)
                hints_used = 1 if (not is_corr and rng.random() < 0.3) else 0
            elif mod == "Module 3":
                is_corr = rng.random() < (0.60 if step % 2 == 0 else p_pred)
                hints_used = 1 if rng.random() < 0.35 else 0
            else:
                is_corr = rng.random() < min(0.35, p_pred * 0.7)
                hints_used = rng.choice((1, 2)) if rng.random() < 0.65 else 0

            score = 1.0 if is_corr else 0.0
            confidence = rng.choice((4, 5)) if is_corr else rng.choice((1, 2, 3))
            obs = AnswerObs(
                student=str(prepared_user.id),
                concept=ckey,
                t=ts,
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
                    user_id=prepared_user.id,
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
                    created_at=datetime.fromtimestamp(ts, tz=timezone.utc),
                )
            )
            events_inserted += 1
            concepts_covered.add(concept.canonical_key)

    await session.flush()
    return {
        "subject_code": subj.code,
        "subject_id": str(subj.id),
        "branch": branch,
        "semester": semester,
        "demo_users": [prepared_user.email, fresh_user.email],
        "demo_password": DEMO_USER_PASSWORD,
        "events_inserted": events_inserted,
        "concepts_covered": len(concepts_covered) if events_inserted else len(concepts),
        "pyq_items_inserted": 0,
    }


async def _async_main(
    count: int,
    subject_code: str,
    seed: int,
    *,
    prepared_and_fresh: bool = False,
) -> Dict[str, object]:
    async with async_session_factory() as session:
        if prepared_and_fresh:
            summary = await seed_prepared_and_fresh_demo_accounts(
                session, subject_code=subject_code, seed=seed
            )
        else:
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
    parser.add_argument("--subject-code", default=DEFAULT_DEMO_SUBJECT_CODE, help="Subject code to seed (default DEMO101).")
    parser.add_argument(
        "--prepared-and-fresh",
        action="store_true",
        help="Seed demo_prepared@demo.padam.invalid (6 weeks synthetic history) and demo_fresh@demo.padam.invalid (0 events).",
    )
    parser.add_argument("--seed", type=int, default=2026, help="PRNG seed.")
    args = parser.parse_args()

    if not args.prepared_and_fresh and not args.subject_code.strip().upper().startswith("DEMO"):
        print(
            f"SAFETY REFUSAL: Standard demo seeder requires a DEMO* subject code unless --prepared-and-fresh is passed (got {args.subject_code!r}).",
            file=sys.stderr,
        )
        return 1

    settings = get_settings()
    try:
        from scripts._target_guard import guard_target

        guard_target(
            database_url=settings.DATABASE_URL,
            write=args.i_know_this_is_dev,
            app_env=settings.APP_ENV,
        )
        assert_dev_database(
            settings.DATABASE_URL,
            i_know_this_is_dev=args.i_know_this_is_dev,
            app_env=settings.APP_ENV,
        )
    except RuntimeError as exc:
        print(f"SAFETY REFUSAL: {exc}", file=sys.stderr)
        return 1

    summary = asyncio.run(
        _async_main(
            args.count,
            args.subject_code,
            args.seed,
            prepared_and_fresh=args.prepared_and_fresh,
        )
    )
    print(
        "SYNTHETIC DEMO DATA SEEDED (NEVER REPORT AS REAL EVALUATION RESULTS):\n"
        f"  Subject:   {summary['subject_code']} ({summary['subject_id']})\n"
        f"  Users:     {summary['demo_users']}\n"
        f"  Password:  {summary['demo_password']} (DEV-ONLY synthetic demo credential)\n"
        f"  PYQ items: {summary['pyq_items_inserted']} new ({SYNTHETIC_PAPER_PREFIX} papers)\n"
        f"  Events:    {summary['events_inserted']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
