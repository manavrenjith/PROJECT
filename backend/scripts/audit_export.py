"""Export a de-identified random sample of recent AnswerEvents for human audit (Part D).

Excludes @demo.padam.invalid accounts, hashes student IDs with LEARNER_HASH_SALT,
never exports emails or names, and writes blank labeller columns alongside candidate
concepts for 2-person blind auditing.

Usage:
    cd backend
    python -m scripts.audit_export --n 100 --seed 42 --output ../evaluation/audit/audit_sample_42.csv
"""

import argparse
import asyncio
import csv
from pathlib import Path
import random
import sys
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import Settings, get_settings  # noqa: E402
from app.db.models.answer_event import AnswerEvent  # noqa: E402
from app.db.models.concept import Concept  # noqa: E402
from app.db.models.quiz import QuizAnswer, QuizQuestion  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.models.user import User  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.learner.db import DEMO_EMAIL_SUFFIX, hash_student_id  # noqa: E402


AUDIT_EXPORT_COLUMNS: List[str] = [
    "sample_id",
    "event_id",
    "student_hash",
    "subject_code",
    "module",
    "source",
    "question_type",
    "stem",
    "student_answer",
    "expected_answer",
    "system_score",
    "system_is_correct",
    "assigned_concept",
    "assigned_concept_key",
    "candidate_concepts",
    "concept_correct",
    "correct_concept",
    "answer_correct_human",
    "labeller_name",
]


