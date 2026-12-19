"""Apply human concept-review decisions and gate bulk-acceptance of high-confidence rows.

Supports the simplified `reviewer_choice` column:
  - 'ok' -> accept suggested concept
  - '1'..'N' -> pick Nth concept from `module_concepts_numbered`
  - '0' -> none of these (reject, leave concept_id=None)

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
import re
import sys
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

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
DEFAULT_FAMILY_MAP = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "_parsed" / "pyq_family_map.csv"


def _load_family_uuid_map(path: Optional[Path]) -> Dict[str, uuid.UUID]:
    """Load composite key 'code|paper_label|part|qno|subpart' -> PyqItem UUID."""
    mapping: Dict[str, uuid.UUID] = {}
    if path is None or not path.exists() or not path.is_file():
        return mapping
    with path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            pid_raw = (row.get("pyq_item_id") or "").strip()
            if not pid_raw:
                continue
            try:
                pid = uuid.UUID(pid_raw)
            except ValueError:
                continue
            key = "|".join([
                (row.get("course_code") or "").strip(),
                (row.get("paper_label") or "").strip(),
                (row.get("part") or "").strip(),
                (row.get("question_no") or "").strip(),
                (row.get("subpart") or "").strip(),
            ])
            mapping[key] = pid
    return mapping


def _resolve_pyq_uuid(raw_id: str, family_map: Dict[str, uuid.UUID]) -> Optional[uuid.UUID]:
    """Resolve either a direct UUID string or a composite key via pyq_family_map.csv."""
    raw = (raw_id or "").strip()
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:
        return family_map.get(raw)


def _parse_numbered_options(numbered_str: str) -> Dict[str, str]:
    """Parse '1: cst201.m1.slc (Topic) | 2: ...' into {'1': 'cst201.m1.slc', ...}."""
    mapping: Dict[str, str] = {}
    for part in (numbered_str or "").split("|"):
        m = re.match(r"^\s*(\d+)\s*:\s*([^\s(]+)", part.strip())
        if m:
            mapping[m.group(1)] = m.group(2).strip().lower()
    return mapping


def _resolve_review_action(row: Dict[str, str]) -> Tuple[str, str]:
    """Return (action, target_concept_key_or_empty) where action in {'approve','change','reject',''}."""
    choice = (row.get("reviewer_choice") or "").strip().lower()
    if choice:
        if choice == "ok":
            return "approve", ""
        if choice == "0":
            return "reject", ""
        if choice.isdigit():
            opts = _parse_numbered_options(row.get("module_concepts_numbered") or "")
            key = opts.get(choice, "")
            return ("change", key) if key else ("", "")

    # Backward-compatible fallback for human_decision / human_concept_key
    dec = (row.get("human_decision") or "").strip().lower()
    if dec in {"approve", "change", "reject"}:
        return dec, (row.get("human_concept_key") or "").strip().lower()
    return "", ""


async def apply_concept_reviews(
    suggestions_csv: Path = DEFAULT_SUGGESTIONS,
    review_sheet_csv: Path = DEFAULT_REVIEW_SHEET,
    *,
    family_map_csv: Optional[Path] = None,
    apply_writes: bool = False,
    commit_writes: bool = True,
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
    eff_family_map_csv = family_map_csv if family_map_csv is not None else (suggestions_csv.parent / "pyq_family_map.csv")
    family_map = _load_family_uuid_map(eff_family_map_csv)

    # Compute high-confidence agreement rate + Wilson 95% lower bound
    high_actions = [
        _resolve_review_action(r)[0]
        for r in reviews
        if (r.get("confidence") or "").lower() == "high"
    ]
    high_actions = [a for a in high_actions if a in {"approve", "change", "reject"}]
    high_n = len(high_actions)
    high_agreed = sum(1 for a in high_actions if a == "approve")
    agreement_rate = (high_agreed / high_n) if high_n > 0 else 0.0
    wilson_low, _ = wilson_interval(high_agreed, high_n) if high_n > 0 else (0.0, 0.0)
    gate_passed = high_n >= min_samples and wilson_low >= min_wilson_low

    async def _run(session: AsyncSession) -> Dict[str, object]:
        concepts_by_key = {
            c.canonical_key: c
            for c in (await session.execute(select(Concept))).scalars().all()
        }
        applied_explicit = 0
        rejected_explicit = 0
        bulk_accepted_high = 0
        reviewed_ids = set()
        resolved_keys = 0
        unresolved_keys: List[str] = []

        for r in reviews:
            action, target_key = _resolve_review_action(r)
            if not action:
                continue
            raw_id = r.get("pyq_item_id") or ""
            pid = _resolve_pyq_uuid(raw_id, family_map)
            if pid is None:
                unresolved_keys.append(raw_id)
                continue
            resolved_keys += 1
            reviewed_ids.add(pid)
            if action == "reject":
                rejected_explicit += 1
                continue

            target_cid: Optional[uuid.UUID] = None
            if action == "approve" and r.get("suggested_concept_id"):
                target_cid = uuid.UUID(r["suggested_concept_id"])
            elif action == "change" and target_key:
                c_obj = concepts_by_key.get(target_key)
                if c_obj is not None:
                    target_cid = c_obj.id

            if target_cid is not None:
                applied_explicit += 1
                if apply_writes:
                    item = await session.get(PyqItem, pid)
                    if item is not None:
                        item.concept_id = target_cid
                        item.review_status = "REVIEWED"
                        item.reviewed_by = "pyq-review-sheet"

        if gate_passed:
            for s in suggestions:
                if (s.get("confidence") or "").lower() != "high":
                    continue
                raw_id = s.get("pyq_item_id") or ""
                pid = _resolve_pyq_uuid(raw_id, family_map)
                if pid is None:
                    unresolved_keys.append(raw_id)
                    continue
                resolved_keys += 1
                if pid in reviewed_ids or not s.get("suggested_concept_id"):
                    continue
                bulk_accepted_high += 1
                if apply_writes:
                    item = await session.get(PyqItem, pid)
                    if item is not None and item.concept_id is None:
                        item.concept_id = uuid.UUID(s["suggested_concept_id"])
                        item.review_status = "REVIEWED"
                        item.reviewed_by = "pyq-review-sheet-bulk-high"

        if apply_writes and commit_writes:
            await session.commit()
        elif apply_writes:
            await session.flush()

        return {
            "dry_run": not apply_writes,
            "high_sample_n": high_n,
            "high_agreed": high_agreed,
            "agreement_rate": round(agreement_rate, 4),
            "wilson_95_low": round(wilson_low, 4),
            "gate_passed": gate_passed,
            "resolved_keys": resolved_keys,
            "unresolved_keys_count": len(unresolved_keys),
            "unresolved_keys": unresolved_keys[:10],
            "applied_explicit": applied_explicit,
            "rejected_explicit": rejected_explicit,
            "bulk_accepted_high": bulk_accepted_high,
            "would_mark_reviewed": applied_explicit + bulk_accepted_high,
        }

    if db is not None:
        return await _run(db)

    async with async_session_factory() as session:
        return await _run(session)


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply PYQ concept reviews and gated high-confidence bulk accept.")
    parser.add_argument("--suggestions", type=Path, default=DEFAULT_SUGGESTIONS)
    parser.add_argument("--review-sheet", type=Path, default=DEFAULT_REVIEW_SHEET)
    parser.add_argument("--family-map", type=Path, default=None)
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--i-know-this-is-dev", action="store_true")
    parser.add_argument("--allow-db-name", default=None)
    args = parser.parse_args()

    res = asyncio.run(
        apply_concept_reviews(
            args.suggestions,
            args.review_sheet,
            family_map_csv=args.family_map,
            apply_writes=args.yes,
            i_know_this_is_dev=args.i_know_this_is_dev,
            allow_db_name=args.allow_db_name,
        )
    )
    print(res)


if __name__ == "__main__":
    main()
