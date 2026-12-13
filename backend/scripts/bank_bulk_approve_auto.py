"""Bulk-approve remaining AUTO_PASS drafts ONLY when spot-check meets quality gate (B3).

Refuses unless the reviewed spot-check CSV has at least `--min-samples` (default 30)
decisions AND a Wilson 95% lower bound on the unchanged approval rate >= `--min-wilson-low`
(default 0.80; edits count as not approved). Approved items are stamped with
`reviewed_by = salted hash of "auto-triage-v1"` and may ONLY be used for practice
(held-out freezing strictly refuses them).

Usage:
    cd backend
    python -m scripts.bank_bulk_approve_auto --subject CST401 --spot-check-csv spot_check.csv [--dry-run]
"""

import argparse
import asyncio
from datetime import datetime, timezone
from pathlib import Path
import sys
from typing import Any, Dict, Optional
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.models.question_bank_item import QuestionBankItem  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.learner.triage import BULK_APPROVE_MIN_SAMPLES, BULK_APPROVE_MIN_WILSON_LOW  # noqa: E402
from app.services.bank_triage import default_sidecar_path, load_triage_records  # noqa: E402
from app.services.question_bank import get_auto_triage_reviewer_hash  # noqa: E402
from scripts.bank_spot_check_report import compute_spot_check_report_from_csv  # noqa: E402


class BulkApproveGateError(ValueError):
    """Raised when spot-check size or approval rate fails the bulk-approve policy gate."""


async def bulk_approve_auto_pass(
    *,
    subject: str,
    spot_check_csv: Path,
    sidecar_path: Optional[Path] = None,
    min_samples: int = BULK_APPROVE_MIN_SAMPLES,
    min_wilson_low: float = BULK_APPROVE_MIN_WILSON_LOW,
    dry_run: bool = False,
    salt: Optional[str] = None,
    db: Optional[AsyncSession] = None,
) -> Dict[str, Any]:
    """Verify spot-check gate and mark remaining DRAFT AUTO_PASS items as REVIEWED."""
    report = compute_spot_check_report_from_csv(Path(spot_check_csv))
    if report.n_reviewed < int(min_samples):
        raise BulkApproveGateError(
            f"Refusing bulk auto-approval: spot-check has {report.n_reviewed} reviewed sample(s), "
            f"minimum required is {int(min_samples)}."
        )
    if report.wilson_low < float(min_wilson_low):
        raise BulkApproveGateError(
            f"Refusing bulk auto-approval: spot-check Wilson 95% lower bound {report.wilson_low:.4f} "
            f"is below minimum threshold {float(min_wilson_low):.4f} "
            f"(approvals={report.approvals}/{report.n_reviewed}, approval_rate={report.approval_rate:.4f})."
        )

    async def _run(session: AsyncSession) -> Dict[str, Any]:
        raw = subject.strip()
        try:
            subj_uuid = uuid.UUID(raw)
            subj = (await session.execute(select(Subject).where(Subject.id == subj_uuid))).scalar_one_or_none()
        except ValueError:
            subj = (
                await session.execute(select(Subject).where(Subject.code == raw.upper()))
            ).scalar_one_or_none()
        if subj is None:
            raise ValueError(f"Subject not found: {subject!r}")

        eff_sidecar = Path(sidecar_path) if sidecar_path else default_sidecar_path(subj.code)
        sidecar = load_triage_records(eff_sidecar)
        auto_hashes = {
            c_hash
            for c_hash, rec in sidecar.items()
            if rec.get("outcome") == "AUTO_PASS"
        }

        drafts = list(
            (
                await session.execute(
                    select(QuestionBankItem).where(
                        QuestionBankItem.subject_id == subj.id,
                        QuestionBankItem.status == "DRAFT",
                    )
                )
            )
            .scalars()
            .all()
        )
        eligible = [it for it in drafts if it.content_hash in auto_hashes]
        reviewer_hash = get_auto_triage_reviewer_hash(salt=salt)
        now = datetime.now(timezone.utc)

        if not dry_run:
            for it in eligible:
                it.status = "REVIEWED"
                it.reviewed_by = reviewer_hash
                it.reviewed_at = now
                it.updated_at = now
            await session.flush()

        return {
            "subject_code": subj.code,
            "subject_id": str(subj.id),
            "spot_check_n": report.n_reviewed,
            "spot_check_approval_rate": report.approval_rate,
            "spot_check_wilson_low": report.wilson_low,
            "spot_check_wilson_high": report.wilson_high,
            "eligible_auto_pass_drafts": len(eligible),
            "approved_count": len(eligible) if not dry_run else 0,
            "reviewer_hash": reviewer_hash,
            "dry_run": dry_run,
        }

    if db is not None:
        return await _run(db)
    async with async_session_factory() as session:
        res = await _run(session)
        if not dry_run:
            await session.commit()
        return res


def main() -> int:
    parser = argparse.ArgumentParser(description="Bulk-approve remaining AUTO_PASS drafts if spot-check gate passes.")
    parser.add_argument("--subject", required=True, help="Subject code or UUID.")
    parser.add_argument("--spot-check-csv", required=True, help="Reviewed spot-check CSV.")
    parser.add_argument("--sidecar-path", default=None, help="Optional triage JSONL sidecar path.")
    parser.add_argument("--min-samples", type=int, default=BULK_APPROVE_MIN_SAMPLES, help="Minimum spot-check samples (default 30).")
    parser.add_argument(
        "--min-wilson-low",
        type=float,
        default=BULK_APPROVE_MIN_WILSON_LOW,
        help="Minimum Wilson 95% lower bound on unchanged approval rate (default 0.80).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Validate without modifying DB rows.")
    args = parser.parse_args()
    from scripts._target_guard import guard_target

    guard_target(write=not args.dry_run)

    try:
        res = asyncio.run(
            bulk_approve_auto_pass(
                subject=args.subject,
                spot_check_csv=Path(args.spot_check_csv),
                sidecar_path=Path(args.sidecar_path) if args.sidecar_path else None,
                min_samples=args.min_samples,
                min_wilson_low=args.min_wilson_low,
                dry_run=args.dry_run,
            )
        )
    except (BulkApproveGateError, FileNotFoundError, ValueError) as exc:
        print(f"BULK APPROVAL REFUSED: {exc}", file=sys.stderr)
        return 1

    print(
        f"Bulk auto-approval {'(DRY RUN) ' if res['dry_run'] else ''}succeeded for {res['subject_code']}: "
        f"spot_check={res['spot_check_approval_rate']:.4f} "
        f"(wilson_95_low={res['spot_check_wilson_low']:.4f}, n={res['spot_check_n']}), "
        f"eligible={res['eligible_auto_pass_drafts']}, approved={res['approved_count']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
