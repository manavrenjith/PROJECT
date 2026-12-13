"""Freeze a stratified held-out evaluation set from REVIEWED question bank items.

Usage:
    cd backend
    python -m scripts.bank_freeze_heldout --subject CST401 --per-concept-min 2 --seed 42
"""

import argparse
import asyncio
import json
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.models.subject import Subject  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.services.question_bank import AutoReviewedHeldOutError, freeze_heldout_set  # noqa: E402


async def run_freeze_heldout(
    *,
    subject: str,
    per_concept_min: int = 1,
    seed: int = 42,
    db: Optional[AsyncSession] = None,
) -> Dict[str, Any]:
    async def _run(session: AsyncSession) -> Dict[str, Any]:
        raw = subject.strip()
        try:
            subject_id = uuid.UUID(raw)
        except ValueError:
            subject_id = (
                await session.execute(select(Subject.id).where(Subject.code == raw.upper()))
            ).scalar_one_or_none()
            if subject_id is None:
                raise ValueError(f"Subject not found for code/id: {subject!r}")

        newly_frozen, summary = await freeze_heldout_set(
            session,
            subject_id=subject_id,
            per_concept_min=per_concept_min,
            seed=seed,
        )
        if (
            summary.get("newly_frozen", 0) == 0
            and summary.get("already_frozen", 0) == 0
            and summary.get("excluded_auto_reviewed", 0) > 0
        ):
            raise AutoReviewedHeldOutError(
                "Refusing held-out freeze: all available REVIEWED items were approved by 'auto-triage-v1'; "
                "held-out items must be human reviewed."
            )
        summary["subject_id"] = str(subject_id)
        summary["frozen_item_ids"] = [str(it.id) for it in newly_frozen]
        return summary

    if db is not None:
        return await _run(db)
    async with async_session_factory() as session:
        result = await _run(session)
        await session.commit()
        return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Freeze stratified held-out set from REVIEWED bank items.")
    parser.add_argument("--subject", required=True, help="Subject code or UUID.")
    parser.add_argument("--per-concept-min", type=int, default=1, help="Minimum held-out items per concept.")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic RNG seed.")
    args = parser.parse_args()
    from scripts._target_guard import guard_target

    guard_target(write=True)

    result = asyncio.run(
        run_freeze_heldout(
            subject=args.subject,
            per_concept_min=args.per_concept_min,
            seed=args.seed,
        )
    )
    print(
        f"subject={result['subject_id']} total_reviewed={result['total_reviewed']} "
        f"already_frozen={result['already_frozen']} newly_frozen={result['newly_frozen']}"
    )
    print(json.dumps(result["concepts"], indent=2))


if __name__ == "__main__":
    main()
