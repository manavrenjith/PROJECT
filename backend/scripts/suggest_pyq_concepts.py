"""Generate human-review CSV of top-3 concept suggestions for untagged PYQ items.

Read-only with respect to the database: never modifies pyq_items.concept_id.

Usage:
  cd backend
  python -m scripts.suggest_pyq_concepts --output suggestions.csv [--subject CST401]
"""
import argparse
import asyncio
import csv
import math
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.models.concept import Concept  # noqa: E402
from app.db.models.pyq_item import PyqItem  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.services.embedding import EmbeddingService, get_embedding_service  # noqa: E402


@dataclass
class SuggestSummary:
    items_processed: int = 0
    rows_written: int = 0
    output_path: str = ""


def _cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


async def suggest_pyq_concepts(
    output_csv_path: str | Path,
    *,
    subject_code: Optional[str] = None,
    top_k: int = 3,
    db: Optional[AsyncSession] = None,
    embedding_service: Optional[EmbeddingService] = None,
) -> SuggestSummary:
    """Rank subject concepts by embedding similarity for untagged PYQ items and write a review CSV.

    Does not write concept_id to the database.
    """
    emb_svc = embedding_service or get_embedding_service()
    out_path = Path(output_csv_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    async def _run(session: AsyncSession) -> SuggestSummary:
        stmt = (
            select(PyqItem, Subject.code)
            .join(Subject, PyqItem.subject_id == Subject.id)
            .where(PyqItem.concept_id.is_(None))
            .order_by(Subject.code.asc(), PyqItem.exam_year.desc(), PyqItem.question_no.asc())
        )
        if subject_code:
            stmt = stmt.where(Subject.code == subject_code.strip().upper())

        item_rows = (await session.execute(stmt)).all()

        subject_ids = {item.subject_id for item, _ in item_rows}
        concepts_by_subject: Dict[uuid.UUID, List[Concept]] = {sid: [] for sid in subject_ids}
        if subject_ids:
            c_stmt = (
                select(Concept)
                .where(Concept.subject_id.in_(subject_ids))
                .order_by(Concept.topic.asc())
            )
            for c in (await session.execute(c_stmt)).scalars().all():
                concepts_by_subject.setdefault(c.subject_id, []).append(c)

        concept_vecs: Dict[uuid.UUID, List[float]] = {}
        for sid, concepts in concepts_by_subject.items():
            if not concepts:
                continue
            vecs = emb_svc.generate_embeddings([c.topic for c in concepts])
            for c, vec in zip(concepts, vecs):
                concept_vecs[c.id] = vec

        q_vecs: List[List[float]] = []
        if item_rows:
            q_vecs = emb_svc.generate_embeddings([item.question_text for item, _ in item_rows])

        fieldnames = [
            "pyq_item_id",
            "subject_code",
            "exam_year",
            "exam_session",
            "question_no",
            "sub_part",
            "module",
            "question_text",
        ]
        for rank in range(1, top_k + 1):
            fieldnames.extend(
                [
                    f"suggestion_{rank}_concept_id",
                    f"suggestion_{rank}_topic",
                    f"suggestion_{rank}_score",
                ]
            )

        rows_written = 0
        with out_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()

            for (item, s_code), q_vec in zip(item_rows, q_vecs):
                candidates = concepts_by_subject.get(item.subject_id, [])
                scored: List[Tuple[float, Concept]] = []
                for c in candidates:
                    c_vec = concept_vecs.get(c.id)
                    if c_vec is None:
                        continue
                    score = _cosine_similarity(q_vec, c_vec)
                    scored.append((score, c))
                scored.sort(key=lambda pair: (-pair[0], pair[1].topic))
                top_matches = scored[:top_k]

                row_dict: Dict[str, str] = {
                    "pyq_item_id": str(item.id),
                    "subject_code": s_code,
                    "exam_year": str(item.exam_year),
                    "exam_session": item.exam_session or "",
                    "question_no": item.question_no,
                    "sub_part": item.sub_part or "",
                    "module": item.module or "",
                    "question_text": item.question_text,
                }
                for rank in range(1, top_k + 1):
                    if rank <= len(top_matches):
                        score, concept = top_matches[rank - 1]
                        row_dict[f"suggestion_{rank}_concept_id"] = str(concept.id)
                        row_dict[f"suggestion_{rank}_topic"] = concept.topic
                        row_dict[f"suggestion_{rank}_score"] = f"{score:.4f}"
                    else:
                        row_dict[f"suggestion_{rank}_concept_id"] = ""
                        row_dict[f"suggestion_{rank}_topic"] = ""
                        row_dict[f"suggestion_{rank}_score"] = ""

                writer.writerow(row_dict)
                rows_written += 1

        return SuggestSummary(
            items_processed=len(item_rows),
            rows_written=rows_written,
            output_path=str(out_path),
        )

    if db is not None:
        return await _run(db)

    async with async_session_factory() as session:
        return await _run(session)


def main() -> None:
    parser = argparse.ArgumentParser(description="Suggest concepts for untagged PYQ items (read-only).")
    parser.add_argument("--output", required=True, help="Output CSV path for human review.")
    parser.add_argument("--subject", default=None, help="Optional subject code filter (e.g., CST401).")
    parser.add_argument("--top-k", type=int, default=3, help="Number of suggestions per item (default: 3).")
    args = parser.parse_args()
    summary = asyncio.run(
        suggest_pyq_concepts(args.output, subject_code=args.subject, top_k=max(1, args.top_k))
    )
    print(
        f"Processed {summary.items_processed} untagged PYQ items; "
        f"wrote {summary.rows_written} suggestion rows to {summary.output_path}."
    )


if __name__ == "__main__":
    main()
