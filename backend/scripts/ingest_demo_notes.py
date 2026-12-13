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

SYNTHETIC_MODULE_DOCS: List[Dict[str, Any]] = [
    {
        "module": "Module 1",
        "file_name": "demo101_module1_notes.pdf",
        "title": "DEMO101 Synthetic Study Notes - Module 1",
        "pages": [
            [
                "[SYNTHETIC DEMO NOTES - NOT REAL COURSE MATERIAL] DEMO101 Module 1: Heuristic Search",
                "A Star Search is an informed best-first graph search algorithm that evaluates",
                "every frontier node n using the evaluation function f(n) = g(n) + h(n). Here g(n)",
                "represents the exact accumulated path cost from the initial start state to node n,",
                "while h(n) is the heuristic function estimating the cheapest cost from node n to a",
                "goal state. Unlike Greedy Best-First Search which minimizes h(n) alone and Uniform",
                "Cost Search which minimizes g(n) alone, A Star Search balances path cost so far",
                "with estimated remaining cost, expanding minimum-f nodes using a priority queue.",
                "",
                "Heuristic Admissibility is the core mathematical property guaranteeing optimal",
                "paths in tree-search A Star Search. A heuristic function h(n) is admissible if and",
                "only if 0 <= h(n) <= h*(n) for every node n, where h*(n) denotes the true minimum",
                "cost from n to the nearest goal state. An admissible heuristic never overestimates",
                "the remaining distance. For example, straight-line Euclidean distance on a road map",
                "is admissible, whereas multiplying Manhattan distance by two can overestimate.",
                "Consistency (monotonicity) further requires h(n) <= c(n, a, n') + h(n'), ensuring",
                "f-values are non-decreasing along any path so graph-search A Star remains optimal.",
            ]
        ],
    },
    {
        "module": "Module 2",
        "file_name": "demo101_module2_notes.pdf",
        "title": "DEMO101 Synthetic Study Notes - Module 2",
        "pages": [
            [
                "[SYNTHETIC DEMO NOTES - NOT REAL COURSE MATERIAL] DEMO101 Module 2: Games and CSPs",
                "Alpha Beta Pruning optimizes minimax adversarial two-player zero-sum game trees",
                "by eliminating branches that cannot possibly influence the root MAX decision.",
                "During depth-first traversal, alpha stores the highest utility lower bound found so",
                "far for MAX along the active path, and beta stores the lowest utility upper bound",
                "found so far for MIN. Whenever beta <= alpha at any node, remaining sibling",
                "subtrees are pruned immediately. With optimal move ordering, alpha beta pruning",
                "reduces effective time complexity from O(b^d) to O(b^(d/2)) while returning the",
                "exact same optimal minimax move at the root.",
                "",
                "Constraint Satisfaction Problems (CSPs) are formulated as a triple (X, D, C) where",
                "X is a finite set of variables, D specifies domain values per variable, and C holds",
                "constraints restricting allowable simultaneous assignments. Backtracking search",
                "solves CSPs efficiently when paired with Minimum Remaining Values (MRV) variable",
                "ordering, Least Constraining Value (LCV) value ordering, Forward Checking, and",
                "Arc Consistency propagation via the AC-3 algorithm, which repeatedly removes",
                "unsupported domain values until every directed arc (Xi, Xj) is consistent.",
            ]
        ],
    },
    {
        "module": "Module 3",
        "file_name": "demo101_module3_notes.pdf",
        "title": "DEMO101 Synthetic Study Notes - Module 3",
        "pages": [
            [
                "[SYNTHETIC DEMO NOTES - NOT REAL COURSE MATERIAL] DEMO101 Module 3: Logic and Inference",
                "Propositional Resolution is a sound and refutation-complete inference rule for",
                "propositional logic. Every knowledge base formula is converted into Conjunctive",
                "Normal Form (CNF), a conjunction of disjunctions of literals. Given two clauses",
                "(P or Q) and (not P or R) containing complementary literals P and not P, resolution",
                "derives the resolvent clause (Q or R). Proof by refutation negates the query alpha,",
                "adds not alpha to KB in CNF, and repeatedly resolves pairs until deriving the",
                "empty clause (contradiction), proving KB entails alpha.",
                "",
                "First Order Logic (FOL) extends propositional logic with constants, predicates,",
                "functions, and universal (forall) and existential (exists) quantifiers over objects.",
                "First-order inference applies Universal Instantiation, Existential Instantiation",
                "(Skolemization eliminating existential quantifiers via Skolem constants/functions),",
                "and Robinson's Unification algorithm, which computes a Most General Unifier (MGU)",
                "substitution theta making two atomic sentences identical before resolution.",
            ]
        ],
    },
    {
        "module": "Module 4",
        "file_name": "demo101_module4_notes.pdf",
        "title": "DEMO101 Synthetic Study Notes - Module 4",
        "pages": [
            [
                "[SYNTHETIC DEMO NOTES - NOT REAL COURSE MATERIAL] DEMO101 Module 4: Bayesian Networks",
                "Bayesian Networks (belief networks) represent joint probability distributions",
                "compactly via a Directed Acyclic Graph (DAG) paired with Conditional Probability",
                "Tables (CPTs) P(X_i | Parents(X_i)) for each node. By the local Markov assumption,",
                "each variable is conditionally independent of its non-descendants given its parents,",
                "allowing the full joint probability to factor as the product over i of P(x_i | parents).",
                "D-separation characterizes conditional independence graphically via blocked paths",
                "across chain (A -> B -> C), common-cause (A <- B -> C), and collider (A -> B <- C)",
                "triples, where observing a collider or its descendant opens dependence.",
            ]
        ],
    },
    {
        "module": "Module 5",
        "file_name": "demo101_module5_notes.pdf",
        "title": "DEMO101 Synthetic Study Notes - Module 5",
        "pages": [
            [
                "[SYNTHETIC DEMO NOTES - NOT REAL COURSE MATERIAL] DEMO101 Module 5: Decision Tree Learning",
                "Decision Tree Learning (such as ID3 and C4.5) induces a classification tree",
                "from labelled training examples by recursively selecting the attribute that",
                "maximizes Information Gain at each internal node. Shannon Entropy H(S) measures",
                "class impurity of dataset S as minus sum over classes c of p_c * log2(p_c), where",
                "pure subsets have zero entropy and binary 50/50 splits have entropy 1.0 bit.",
                "Information Gain IG(S, A) equals H(S) minus the weighted average child entropy",
                "sum over values v of (|S_v| / |S|) * H(S_v). Gain Ratio normalizes Information",
                "Gain by split information to avoid biasing toward high-cardinality attributes,",
                "while reduced-error pruning and minimum description length prevent overfitting.",
            ]
        ],
    },
]

