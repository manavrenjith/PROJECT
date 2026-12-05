"""Export DRAFT question bank items to a CSV file for offline human review.

Usage:
    cd backend
    python -m scripts.bank_export_drafts --output drafts.csv [--subject CST401] [--concept bfs]
"""

import argparse
import asyncio
import csv
import json
import sys
import uuid
from pathlib import Path
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.models.concept import Concept  # noqa: E402
from app.db.models.question_bank_item import QuestionBankItem  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402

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
    db: Optional[AsyncSession] = None,
) -> int:
    """Write DRAFT QuestionBankItem rows to CSV and return the number of exported rows."""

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
        rows = (await session.execute(stmt)).all()

        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        with out_file.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=EXPORT_COLUMNS)
            writer.writeheader()
            for item, subj_code, concept_topic, concept_key in rows:
                writer.writerow(
                    {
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
                )
        return len(rows)

    if db is not None:
        return await _run(db)
    async with async_session_factory() as session:
        return await _run(session)


def main() -> None:
    parser = argparse.ArgumentParser(description="Export DRAFT question bank items to CSV for review.")
    parser.add_argument("--output", required=True, help="Destination CSV path.")
    parser.add_argument("--subject", default=None, help="Optional subject code or UUID filter.")
    parser.add_argument("--concept", default=None, help="Optional concept canonical_key, topic, or UUID filter.")
    args = parser.parse_args()

    count = asyncio.run(
        export_drafts_to_csv(
            output_path=Path(args.output),
            subject=args.subject,
            concept=args.concept,
        )
    )
    print(f"Exported {count} DRAFT question bank item(s) to {args.output}")


if __name__ == "__main__":
    main()
