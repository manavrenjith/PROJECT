"""Import human review decisions ({approve, edit, reject}) from CSV into question_bank_items.

Usage:
    cd backend
    python -m scripts.bank_import_reviews --input reviews.csv [--dry-run] [--reviewer reviewer_a]
"""

import argparse
import asyncio
import csv
import json
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence

from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.session import async_session_factory  # noqa: E402
from app.services.question_bank import (  # noqa: E402
    DuplicateItemError,
    FrozenItemError,
    apply_review_decision,
)


@dataclass
class ImportReviewsSummary:
    total_rows: int = 0
    approved: int = 0
    edited: int = 0
    rejected: int = 0
    skipped_blank: int = 0
    refused_duplicate: int = 0
    refused_frozen: int = 0
    errors: List[str] = field(default_factory=list)
    dry_run: bool = False


def _parse_edited_options(raw_val: Optional[str]) -> tuple[bool, Optional[Sequence[str]]]:
    if raw_val is None:
        return False, None
    cleaned = raw_val.strip()
    if not cleaned:
        return False, None
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, list):
            return True, [str(x) for x in parsed]
    except Exception:
        pass
    parts = [p.strip() for p in cleaned.split("|") if p.strip()]
    return (True, parts) if parts else (False, None)


async def import_reviews_from_csv(
    *,
    csv_path: Path,
    dry_run: bool = False,
    default_reviewer: Optional[str] = None,
    salt: Optional[str] = None,
    db: Optional[AsyncSession] = None,
) -> ImportReviewsSummary:
    """Apply review decisions from CSV. Refuses frozen edits and hash-colliding duplicates."""

    async def _run(session: AsyncSession) -> ImportReviewsSummary:
        summary = ImportReviewsSummary(dry_run=dry_run)
        src = Path(csv_path)
        with src.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            rows = list(reader)

        summary.total_rows = len(rows)

        async def _apply_all() -> None:
            for idx, row in enumerate(rows, start=1):
                decision = (row.get("decision") or "").strip().lower()
                if not decision:
                    summary.skipped_blank += 1
                    continue

                raw_id = (row.get("item_id") or "").strip()
                reviewer = (row.get("reviewer_name") or default_reviewer or "").strip()
                if not raw_id:
                    summary.errors.append(f"Row {idx}: missing item_id")
                    continue
                if not reviewer:
                    summary.errors.append(f"Row {idx} ({raw_id}): missing reviewer_name")
                    continue

                try:
                    item_uuid = uuid.UUID(raw_id)
                except ValueError:
                    summary.errors.append(f"Row {idx}: invalid UUID item_id={raw_id!r}")
                    continue

                edited_stem = row.get("edited_stem")
                opts_provided, edited_options = _parse_edited_options(row.get("edited_options"))
                raw_ans = row.get("edited_answer")
                ans_provided = raw_ans is not None and raw_ans.strip() != ""

                try:
                    await apply_review_decision(
                        session,
                        item_uuid,
                        decision=decision,
                        reviewer_name=reviewer,
                        edited_stem=edited_stem,
                        edited_options=edited_options,
                        edited_options_provided=opts_provided,
                        edited_answer=raw_ans.strip() if ans_provided else None,
                        edited_answer_provided=ans_provided,
                        salt=salt,
                    )
                    if decision == "approve":
                        summary.approved += 1
                    elif decision == "edit":
                        summary.edited += 1
                    elif decision == "reject":
                        summary.rejected += 1
                except DuplicateItemError as dup_exc:
                    summary.refused_duplicate += 1
                    summary.errors.append(f"Row {idx} ({raw_id}): duplicate refused - {dup_exc}")
                except FrozenItemError as frz_exc:
                    summary.refused_frozen += 1
                    summary.errors.append(f"Row {idx} ({raw_id}): frozen refused - {frz_exc}")
                except Exception as exc:
                    summary.errors.append(f"Row {idx} ({raw_id}): {exc}")

        if dry_run:
            # Run inside a savepoint and roll back so DB state is unchanged while validating collisions
            sp = await session.begin_nested()
            try:
                await _apply_all()
            finally:
                await sp.rollback()
        else:
            await _apply_all()
            await session.flush()

        return summary

    if db is not None:
        return await _run(db)
    async with async_session_factory() as session:
        summary = await _run(session)
        if not dry_run:
            await session.commit()
        return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Import review decisions into question_bank_items.")
    parser.add_argument("--input", required=True, help="CSV file with reviewer decisions.")
    parser.add_argument("--dry-run", action="store_true", help="Validate without modifying the database.")
    parser.add_argument("--reviewer", default=None, help="Fallback reviewer name if CSV reviewer_name is blank.")
    args = parser.parse_args()
    from scripts._target_guard import guard_target

    guard_target(write=not args.dry_run)

    summary = asyncio.run(
        import_reviews_from_csv(
            csv_path=Path(args.input),
            dry_run=args.dry_run,
            default_reviewer=args.reviewer,
        )
    )
    mode = "DRY-RUN" if summary.dry_run else "APPLIED"
    print(
        f"[{mode}] rows={summary.total_rows} approved={summary.approved} edited={summary.edited} "
        f"rejected={summary.rejected} skipped_blank={summary.skipped_blank} "
        f"refused_duplicate={summary.refused_duplicate} refused_frozen={summary.refused_frozen} "
        f"errors={len(summary.errors)}"
    )
    for err in summary.errors:
        print(f"  - {err}")


if __name__ == "__main__":
    main()