SYNTHETIC_PAGES: List[List[str]] = [
    line_group
    for mod in SYNTHETIC_MODULE_DOCS
    for line_group in mod["pages"]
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

            total_chunks = 0
            doc_ids: List[str] = []
            last_job_status = "COMPLETED"
            for mod_spec in SYNTHETIC_MODULE_DOCS:
                fname = mod_spec["file_name"]
                doc = (
                    await session.execute(
                        select(AcademicDocument).where(
                            AcademicDocument.subject_id == subj.id,
                            AcademicDocument.file_name == fname,
                        )
                    )
                ).scalar_one_or_none()
                if doc is None:
                    doc = AcademicDocument(
                        id=uuid.uuid4(),
                        subject_id=subj.id,
                        title=mod_spec["title"],
                        document_type="notes",
                        file_name=fname,
                        storage_path=f"demo/{fname}",
                        file_url=f"local://demo/{fname}",
                    )
                    session.add(doc)
                    await session.commit()

                pdf_bytes = build_synthetic_notes_pdf(mod_spec["pages"])
                processor = DocumentProcessor(
                    storage_service=_SyntheticNotesStorage(pdf_bytes, cfg),
                    chunker=get_document_chunker(),
                    embedding_service=emb,
                    qdrant_service=qdrant,
                )
                job = await processor.process_document(doc.id, session=session)
                last_job_status = job.status
                c_cnt = int(
                    (
                        await session.execute(
                            select(func.count(DocumentChunk.id)).where(DocumentChunk.document_id == doc.id)
                        )
                    ).scalar_one()
                )
                total_chunks += c_cnt
                doc_ids.append(str(doc.id))
            return {
                "subject_code": subj.code,
                "document_id": doc_ids[0],
                "document_count": len(doc_ids),
                "job_status": last_job_status,
                "chunk_count": total_chunks,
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
        from scripts._target_guard import guard_target

        guard_target(database_url=args.database_url, write=True)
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
