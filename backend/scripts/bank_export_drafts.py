"""Export DRAFT question bank items to a CSV file for offline human review.

Usage:
    cd backend
    python -m scripts.bank_export_drafts --output drafts.csv [--subject CST401] [--concept bfs]
    python -m scripts.bank_export_drafts --output needs_review.csv --subject CST401 --queue needs_review
    python -m scripts.bank_export_drafts --output spot_check.csv --subject CST401 --queue spot_check --seed 42
"""

import argparse
import asyncio
import csv
import json
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.models.concept import Concept  # noqa: E402
from app.db.models.question_bank_item import QuestionBankItem  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.learner.triage import (  # noqa: E402
    SPOT_CHECK_MIN_SAMPLES,
    SPOT_CHECK_SAMPLE_FRACTION,
    select_spot_check_indices,
)
from app.services.bank_triage import default_sidecar_path, load_triage_records  # noqa: E402

EXPORT_COLUMNS = [
    "item_id",
    "subject_code",
    "concept",
    "module",
    "question_type",
    "stem",
    "options",
    "proposed_correct_answer",
    "key_points",
    "citation",
    "decision",
    "edited_stem",
    "edited_options",
    "edited_answer",
    "reviewer_name",
]

QUEUE_EXPORT_COLUMNS = EXPORT_COLUMNS + ["triage_outcome", "triage_reasons"]


async def _resolve_subject_id(session: AsyncSession, subject_arg: Optional[str]) -> Optional[uuid.UUID]:
    if not subject_arg:
        return None
    raw = subject_arg.strip()
    try:
        return uuid.UUID(raw)
    except ValueError:
        row = (
            await session.execute(select(Subject.id).where(Subject.code == raw.upper()))
        ).scalar_one_or_none()
        if row is None:
            raise ValueError(f"Subject not found for code/id: {subject_arg!r}")
        return row