async def export_audit_sample(
    session: AsyncSession,
    *,
    output_path: Path,
    n: int = 100,
    seed: int = 42,
    subject_code: Optional[str] = None,
    include_demo: bool = False,
    salt: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Sample up to `n` recent AnswerEvents cleanly without PII and write CSV."""
    cfg = settings or get_settings()
    effective_salt = salt if salt is not None else cfg.LEARNER_HASH_SALT

    output_path.parent.mkdir(parents=True, exist_ok=True)

    stmt = (
        select(
            AnswerEvent.id,
            AnswerEvent.user_id,
            AnswerEvent.subject_id,
            AnswerEvent.concept_id,
            AnswerEvent.question_id,
            AnswerEvent.quiz_attempt_id,
            AnswerEvent.source,
            AnswerEvent.score,
            AnswerEvent.is_correct,
            AnswerEvent.created_at,
            Subject.code.label("subject_code"),
            Concept.topic.label("concept_topic"),
            Concept.canonical_key.label("concept_key"),
            Concept.module.label("concept_module"),
            QuizQuestion.question_type,
            QuizQuestion.question_text,
            QuizQuestion.correct_answer,
            QuizQuestion.module.label("q_module"),
            QuizQuestion.topic.label("q_topic"),
        )
        .join(User, AnswerEvent.user_id == User.id)
        .outerjoin(Subject, AnswerEvent.subject_id == Subject.id)
        .outerjoin(Concept, AnswerEvent.concept_id == Concept.id)
        .outerjoin(QuizQuestion, AnswerEvent.question_id == QuizQuestion.id)
    )
    if not include_demo:
        stmt = stmt.where(~func.lower(User.email).endswith(DEMO_EMAIL_SUFFIX))
    if subject_code:
        stmt = stmt.where(Subject.code == subject_code.strip().upper())

    stmt = stmt.order_by(AnswerEvent.created_at.desc(), AnswerEvent.id.asc())
    rows = list((await session.execute(stmt)).all())

    # Sort deterministically by event UUID string inside the recent window (up to max(n*5, 500))
    pool = sorted(rows[: max(int(n) * 5, 500)], key=lambda r: str(r.id))
    rng = random.Random(seed)
    sampled = rng.sample(pool, min(max(0, int(n)), len(pool))) if pool and n > 0 else []

    # Load candidate concepts per subject and student answers per (attempt_id, question_id)
    subj_ids = {r.subject_id for r in sampled if r.subject_id is not None}
    concepts_by_subj: Dict[uuid.UUID, List[str]] = {}
    if subj_ids:
        c_rows = (
            await session.execute(
                select(Concept.subject_id, Concept.topic, Concept.canonical_key)
                .where(Concept.subject_id.in_(subj_ids))
                .order_by(Concept.topic.asc())
            )
        ).all()
        for sid, topic, key in c_rows:
            concepts_by_subj.setdefault(sid, []).append(f"{topic} ({key})")

    attempt_ids = {r.quiz_attempt_id for r in sampled if r.quiz_attempt_id is not None}
    ans_map: Dict[tuple[uuid.UUID, uuid.UUID], str] = {}
    if attempt_ids:
        qa_rows = (
            await session.execute(
                select(QuizAnswer.attempt_id, QuizAnswer.question_id, QuizAnswer.answer_text)
                .where(QuizAnswer.attempt_id.in_(attempt_ids))
            )
        ).all()
        for att_id, q_id, ans_txt in qa_rows:
            ans_map[(att_id, q_id)] = ans_txt

    written_rows: List[Dict[str, Any]] = []
    with output_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=AUDIT_EXPORT_COLUMNS)
        writer.writeheader()
        for idx, r in enumerate(sampled, start=1):
            st_hash = hash_student_id(r.user_id, effective_salt)[:16]
            st_ans = ""
            if r.quiz_attempt_id is not None and r.question_id is not None:
                st_ans = ans_map.get((r.quiz_attempt_id, r.question_id), "")
            candidates = (
                " | ".join(concepts_by_subj.get(r.subject_id, []))
                if r.subject_id is not None
                else ""
            )
            record = {
                "sample_id": f"AUD-{idx:04d}",
                "event_id": str(r.id),
                "student_hash": st_hash,
                "subject_code": r.subject_code or "",
                "module": r.q_module or r.concept_module or "",
                "source": r.source or "",
                "question_type": r.question_type or "",
                "stem": r.question_text or "",
                "student_answer": st_ans,
                "expected_answer": r.correct_answer or "",
                "system_score": f"{float(r.score):.2f}" if r.score is not None else "",
                "system_is_correct": "yes" if r.is_correct else "no",
                "assigned_concept": r.concept_topic or r.q_topic or "Unassigned",
                "assigned_concept_key": r.concept_key or "",
                "candidate_concepts": candidates,
                "concept_correct": "",
                "correct_concept": "",
                "answer_correct_human": "",
                "labeller_name": "",
            }
            writer.writerow(record)
            written_rows.append(record)

    return {
        "output_path": str(output_path),
        "pool_size": len(pool),
        "sampled_count": len(written_rows),
        "seed": seed,
    }


def _parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export de-identified audit sample CSV.")
    parser.add_argument("--n", type=int, default=100, help="Number of rows to sample (default: 100).")
    parser.add_argument("--seed", type=int, default=42, help="Random seed (default: 42).")
    parser.add_argument("--subject", default=None, help="Optional subject code filter (e.g. CST401).")
    parser.add_argument("--include-demo", action="store_true", help="Include @demo.padam.invalid accounts.")
    parser.add_argument(
        "--output",
        default=None,
        help="Output CSV path (default: ../evaluation/audit/audit_sample_seed<seed>.csv).",
    )
    return parser.parse_args(argv)


async def _main_async(args: argparse.Namespace) -> int:
    default_out = (
        Path(__file__).resolve().parent.parent.parent
        / "evaluation"
        / "audit"
        / f"audit_sample_seed{args.seed}.csv"
    )
    out_path = Path(args.output) if args.output else default_out
    async with async_session_factory() as session:
        summary = await export_audit_sample(
            session,
            output_path=out_path,
            n=args.n,
            seed=args.seed,
            subject_code=args.subject,
            include_demo=args.include_demo,
        )
    print(
        f"Exported {summary['sampled_count']} rows (pool={summary['pool_size']}, seed={summary['seed']}) "
        f"to {summary['output_path']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main_async(_parse_args())))
