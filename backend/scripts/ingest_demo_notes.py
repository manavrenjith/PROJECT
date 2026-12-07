"""Ingest a small synthetic notes PDF for DEMO101 through the real DocumentProcessor pipeline.

Dev-guarded: requires --i-know-this-is-dev, a non-production DATABASE_URL, and a DEMO* subject.
Uses real DocumentChunker, EmbeddingService (SentenceTransformer), QdrantService (non-in-memory),
DocumentChunk persistence, and BM25Service — never fakes the vector store.

Usage:
    cd backend
    python -m scripts.ingest_demo_notes --i-know-this-is-dev --subject-code DEMO101
"""

import argparse
import asyncio
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import Settings, get_settings  # noqa: E402
from app.db.models.academic_document import AcademicDocument  # noqa: E402
from app.db.models.document_chunk import DocumentChunk  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.services.chunker import get_document_chunker  # noqa: E402
from app.services.embedding import EmbeddingService  # noqa: E402
from app.services.processor import DocumentProcessor  # noqa: E402
from app.services.qdrant import QdrantService  # noqa: E402
from app.services.storage import StorageService  # noqa: E402
from scripts.seed_demo_student import DEFAULT_DEMO_SUBJECT_CODE, assert_dev_database  # noqa: E402


DEMO_NOTES_FILENAME = "demo101_synthetic_notes.pdf"
DEMO_NOTES_TITLE = "DEMO101 Synthetic Study Notes (Modules 1-5)"

SYNTHETIC_PAGES: List[List[str]] = [
    [
        "[SYNTHETIC DEMO NOTES - NOT REAL COURSE MATERIAL] Module 1: Heuristic Search",
        "A Star Search evaluates nodes using f(n) = g(n) + h(n), where g(n) is the exact",
        "path cost from start to node n and h(n) is the heuristic estimate to the goal.",
        "When h(n) is admissible, A Star Search expands optimal paths first and guarantees",
        "an optimal solution. Heuristic Admissibility requires 0 <= h(n) <= h*(n), meaning",
        "h(n) never overestimates the true minimum remaining cost h*(n) to any goal state.",
        "",
        "[SYNTHETIC DEMO NOTES] Module 2: Adversarial Search and Constraints",
        "Alpha Beta Pruning eliminates minimax branches that cannot affect the root choice.",
        "Alpha tracks the best lower bound along the path for MAX, and beta tracks the",
        "best upper bound along the path for MIN. Pruning occurs whenever beta <= alpha.",
        "Constraint Satisfaction problems define variables X, domains D, and constraints C.",
        "Arc consistency (AC-3) and backtracking with MRV reduce constraint search domains.",
    ],
    [
        "[SYNTHETIC DEMO NOTES - NOT REAL COURSE MATERIAL] Module 3: Logic & Inference",
        "Propositional Resolution converts clauses to Conjunctive Normal Form (CNF) and",
        "resolves complementary literals (P or Q) and (not P or R) into (Q or R).",
        "Proof by refutation derives the empty clause when a negated goal contradicts KB.",
        "First Order Logic extends propositional logic with predicates, quantifiers",
        "(universal forall, existential exists), functions, and unification with Skolemization.",
        "",
        "[SYNTHETIC DEMO NOTES] Modules 4-5: Probabilistic & Inductive Learning",
        "Bayesian Networks represent joint distributions via directed acyclic graphs",
        "using conditional probability tables P(X | Parents(X)) and d-separation independence.",
        "Decision Tree Learning (ID3) splits attributes by maximizing Information Gain,",
        "computed from Shannon entropy reduction across training partitions.",
    ],
]


def _pdf_escape(line: str) -> str:
    return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_synthetic_notes_pdf(pages: Optional[List[List[str]]] = None) -> bytes:
    """Build a minimal valid PDF-1.4 document with extractable Helvetica text."""
    page_lines = pages or SYNTHETIC_PAGES
    objects: List[bytes] = []

    page_obj_ids = [4 + 2 * i for i in range(len(page_lines))]
    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [ {kids_str} ] /Count {len(page_lines)} >>".encode("ascii"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    for idx, lines in enumerate(page_lines):
        page_id = 4 + 2 * idx
        content_id = page_id + 1
        stream_parts = ["BT", "/F1 10 Tf", "50 760 Td", "14 TL"]
        for line in lines:
            stream_parts.append(f"({_pdf_escape(line)}) Tj T*")
        stream_parts.append("ET")
        stream_bytes = "\n".join(stream_parts).encode("latin-1", errors="replace")

        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
            ).encode("ascii")
        )
        objects.append(
            b"<< /Length " + str(len(stream_bytes)).encode("ascii") + b" >>\nstream\n" + stream_bytes + b"\nendstream"
        )

    buf = bytearray(b"%PDF-1.4\n")
    offsets: List[int] = [0]
    for obj_num, obj_body in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        buf.extend(obj_body)
        buf.extend(b"\nendobj\n")

    xref_offset = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(buf)


