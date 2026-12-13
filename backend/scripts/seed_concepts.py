"""Idempotent concept seeding script from DocumentChunk metadata and Subject records.

Usage:
    cd backend
    python -m scripts.seed_concepts
"""
import asyncio
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional, Tuple
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

# Ensure backend/ is importable when invoked directly as `python scripts/seed_concepts.py`
_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.models.academic_document import AcademicDocument  # noqa: E402
from app.db.models.concept import Concept  # noqa: E402
from app.db.models.document_chunk import DocumentChunk  # noqa: E402
from app.db.models.quiz import Quiz, QuizQuestion  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.services.concepts import (  # noqa: E402
    is_usable_topic,
    normalize_canonical_key,
    normalize_module_label,
    resolve_concept,
)


@dataclass
class SeedConceptsSummary:
    total_chunks: int = 0
    chunks_usable: int = 0
    chunks_no_usable_topic: int = 0
    concepts_created: int = 0
    concepts_existing: int = 0
    concepts_per_subject_module: Dict[str, Dict[str, int]] = field(default_factory=dict)
    total_questions: int = 0
    questions_mappable: int = 0
    questions_unmappable_no_subject: int = 0
    questions_unmappable_no_topic: int = 0


async def seed_concepts(db: Optional[AsyncSession] = None) -> SeedConceptsSummary:
    """Seed Concept rows idempotently from DocumentChunk metadata and summarize coverage."""

    async def _run(session: AsyncSession) -> SeedConceptsSummary:
        summary = SeedConceptsSummary()

        # Pre-load existing concept keys to distinguish created vs already existing
        existing_keys: set[Tuple[uuid.UUID, str]] = set(
            (await session.execute(select(Concept.subject_id, Concept.canonical_key))).all()
        )

        # Stream chunks joined with AcademicDocument and Subject
        chunk_stmt = (
            select(DocumentChunk, AcademicDocument.subject_id, Subject.code)
            .join(AcademicDocument, DocumentChunk.document_id == AcademicDocument.id)
            .join(Subject, AcademicDocument.subject_id == Subject.id)
        )
        rows = (await session.execute(chunk_stmt)).all()

        seen_in_run: set[Tuple[uuid.UUID, str]] = set()
        per_subj_mod: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))

        for chunk, subject_id, subject_code in rows:
            summary.total_chunks += 1
            meta = chunk.metadata_json if isinstance(chunk.metadata_json, dict) else {}
            raw_topic = meta.get("topic") or meta.get("section")
            raw_module = meta.get("module")

            if not is_usable_topic(raw_topic):
                summary.chunks_no_usable_topic += 1
                continue

            summary.chunks_usable += 1
            key = normalize_canonical_key(raw_topic)
            if not key:
                summary.chunks_no_usable_topic += 1
                continue

            pair = (subject_id, key)
            if pair not in seen_in_run:
                seen_in_run.add(pair)
                concept = await resolve_concept(
                    subject_id=subject_id,
                    module=raw_module,
                    topic=raw_topic,
                    db=session,
                )
                if concept is not None:
                    if pair in existing_keys:
                        summary.concepts_existing += 1
                    else:
                        summary.concepts_created += 1
                        existing_keys.add(pair)
                    mod_label = concept.module or normalize_module_label(raw_module) or "(no module)"
                    per_subj_mod[subject_code][mod_label] += 1

        # Compute QuizQuestion mappability report
        q_stmt = select(QuizQuestion).options(selectinload(QuizQuestion.quiz))
        questions = (await session.execute(q_stmt)).scalars().all()
        summary.total_questions = len(questions)
        for q in questions:
            subj_id = q.quiz.subject_id if q.quiz else None
            if subj_id is None:
                summary.questions_unmappable_no_subject += 1
                continue
            cand_topic = q.topic or (q.quiz.topic if q.quiz else None)
            if not is_usable_topic(cand_topic):
                summary.questions_unmappable_no_topic += 1
                continue
            summary.questions_mappable += 1

        summary.concepts_per_subject_module = {
            subj: dict(mods) for subj, mods in sorted(per_subj_mod.items())
        }
        return summary

    if db is not None:
        return await _run(db)

    async with async_session_factory() as session:
        summary = await _run(session)
        await session.commit()
        return summary


def print_summary(summary: SeedConceptsSummary) -> None:
    print("=== Concept Seeding Coverage Summary ===")
    print(f"Total DocumentChunks inspected : {summary.total_chunks}")
    print(f"Chunks with usable topic       : {summary.chunks_usable}")
    print(f"Chunks with no usable topic    : {summary.chunks_no_usable_topic}")
    print(f"Concepts created               : {summary.concepts_created}")
    print(f"Concepts already existing      : {summary.concepts_existing}")
    print("\nConcepts seeded/found per Subject & Module:")
    if not summary.concepts_per_subject_module:
        print("  (none)")
    else:
        for subj_code, mods in summary.concepts_per_subject_module.items():
            total_subj = sum(mods.values())
            print(f"  {subj_code} (total={total_subj}):")
            for mod_name, cnt in sorted(mods.items()):
                print(f"    - {mod_name}: {cnt}")

    print("\n=== QuizQuestion Concept Mapping Report ===")
    print(f"Total QuizQuestions            : {summary.total_questions}")
    print(f"Mappable to a concept          : {summary.questions_mappable}")
    print(f"Unmappable (missing subject)   : {summary.questions_unmappable_no_subject}")
    print(f"Unmappable (no usable topic)   : {summary.questions_unmappable_no_topic}")


def main() -> None:
    from scripts._target_guard import guard_target

    guard_target(write=True)
    summary = asyncio.run(seed_concepts())
    print_summary(summary)


if __name__ == "__main__":
    main()
