"""Create DRAFT PYQ items in question_bank_items from pyq_items rows with stem + answer/key_points.

Usage:
    cd backend
    python -m scripts.bank_from_pyq [--subject CST401] [--answers-csv pyq_answers.csv]
"""

import argparse
import asyncio
import csv
import json
import sys
import uuid
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.models.pyq_item import PyqItem  # noqa: E402
from app.db.models.question_bank_item import QuestionBankItem  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.services.question_bank import capture_draft  # noqa: E402


@dataclass
class BankFromPyqSummary:
    total_pyq_rows: int = 0
    created_drafts: int = 0
    already_present: int = 0
    skipped: int = 0
    skip_reasons: Dict[str, int] = field(default_factory=dict)


def _load_answers_map(answers_csv: Optional[Path]) -> Dict[str, Dict[str, Any]]:
    if answers_csv is None:
        return {}
    mapping: Dict[str, Dict[str, Any]] = {}
    with Path(answers_csv).open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            pid = (row.get("pyq_item_id") or "").strip()
            if pid:
                mapping[pid] = row
    return mapping


async def import_bank_from_pyq(
    *,
    subject: Optional[str] = None,
    answers_csv: Optional[Path] = None,
    db: Optional[AsyncSession] = None,
) -> BankFromPyqSummary:
    """Promote eligible pyq_items rows into DRAFT question_bank_items; report skipped rows & reasons."""
    answers_map = _load_answers_map(answers_csv)

    async def _run(session: AsyncSession) -> BankFromPyqSummary:
        summary = BankFromPyqSummary()
        reasons: Counter[str] = Counter()

        stmt = select(PyqItem).order_by(PyqItem.subject_id.asc(), PyqItem.exam_year.asc(), PyqItem.id.asc())
        if subject:
            raw = subject.strip()
            try:
                subj_uuid = uuid.UUID(raw)
                stmt = stmt.where(PyqItem.subject_id == subj_uuid)
            except ValueError:
                stmt = stmt.join(Subject, PyqItem.subject_id == Subject.id).where(Subject.code == raw.upper())

        pyq_rows = list((await session.execute(stmt)).scalars().all())
        summary.total_pyq_rows = len(pyq_rows)

        existing_bank_ids = set(
            (
                await session.execute(
                    select(QuestionBankItem.pyq_item_id).where(QuestionBankItem.pyq_item_id.is_not(None))
                )
            )
            .scalars()
            .all()
        )

        for pyq in pyq_rows:
            stem = (pyq.question_text or "").strip()
            if not stem:
                summary.skipped += 1
                reasons["empty_question_text"] += 1
                continue

            extra = answers_map.get(str(pyq.id), {})
            correct_answer = (getattr(pyq, "correct_answer", None) or extra.get("correct_answer") or "").strip() or None
            raw_kp = getattr(pyq, "key_points", None) or extra.get("key_points")
            if isinstance(raw_kp, str) and raw_kp.strip():
                try:
                    parsed = json.loads(raw_kp)
                    key_points = parsed if isinstance(parsed, list) else [x.strip() for x in raw_kp.split(";") if x.strip()]
                except Exception:
                    key_points = [x.strip() for x in raw_kp.split(";") if x.strip()]
            elif isinstance(raw_kp, list):
                key_points = raw_kp
            else:
                key_points = None

            if not correct_answer and not key_points:
                summary.skipped += 1
                reasons["missing_answer_and_key_points"] += 1
                continue

            q_type = (extra.get("question_type") or ("SHORT" if pyq.part == "A" or pyq.marks <= 4 else "LONG")).strip().upper()
            raw_opts = extra.get("options")
            options = None
            if raw_opts and raw_opts.strip():
                try:
                    parsed_opts = json.loads(raw_opts)
                    if isinstance(parsed_opts, list):
                        options = parsed_opts
                except Exception:
                    options = [o.strip() for o in raw_opts.split("|") if o.strip()]

            if q_type == "MCQ" and (not options or not correct_answer):
                summary.skipped += 1
                reasons["mcq_missing_options_or_answer"] += 1
                continue

            already = pyq.id in existing_bank_ids
            citation = {
                "document_id": str(pyq.source_document_id) if pyq.source_document_id else None,
                "exam_year": pyq.exam_year,
                "exam_session": pyq.exam_session,
                "paper_code": pyq.paper_code,
                "question_no": pyq.question_no,
                "sub_part": pyq.sub_part,
            }
            created_id = await capture_draft(
                session,
                subject_id=pyq.subject_id,
                concept_id=pyq.concept_id,
                question_dict={
                    "question_type": q_type,
                    "stem": stem,
                    "options": options,
                    "correct_answer": correct_answer,
                    "key_points": key_points,
                    "marks": pyq.marks,
                },
                source="PYQ",
                citation=citation,
                module=pyq.module,
                pyq_item_id=pyq.id,
                marks=pyq.marks,
            )
            if created_id is None:
                summary.skipped += 1
                reasons["capture_validation_failed"] += 1
            elif already:
                summary.already_present += 1
            else:
                summary.created_drafts += 1
                existing_bank_ids.add(pyq.id)

        summary.skip_reasons = dict(reasons)
        await session.flush()
        return summary

    if db is not None:
        return await _run(db)
    async with async_session_factory() as session:
        summary = await _run(session)
        await session.commit()
        return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Create DRAFT PYQ bank items from pyq_items rows.")
    parser.add_argument("--subject", default=None, help="Optional subject code or UUID filter.")
    parser.add_argument("--answers-csv", default=None, help="Optional CSV providing answers/key_points keyed by pyq_item_id.")
    args = parser.parse_args()
    from scripts._target_guard import guard_target

    guard_target(write=True)

    summary = asyncio.run(
        import_bank_from_pyq(
            subject=args.subject,
            answers_csv=Path(args.answers_csv) if args.answers_csv else None,
        )
    )
    print(
        f"pyq_rows={summary.total_pyq_rows} created_drafts={summary.created_drafts} "
        f"already_present={summary.already_present} skipped={summary.skipped} "
        f"reasons={json.dumps(summary.skip_reasons)}"
    )


if __name__ == "__main__":
    main()
