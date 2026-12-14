"""CLI to compute and display ranked expected exam marks per concept for a KTU subject.

Usage:
  cd backend
  python -m scripts.exam_weights --subject CST401 [--years 2023 2024] [--include-draft]
"""
import argparse
import asyncio
import sys
from pathlib import Path
from typing import List, Optional

from sqlalchemy import select

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.models.subject import Subject  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.services.exam_weights import ExamWeightsResult, compute_concept_weights  # noqa: E402


async def run_exam_weights_cli(
    subject_code: str,
    years: Optional[List[int]] = None,
    only_reviewed: bool = True,
) -> ExamWeightsResult:
    norm_code = subject_code.strip().upper()
    async with async_session_factory() as session:
        subj = (
            await session.execute(select(Subject).where(Subject.code == norm_code))
        ).scalar_one_or_none()
        if subj is None:
            raise ValueError(f"Subject with code '{norm_code}' not found.")
        return await compute_concept_weights(
            db=session,
            subject_id=subj.id,
            years=years,
            only_reviewed=only_reviewed,
        )


def print_weights_table(result: ExamWeightsResult) -> None:
    print(f"=== Exam Concept Weights: {result.subject_code or result.subject_id} ===")
    print(
        f"Papers: {result.total_papers} | Included items: {result.items_included}/{result.items_total} | "
        f"DRAFT items: {result.draft_items_count} | Untagged items: {result.items_without_concept}"
    )
    print(
        f"Tagged marks share: {result.tagged_marks:.2f} / {result.total_marks:.2f} "
        f"({result.tagged_marks_share * 100:.1f}%) | "
        f"Choice discount: {result.choice_discount_enabled} | "
        f"Smoothing m={result.smoothing_pseudo_count}"
    )
    print()
    if not result.concepts:
        print("No tagged concepts found for the selected criteria.")
        return

    header = f"{'Rank':<5} {'Module':<12} {'Concept':<36} {'Expected':>9} {'Raw/Paper':>10} {'ModAvg':>8} {'Papers':>7} {'Items':>6}"
    print(header)
    print("-" * len(header))
    for idx, c in enumerate(result.concepts, start=1):
        mod = (c.module or "-")[:11]
        topic = c.topic[:35]
        print(
            f"{idx:<5} {mod:<12} {topic:<36} {c.expected_marks:>9.2f} "
            f"{c.raw_marks_per_paper:>10.2f} {c.module_average_marks:>8.2f} "
            f"{c.n_papers_observed:>7} {c.n_items:>6}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Compute ranked expected exam marks per concept.")
    parser.add_argument("--subject", required=True, help="Subject code (e.g., CST401)")
    parser.add_argument("--years", nargs="*", type=int, default=None, help="Optional exam years filter")
    parser.add_argument(
        "--include-draft",
        action="store_true",
        help="Include DRAFT items in addition to REVIEWED items.",
    )
    args = parser.parse_args()
    try:
        res = asyncio.run(
            run_exam_weights_cli(
                subject_code=args.subject,
                years=args.years,
                only_reviewed=not args.include_draft,
            )
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    print_weights_table(res)


if __name__ == "__main__":
    main()
