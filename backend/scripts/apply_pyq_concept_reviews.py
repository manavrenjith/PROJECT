"""Apply human concept-review decisions and gate bulk-acceptance of high-confidence rows.

Reuses Wilson 95% lower-bound gate thresholds from app.learner.triage
(BULK_APPROVE_MIN_SAMPLES=30, BULK_APPROVE_MIN_WILSON_LOW=0.80).
Dry-run by default; --yes requires scripts/_target_guard.py.

Usage:
    cd backend
    python -m scripts.apply_pyq_concept_reviews
    python -m scripts.apply_pyq_concept_reviews --yes --i-know-this-is-dev
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
import uuid
from pathlib import Path
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402
from app.db.models.concept import Concept  # noqa: E402
from app.db.models.pyq_item import PyqItem  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.learner.items import wilson_interval  # noqa: E402
from app.learner.triage import BULK_APPROVE_MIN_SAMPLES, BULK_APPROVE_MIN_WILSON_LOW  # noqa: E402
from scripts._target_guard import guard_target  # noqa: E402
from scripts.seed_demo_student import assert_dev_database  # noqa: E402

_REPO_ROOT = _BACKEND_DIR.parent
DEFAULT_SUGGESTIONS = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "_parsed" / "pyq_concept_suggestions.csv"
DEFAULT_REVIEW_SHEET = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "_parsed" / "pyq_concept_review_sheet.csv"


async def apply_concept_reviews(
    suggestions_csv: Path = DEFAULT_SUGGESTIONS,
    review_sheet_csv: Path = DEFAULT_REVIEW_SHEET,
    *,
    apply_writes: bool = False,
    i_know_this_is_dev: bool = False,
    allow_db_name: Optional[str] = None,
    min_samples: int = BULK_APPROVE_MIN_SAMPLES,
    min_wilson_low: float = BULK_APPROVE_MIN_WILSON_LOW,
    db: Optional[AsyncSession] = None,
    database_url: Optional[str] = None,
    app_env: Optional[str] = None,
) -> Dict[str, object]:
    settings = get_settings()
    eff_db_url = database_url if database_url is not None else settings.DATABASE_URL
    eff_app_env = app_env if app_env is not None else settings.APP_ENV

    guard_target(
        database_url=eff_db_url,
        write=apply_writes,
        require_demo_db=apply_writes,
        allow_db_name=allow_db_name,
        app_env=eff_app_env,
    )
    if apply_writes:
        assert_dev_database(
            eff_db_url,
            i_know_this_is_dev=i_know_this_is_dev,
            app_env=eff_app_env,
        )

    with suggestions_csv.open("r", encoding="utf-8", newline="") as f:
        suggestions = list(csv.DictReader(f))
    with review_sheet_csv.open("r", encoding="utf-8", newline="") as f:
        reviews = list(csv.DictReader(f))

    # Compute high-confidence agreement rate + Wilson 95% lower bound
    high_reviewed = [
        r for r in reviews
        if (r.get("confidence") or "").lower() == "high"
        and (r.get("human_decision") or "").strip().lower() in {"approve", "change", "reject"}
    ]
    high_n = len(high_reviewed)
    high_agreed = sum(1 for r in high_reviewed if r["human_decision"].strip().lower() == "approve")
    agreement_rate = (high_agreed / high_n) if high_n > 0 else 0.0
    wilson_low, _ = wilson_interval(high_agreed, high_n) if high_n > 0 else (0.0, 0.0)
    gate_passed = high_n >= min_samples and wilson_low >= min_wilson_low

    async def _run(session: AsyncSession) -> Dict[str, object]:
        concepts_by_key = {
            c.canonical_key: c
            for c in (await session.execute(select(Concept))).scalars().all()
        }
        applied_explicit = 0
        bulk_accepted_high = 0

        # Apply explicit human decisions
        reviewed_ids = set()
        for r in reviews:
            dec = (r.get("human_decision") or "").strip().lower()
            if dec not in {"approve", "change", "reject"}:
                continue
            pid = uuid.UUID(r["pyq_item_id"])
            reviewed_ids.add(pid)
            if dec == "reject":
                continue
            target_cid: Optional[uuid.UUID] = None
            if dec == "approve" and r.get("suggested_concept_id"):
                target_cid = uuid.UUID(r["suggested_concept_id"])
            elif dec == "change":
                c_obj = concepts_by_key.get((r.get("human_concept_key") or "").strip().lower())
                if c_obj is not None:
                    target_cid = c_obj.id
            if target_cid is not None:
                applied_explicit += 1
                if apply_writes:
                    item = await session.get(PyqItem, pid)
                    if item is not None:
                        item.concept_id = target_cid

        # Bulk-accept remaining high-confidence suggestions ONLY if Wilson gate passes
        if gate_passed:
            for s in suggestions:
                if (s.get("confidence") or "").lower() != "high":
                    continue
                pid = uuid.UUID(s["pyq_item_id"])
                if pid in reviewed_ids or not s.get("suggested_concept_id"):
                    continue
                bulk_accepted_high += 1
                if apply_writes:
                    item = await session.get(PyqItem, pid)
                    if item is not None and item.concept_id is None:
                        item.concept_id = uuid.UUID(s["suggested_concept_id"])

        if apply_writes:
            await session.commit()

        return {
            "dry_run": not apply_writes,
            "high_sample_n": high_n,
            "high_agreed": high_agreed,
            "agreement_rate": round(agreement_rate, 4),
            "wilson_95_low": round(wilson_low, 4),
            "gate_passed": gate_passed,
            "applied_explicit": applied_explicit,
            "bulk_accepted_high": bulk_accepted_high,
        }

    if db is not None:
        return await _run(db)

    async with async_session_factory() as session:
        return await _run(session)


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply PYQ concept reviews and gated high-confidence bulk accept.")
    parser.add_argument("--suggestions", type=Path, default=DEFAULT_SUGGESTIONS)
    parser.add_argument("--review-sheet", type=Path, default=DEFAULT_REVIEW_SHEET)
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--i-know-this-is-dev", action="store_true")
    parser.add_argument("--allow-db-name", default=None)
    args = parser.parse_args()

    res = asyncio.run(
        apply_concept_reviews(
            args.suggestions,
            args.review_sheet,
            apply_writes=args.yes,
            i_know_this_is_dev=args.i_know_this_is_dev,
            allow_db_name=args.allow_db_name,
        )
    )
    print(res)


if __name__ == "__main__":
    main()
