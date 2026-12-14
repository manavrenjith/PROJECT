"""Descriptive item statistics CLI joining answer_events to question_bank_items.

Usage:
    cd backend
    python -m scripts.bank_item_stats [--subject CST401] [--min-attempts 10] [--prior-strength 10]
"""

import argparse
import asyncio
import sys
import uuid
from pathlib import Path
from typing import List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.models.answer_event import AnswerEvent  # noqa: E402
from app.db.models.concept import Concept  # noqa: E402
from app.db.models.question_bank_item import QuestionBankItem  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.models.user import User  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.learner.db import DEMO_EMAIL_SUFFIX  # noqa: E402
from app.learner.items import ItemOutcome, ItemStat, compute_item_stats  # noqa: E402


async def load_and_compute_item_stats(
    *,
    subject: Optional[str] = None,
    min_attempts: int = 10,
    prior_strength: float = 10.0,
    include_demo: bool = False,
    db: Optional[AsyncSession] = None,
) -> List[ItemStat]:
    """Query answer_events joined with question_bank_items & concepts and compute descriptive stats."""

    async def _run(session: AsyncSession) -> List[ItemStat]:
        stmt = (
            select(
                AnswerEvent.bank_item_id,
                AnswerEvent.is_correct,
                QuestionBankItem.concept_id,
                Concept.topic,
            )
            .join(User, AnswerEvent.user_id == User.id)
            .join(QuestionBankItem, AnswerEvent.bank_item_id == QuestionBankItem.id)
            .outerjoin(Concept, QuestionBankItem.concept_id == Concept.id)
        )
        if not include_demo:
            stmt = stmt.where(~func.lower(User.email).endswith(DEMO_EMAIL_SUFFIX))
        if subject:
            raw = subject.strip()
            try:
                subj_id = uuid.UUID(raw)
                stmt = stmt.where(QuestionBankItem.subject_id == subj_id)
            except ValueError:
                stmt = stmt.join(Subject, QuestionBankItem.subject_id == Subject.id).where(
                    Subject.code == raw.upper()
                )

        rows = (await session.execute(stmt)).all()
        outcomes = [
            ItemOutcome(
                item_id=str(bank_item_id),
                concept_id=str(concept_id) if concept_id is not None else "__unassigned__",
                correct=bool(is_correct),
                concept_label=topic,
            )
            for bank_item_id, is_correct, concept_id, topic in rows
            if bank_item_id is not None
        ]
        return compute_item_stats(
            outcomes,
            min_attempts=min_attempts,
            prior_strength=prior_strength,
        )

    if db is not None:
        return await _run(db)
    async with async_session_factory() as session:
        return await _run(session)


def format_item_stats_table(stats: List[ItemStat], *, min_attempts: int = 10) -> str:
    if not stats:
        return "No answer_events linked to question_bank_items found (0 observations)."
    header = (
        f"{'Item ID':<36} | {'Concept':<22} | {'N':>4} | {'Rate':>6} | "
        f"{'Wilson 95% CI':<17} | {'EB Rate':>7} | {'Low-N (<' + str(min_attempts) + ')':<10}"
    )
    sep = "-" * len(header)
    lines = [header, sep]
    for s in stats:
        c_lbl = (s.concept_label or s.concept_id)[:22]
        ci_str = f"[{s.wilson_low:.3f}, {s.wilson_high:.3f}]"
        lines.append(
            f"{s.item_id:<36} | {c_lbl:<22} | {s.attempts:>4} | {s.correct_rate:>6.3f} | "
            f"{ci_str:<17} | {s.eb_shrunk_rate:>7.3f} | {str(s.low_sample):<10}"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Print descriptive question bank item statistics.")
    parser.add_argument("--subject", default=None, help="Optional subject code or UUID filter.")
    parser.add_argument("--min-attempts", type=int, default=10, help="Low-sample threshold N.")
    parser.add_argument("--prior-strength", type=float, default=10.0, help="Empirical-Bayes prior strength.")
    parser.add_argument(
        "--include-demo",
        action="store_true",
        help="Include synthetic @demo.padam.invalid users (excluded by default).",
    )
    args = parser.parse_args()

    stats = asyncio.run(
        load_and_compute_item_stats(
            subject=args.subject,
            min_attempts=args.min_attempts,
            prior_strength=args.prior_strength,
            include_demo=args.include_demo,
        )
    )
    print(format_item_stats_table(stats, min_attempts=args.min_attempts))


if __name__ == "__main__":
    main()
