"""Report question reuse across distinct students from answer_events (counts only, no IDs).

Usage:
  cd backend
  python -m scripts.item_reuse_report [--database-url sqlite+aiosqlite:///...]
"""
import argparse
import asyncio
from collections import defaultdict
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.models.answer_event import AnswerEvent  # noqa: E402
from app.db.models.user import User  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.learner.db import DEMO_EMAIL_SUFFIX  # noqa: E402


@dataclass(frozen=True)
class SourceReuseStats:
    """Aggregated item-reuse statistics for a single source (no identifiers)."""

    source: str
    total_events: int
    events_with_question_id: int
    distinct_questions: int
    min_students: Optional[int]
    median_students: Optional[float]
    p90_students: Optional[float]
    max_students: Optional[int]
    share_ge_5: Optional[float]
    share_ge_10: Optional[float]
    share_ge_30: Optional[float]


def _quantile(sorted_vals: List[int], q: float) -> float:
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = q * float(len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - float(lo)
    return float(sorted_vals[lo]) * (1.0 - frac) + float(sorted_vals[hi]) * frac


def _summarize_counts(
    source: str,
    total_events: int,
    events_with_q: int,
    student_counts: List[int],
) -> SourceReuseStats:
    n_q = len(student_counts)
    if n_q == 0:
        return SourceReuseStats(
            source=source,
            total_events=total_events,
            events_with_question_id=events_with_q,
            distinct_questions=0,
            min_students=None,
            median_students=None,
            p90_students=None,
            max_students=None,
            share_ge_5=None,
            share_ge_10=None,
            share_ge_30=None,
        )
    s_counts = sorted(student_counts)
    return SourceReuseStats(
        source=source,
        total_events=total_events,
        events_with_question_id=events_with_q,
        distinct_questions=n_q,
        min_students=s_counts[0],
        median_students=round(_quantile(s_counts, 0.50), 2),
        p90_students=round(_quantile(s_counts, 0.90), 2),
        max_students=s_counts[-1],
        share_ge_5=round(sum(1 for c in s_counts if c >= 5) / float(n_q), 4),
        share_ge_10=round(sum(1 for c in s_counts if c >= 10) / float(n_q), 4),
        share_ge_30=round(sum(1 for c in s_counts if c >= 30) / float(n_q), 4),
    )


async def compute_item_reuse_report(
    *,
    include_demo: bool = False,
    db: Optional[AsyncSession] = None,
    database_url: Optional[str] = None,
) -> List[SourceReuseStats]:
    """Compute item reuse statistics split by AnswerEvent.source plus ALL."""

    async def _run(session: AsyncSession) -> List[SourceReuseStats]:
        def _apply_demo_filter(stmt):
            stmt = stmt.join(User, AnswerEvent.user_id == User.id)
            if not include_demo:
                stmt = stmt.where(~func.lower(User.email).endswith(DEMO_EMAIL_SUFFIX))
            return stmt

        # Total events and events with non-null question_id per source
        totals_stmt = _apply_demo_filter(
            select(
                AnswerEvent.source,
                func.count(AnswerEvent.id),
            ).group_by(AnswerEvent.source)
        )
        totals_rows = (await session.execute(totals_stmt)).all()
        total_by_src: Dict[str, int] = {str(r[0]): int(r[1]) for r in totals_rows}

        with_q_stmt = _apply_demo_filter(
            select(AnswerEvent.source, func.count(AnswerEvent.id))
            .where(AnswerEvent.question_id.isnot(None))
            .group_by(AnswerEvent.source)
        )
        with_q_rows = (await session.execute(with_q_stmt)).all()
        with_q_by_src: Dict[str, int] = {str(r[0]): int(r[1]) for r in with_q_rows}

        # Distinct student counts per (source, question_id)
        per_src_stmt = _apply_demo_filter(
            select(
                AnswerEvent.source,
                func.count(func.distinct(AnswerEvent.user_id)),
            )
            .where(AnswerEvent.question_id.isnot(None))
            .group_by(AnswerEvent.source, AnswerEvent.question_id)
        )
        per_src_rows = (await session.execute(per_src_stmt)).all()
        counts_by_src: Dict[str, List[int]] = defaultdict(list)
        for src, stu_cnt in per_src_rows:
            counts_by_src[str(src)].append(int(stu_cnt))

        # Overall distinct student counts per question_id
        all_q_stmt = _apply_demo_filter(
            select(func.count(func.distinct(AnswerEvent.user_id)))
            .where(AnswerEvent.question_id.isnot(None))
            .group_by(AnswerEvent.question_id)
        )
        all_q_counts = [int(r[0]) for r in (await session.execute(all_q_stmt)).all()]

        all_sources = sorted(set(total_by_src.keys()) | set(counts_by_src.keys()))
        results: List[SourceReuseStats] = []
        for src in all_sources:
            results.append(
                _summarize_counts(
                    source=src,
                    total_events=total_by_src.get(src, 0),
                    events_with_q=with_q_by_src.get(src, 0),
                    student_counts=counts_by_src.get(src, []),
                )
            )
        results.append(
            _summarize_counts(
                source="ALL",
                total_events=sum(total_by_src.values()),
                events_with_q=sum(with_q_by_src.values()),
                student_counts=all_q_counts,
            )
        )
        return results

    if db is not None:
        return await _run(db)

    if database_url is not None:
        eng = create_async_engine(database_url)
        factory = async_sessionmaker(bind=eng, class_=AsyncSession, expire_on_commit=False)
        try:
            async with factory() as session:
                return await _run(session)
        finally:
            await eng.dispose()

    async with async_session_factory() as session:
        return await _run(session)


def format_item_reuse_table(stats: List[SourceReuseStats]) -> str:
    """Format item-reuse statistics as a readable Markdown table (counts only)."""
    lines = [
        "=== Item Reuse Report (answer_events, counts only) ===",
        "",
        "| Source | Events | With QID | Distinct Questions | Min | Median | P90 | Max | >=5 Stu | >=10 Stu | >=30 Stu |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    def _fmt(v: Optional[float | int], pct: bool = False) -> str:
        if v is None:
            return "-"
        if pct:
            return f"{float(v) * 100:.1f}%"
        if isinstance(v, float):
            return f"{v:.2f}"
        return str(v)

    for row in stats:
        lines.append(
            f"| `{row.source}` | {row.total_events} | {row.events_with_question_id} | "
            f"{row.distinct_questions} | {_fmt(row.min_students)} | {_fmt(row.median_students)} | "
            f"{_fmt(row.p90_students)} | {_fmt(row.max_students)} | "
            f"{_fmt(row.share_ge_5, pct=True)} | {_fmt(row.share_ge_10, pct=True)} | {_fmt(row.share_ge_30, pct=True)} |"
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Report distinct-student coverage per question_id split by AnswerEvent.source."
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="Optional SQLAlchemy async URL override (defaults to settings.DATABASE_URL).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print JSON instead of Markdown table.",
    )
    parser.add_argument(
        "--include-demo",
        action="store_true",
        help="Include synthetic @demo.padam.invalid users (excluded by default).",
    )
    args = parser.parse_args()
    try:
        stats = asyncio.run(
            compute_item_reuse_report(
                include_demo=args.include_demo,
                database_url=args.database_url,
            )
        )
    except Exception as exc:
        print(f"ERROR: Could not query answer_events: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps([asdict(s) for s in stats], indent=2))
    else:
        print(format_item_reuse_table(stats))
    return 0


if __name__ == "__main__":
    sys.exit(main())