async def export_drafts_to_csv(
    *,
    output_path: Path,
    subject: Optional[str] = None,
    concept: Optional[str] = None,
    queue: str = "all",
    sidecar_path: Optional[Path] = None,
    seed: int = 42,
    spot_fraction: float = SPOT_CHECK_SAMPLE_FRACTION,
    spot_min: int = SPOT_CHECK_MIN_SAMPLES,
    db: Optional[AsyncSession] = None,
) -> int:
    """Write DRAFT QuestionBankItem rows to CSV and return the number of exported rows."""
    norm_queue = (queue or "all").strip().lower()
    if norm_queue not in ("all", "needs_review", "spot_check"):
        raise ValueError(f"Invalid --queue {queue!r}; expected all, needs_review, or spot_check")

    async def _run(session: AsyncSession) -> int:
        subject_id = await _resolve_subject_id(session, subject)
        stmt = (
            select(QuestionBankItem, Subject.code, Concept.topic, Concept.canonical_key)
            .join(Subject, QuestionBankItem.subject_id == Subject.id)
            .outerjoin(Concept, QuestionBankItem.concept_id == Concept.id)
            .where(QuestionBankItem.status == "DRAFT")
        )
        if subject_id is not None:
            stmt = stmt.where(QuestionBankItem.subject_id == subject_id)
        if concept:
            c_raw = concept.strip()
            try:
                c_uuid = uuid.UUID(c_raw)
                stmt = stmt.where(QuestionBankItem.concept_id == c_uuid)
            except ValueError:
                stmt = stmt.where(
                    (Concept.canonical_key == c_raw.lower()) | (Concept.topic == c_raw)
                )

        stmt = stmt.order_by(Subject.code.asc(), QuestionBankItem.created_at.asc(), QuestionBankItem.id.asc())
        rows = list((await session.execute(stmt)).all())

        # Load sidecar triage records keyed by content_hash when queue != 'all' or sidecar_path given
        sidecar_records: Dict[str, Dict[str, Any]] = {}
        if sidecar_path is not None:
            sidecar_records.update(load_triage_records(Path(sidecar_path)))
        elif norm_queue != "all":
            subj_codes = {sc for _it, sc, _t, _k in rows if sc}
            if subject and not subj_codes:
                subj_codes = {subject.strip().upper()}
            for sc in subj_codes:
                sidecar_records.update(load_triage_records(default_sidecar_path(sc)))

        selected_rows = rows
        if norm_queue == "needs_review":
            selected_rows = [
                r
                for r in rows
                if (sidecar_records.get(r[0].content_hash) or {}).get("outcome") == "NEEDS_REVIEW"
            ]
        elif norm_queue == "spot_check":
            auto_pass_rows = [
                r
                for r in rows
                if (sidecar_records.get(r[0].content_hash) or {}).get("outcome") == "AUTO_PASS"
            ]
            # Order deterministically by UUID before seeded sampling
            auto_pass_rows.sort(key=lambda r: str(r[0].id))
            idxs = select_spot_check_indices(
                len(auto_pass_rows),
                fraction=spot_fraction,
                min_count=spot_min,
                seed=seed,
            )
            selected_rows = [auto_pass_rows[i] for i in idxs]

        use_triage_cols = norm_queue != "all" or sidecar_path is not None
        columns = QUEUE_EXPORT_COLUMNS if use_triage_cols else EXPORT_COLUMNS

        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        with out_file.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=columns)
            writer.writeheader()
            for item, subj_code, concept_topic, concept_key in selected_rows:
                rec = {
                    "item_id": str(item.id),
                    "subject_code": subj_code or "",
                    "concept": concept_topic or concept_key or "",
                    "module": item.module or "",
                    "question_type": item.question_type,
                    "stem": item.stem,
                    "options": json.dumps(item.options, ensure_ascii=False) if item.options is not None else "",
                    "proposed_correct_answer": item.correct_answer or "",
                    "key_points": json.dumps(item.key_points, ensure_ascii=False) if item.key_points is not None else "",
                    "citation": json.dumps(item.citation, ensure_ascii=False) if item.citation is not None else "",
                    "decision": "",
                    "edited_stem": "",
                    "edited_options": "",
                    "edited_answer": "",
                    "reviewer_name": "",
                }
                if use_triage_cols:
                    t_rec = sidecar_records.get(item.content_hash) or {}
                    rec["triage_outcome"] = str(t_rec.get("outcome") or "")
                    reasons = t_rec.get("reasons") or []
                    rec["triage_reasons"] = "; ".join(str(x) for x in reasons) if isinstance(reasons, list) else str(reasons)
                writer.writerow(rec)
        return len(selected_rows)

    if db is not None:
        return await _run(db)
    async with async_session_factory() as session:
        return await _run(session)


def main() -> None:
    parser = argparse.ArgumentParser(description="Export DRAFT question bank items to CSV for review.")
    parser.add_argument("--output", required=True, help="Destination CSV path.")
    parser.add_argument("--subject", default=None, help="Optional subject code or UUID filter.")
    parser.add_argument("--concept", default=None, help="Optional concept canonical_key, topic, or UUID filter.")
    parser.add_argument(
        "--queue",
        default="all",
        choices=["all", "needs_review", "spot_check"],
        help="Triage queue filter: all, needs_review, or spot_check (seeded 20%% / min 30 sample of AUTO_PASS).",
    )
    parser.add_argument("--sidecar-path", default=None, help="Optional triage JSONL sidecar path.")
    parser.add_argument("--seed", type=int, default=42, help="PRNG seed for spot_check sampling.")
    parser.add_argument("--spot-fraction", type=float, default=SPOT_CHECK_SAMPLE_FRACTION, help="Spot-check sample fraction (default 0.20).")
    parser.add_argument("--spot-min", type=int, default=SPOT_CHECK_MIN_SAMPLES, help="Minimum spot-check sample size when available (default 30).")
    args = parser.parse_args()

    count = asyncio.run(
        export_drafts_to_csv(
            output_path=Path(args.output),
            subject=args.subject,
            concept=args.concept,
            queue=args.queue,
            sidecar_path=Path(args.sidecar_path) if args.sidecar_path else None,
            seed=args.seed,
            spot_fraction=args.spot_fraction,
            spot_min=args.spot_min,
        )
    )
    print(f"Exported {count} DRAFT question bank item(s) [queue={args.queue}] to {args.output}")


if __name__ == "__main__":
    main()