class _SyntheticNotesStorage(StorageService):
    """In-process byte provider for the synthetic demo notes PDF (no cloud bucket needed)."""

    def __init__(self, pdf_bytes: bytes, settings: Settings):
        super().__init__(settings=settings)
        self._pdf_bytes = pdf_bytes

    async def download_file(self, storage_path: str) -> bytes:
        return self._pdf_bytes


async def ingest_demo_notes(
    *,
    subject_code: str = DEFAULT_DEMO_SUBJECT_CODE,
    i_know_this_is_dev: bool = False,
    database_url: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Ingest synthetic DEMO101 notes through DocumentProcessor (chunk + embed + Qdrant + BM25)."""
    cfg = settings or get_settings()
    db_url = database_url or cfg.DATABASE_URL
    assert_dev_database(db_url, i_know_this_is_dev=i_know_this_is_dev, app_env=cfg.APP_ENV)

    norm_code = subject_code.strip().upper()
    if not norm_code.startswith("DEMO"):
        raise RuntimeError(
            f"Refusing to ingest synthetic demo notes onto non-DEMO subject '{norm_code}'."
        )

    if not (cfg.QDRANT_URL or "").strip():
        raise RuntimeError(
            "QDRANT_URL is not configured. A live Qdrant vector store (e.g. local Docker qdrant/qdrant) "
            "is required so ingestion vectors persist across CLI and uvicorn processes."
        )

    qdrant = QdrantService(settings=cfg)
    try:
        qdrant.client.get_collections()
    except Exception as exc:
        raise RuntimeError(
            f"Vector store unreachable at QDRANT_URL='{cfg.QDRANT_URL}': {exc}"
        ) from exc

    emb = EmbeddingService(settings=cfg)
    if emb.is_test_env:
        raise RuntimeError("Refusing demo notes ingestion when APP_ENV='test' (mock embeddings active).")
    try:
        emb.generate_query_embedding("Check local embedding model availability")
    except Exception as exc:
        raise RuntimeError(
            f"Embedding model '{emb.model_name}' could not load locally: {exc}. "
            "Ensure sentence-transformers cache or network access to HuggingFace is available."
        ) from exc

    engine = create_async_engine(db_url, future=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            subj = (
                await session.execute(select(Subject).where(Subject.code == norm_code))
            ).scalar_one_or_none()
            if subj is None:
                raise RuntimeError(
                    f"Subject '{norm_code}' not found. Run scripts.seed_demo_student first."
                )

            doc = (
                await session.execute(
                    select(AcademicDocument).where(
                        AcademicDocument.subject_id == subj.id,
                        AcademicDocument.file_name == DEMO_NOTES_FILENAME,
                    )
                )
            ).scalar_one_or_none()
            if doc is None:
                doc = AcademicDocument(
                    id=uuid.uuid4(),
                    subject_id=subj.id,
                    title=DEMO_NOTES_TITLE,
                    document_type="notes",
                    file_name=DEMO_NOTES_FILENAME,
                    storage_path=f"demo/{DEMO_NOTES_FILENAME}",
                    file_url=f"local://demo/{DEMO_NOTES_FILENAME}",
                )
                session.add(doc)
                await session.commit()

            pdf_bytes = build_synthetic_notes_pdf()
            processor = DocumentProcessor(
                storage_service=_SyntheticNotesStorage(pdf_bytes, cfg),
                chunker=get_document_chunker(),
                embedding_service=emb,
                qdrant_service=qdrant,
            )
            job = await processor.process_document(doc.id, session=session)
            chunk_count = int(
                (
                    await session.execute(
                        select(func.count(DocumentChunk.id)).where(DocumentChunk.document_id == doc.id)
                    )
                ).scalar_one()
            )
            return {
                "subject_code": subj.code,
                "document_id": str(doc.id),
                "job_status": job.status,
                "chunk_count": chunk_count,
                "qdrant_url": cfg.QDRANT_URL,
                "collection": qdrant.collection_name,
                "embedding_model": emb.model_name,
            }
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest synthetic DEMO101 notes via DocumentProcessor.")
    parser.add_argument("--i-know-this-is-dev", action="store_true", help="Required dev guard.")
    parser.add_argument("--subject-code", default=DEFAULT_DEMO_SUBJECT_CODE, help="Target DEMO* subject code.")
    parser.add_argument("--database-url", default=None, help="Optional DATABASE_URL override.")
    args = parser.parse_args()

    try:
        res = asyncio.run(
            ingest_demo_notes(
                subject_code=args.subject_code,
                i_know_this_is_dev=args.i_know_this_is_dev,
                database_url=args.database_url,
            )
        )
    except Exception as exc:
        print(f"[FAIL] ingest_demo_notes: {exc}", file=sys.stderr)
        return 1

    print(
        f"[PASS] ingest_demo_notes: subject={res['subject_code']} doc_id={res['document_id']} "
        f"chunks={res['chunk_count']} status={res['job_status']} "
        f"qdrant={res['qdrant_url']} ({res['collection']}) model={res['embedding_model']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
