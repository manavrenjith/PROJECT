"""Report per-subject content readiness (notes chunks, PYQs, concepts, and bank items).

Usage:
    cd backend
    python -m scripts.content_coverage [--min-papers 3] [--min-bank-per-concept 5] [--bank-informational]
"""

from __future__ import annotations

import argparse
import asyncio
from collections import defaultdict
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402
from app.db.models.academic_document import AcademicDocument  # noqa: E402
from app.db.models.concept import Concept  # noqa: E402
from app.db.models.document_chunk import DocumentChunk  # noqa: E402
from app.db.models.pyq_item import PyqItem  # noqa: E402
from app.db.models.question_bank_item import QuestionBankItem  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.services.concepts import normalize_module_label  # noqa: E402
from scripts._target_guard import guard_target  # noqa: E402


async def collect_content_coverage(
    session: AsyncSession,
    *,
    subject_code: Optional[str] = None,
    min_papers: int = 3,
    min_bank_per_concept: int = 5,
    bank_informational: bool = False,
) -> List[Dict[str, Any]]:
    stmt = select(Subject).order_by(Subject.code.asc())
    if subject_code:
        stmt = stmt.where(Subject.code == subject_code.strip().upper())
    subjects = list((await session.execute(stmt)).scalars().all())

    report: List[Dict[str, Any]] = []
    for subj in subjects:
        concepts = list(
            (await session.execute(select(Concept).where(Concept.subject_id == subj.id))).scalars().all()
        )
        concept_modules = {normalize_module_label(c.module) or "Unassigned" for c in concepts if c.module}

        # Notes chunks per module
        chunk_rows = (
            await session.execute(
                select(DocumentChunk.metadata_json)
                .join(AcademicDocument, DocumentChunk.document_id == AcademicDocument.id)
                .where(
                    AcademicDocument.subject_id == subj.id,
                    AcademicDocument.document_type == "notes",
                )
            )
        ).scalars().all()
        chunks_by_mod: Dict[str, int] = defaultdict(int)
        for meta in chunk_rows:
            mod = normalize_module_label((meta or {}).get("module")) or "Unassigned"
            chunks_by_mod[mod] += 1

        # PYQ items
        pyq_rows = (
            await session.execute(
                select(PyqItem.module, PyqItem.paper_code, PyqItem.exam_year, PyqItem.concept_id, PyqItem.review_status)
                .where(PyqItem.subject_id == subj.id)
            )
        ).all()
        pyq_modules = {normalize_module_label(m) for m, *_ in pyq_rows if m}
        tagged_papers = {
            (pc or str(yr))
            for _, pc, yr, cid, rst in pyq_rows
            if cid is not None and (rst or "").upper() == "REVIEWED"
        }
        tagged_items = sum(1 for _, _, _, cid, _ in pyq_rows if cid is not None)
        reviewed_pyq_items = sum(1 for _, _, _, cid, rst in pyq_rows if cid is not None and (rst or "").upper() == "REVIEWED")

        # Question bank items by status
        bank_rows = (
            await session.execute(
                select(QuestionBankItem.status, func.count(QuestionBankItem.id))
                .where(QuestionBankItem.subject_id == subj.id)
                .group_by(QuestionBankItem.status)
            )
        ).all()
        bank_by_status = {str(st): int(cnt) for st, cnt in bank_rows}
        reviewed_bank = bank_by_status.get("REVIEWED", 0)

        all_modules = sorted(concept_modules | pyq_modules | set(chunks_by_mod.keys()))
        if not all_modules:
            all_modules = ["Module 1", "Module 2", "Module 3", "Module 4", "Module 5"]

        blockers: List[str] = []
        infos: List[str] = []
        missing_notes_mods = [m for m in all_modules if m != "Unassigned" and chunks_by_mod.get(m, 0) == 0]
        if missing_notes_mods:
            blockers.append(f"0 notes chunks in {', '.join(missing_notes_mods)}")
        if len(tagged_papers) < min_papers:
            blockers.append(f"only {len(tagged_papers)}/{min_papers} papers tagged+reviewed")

        req_bank = len(concepts) * min_bank_per_concept
        if len(concepts) > 0 and reviewed_bank < req_bank:
            msg = f"reviewed bank items {reviewed_bank}/{req_bank} ({min_bank_per_concept}/concept)"
            if bank_informational:
                infos.append(msg)
            else:
                blockers.append(msg)

        report.append(
            {
                "code": subj.code,
                "name": subj.name,
                "branch": subj.branch,
                "semester": subj.semester,
                "modules": all_modules,
                "notes_chunks_by_module": {m: chunks_by_mod.get(m, 0) for m in all_modules},
                "total_notes_chunks": sum(chunks_by_mod.values()),
                "concepts_count": len(concepts),
                "pyq_items_total": len(pyq_rows),
                "pyq_items_tagged": tagged_items,
                "pyq_items_reviewed": reviewed_pyq_items,
                "tagged_papers_count": len(tagged_papers),
                "bank_by_status": bank_by_status,
                "demo_ready": len(blockers) == 0,
                "blockers": blockers,
                "info_warnings": infos,
            }
        )
    return report


def print_coverage_report(report: List[Dict[str, Any]]) -> None:
    if not report:
        print("No subjects found.")
        return
    for s in report:
        status = "DEMO-READY" if s["demo_ready"] else "NOT DEMO-READY"
        print(f"=== {s['code']} ({s['name']}) [{s['branch']}/{s['semester']}] -> {status} ===")
        print(
            f"  Concepts: {s['concepts_count']} | PYQ items: {s['pyq_items_reviewed']}/{s['pyq_items_total']} reviewed+tagged "
            f"across {s['tagged_papers_count']} papers | Bank: {s['bank_by_status'] or {}}"
        )
        chunks_str = ", ".join(f"{m}={cnt}" for m, cnt in s["notes_chunks_by_module"].items())
        print(f"  Notes chunks (total={s['total_notes_chunks']}): {chunks_str}")
        if s["blockers"]:
            print(f"  Blockers: {'; '.join(s['blockers'])}")
        if s["info_warnings"]:
            print(f"  Info: {'; '.join(s['info_warnings'])}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Check per-subject demo readiness and content coverage.")
    parser.add_argument("--subject-code", default=None, help="Optional filter for one subject code.")
    parser.add_argument("--min-papers", type=int, default=3)
    parser.add_argument("--min-bank-per-concept", type=int, default=5)
    parser.add_argument("--bank-informational", action="store_true", help="Treat bank threshold as informational only.")
    args = parser.parse_args()

    settings = get_settings()
    guard_target(database_url=settings.DATABASE_URL, write=False, app_env=settings.APP_ENV)

    async def _run() -> List[Dict[str, Any]]:
        async with async_session_factory() as session:
            return await collect_content_coverage(
                session,
                subject_code=args.subject_code,
                min_papers=args.min_papers,
                min_bank_per_concept=args.min_bank_per_concept,
                bank_informational=args.bank_informational,
            )

    rep = asyncio.run(_run())
    print_coverage_report(rep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
