import logging
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
from rank_bm25 import BM25Okapi
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.document_chunk import DocumentChunk

logger = logging.getLogger("app.bm25")


def academic_tokenize(text: str) -> List[str]:
    """Domain-aware tokenizer for KTU academic terminology.

    Handles exact terms, algorithms (A*, BFS, DFS), technical terms (1NF, 2NF, BCNF, TCP/IP),
    and KTU subject codes (CST401, CS401).
    """
    if not text:
        return []
    clean_text = text.lower()
    # Normalize algorithms: 'A*' or 'A-star' -> 'a_star a star'
    clean_text = re.sub(r"\ba\s*\*|\ba-star\b", " a_star a star ", clean_text)
    # Compound protocols e.g. TCP/IP -> tcp_ip tcp ip
    clean_text = re.sub(r"\b([a-z0-9]+)/([a-z0-9]+)\b", r" \1_\2 \1 \2 ", clean_text)
    # Alphanumeric tokens with hyphens/underscores
    tokens = re.findall(r"[a-z0-9]+(?:[-_][a-z0-9]+)*", clean_text)
    return [t for t in tokens if t]


class RobustBM25Okapi(BM25Okapi):
    """BM25Okapi with positive IDF floor to prevent zero/negative scores on small corpora."""

    def _calc_idf(self, nd):
        super()._calc_idf(nd)
        # Ensure words in small collections or matching >= 50% docs don't get zero or negative scores
        for word, val in self.idf.items():
            if val <= 0:
                self.idf[word] = 0.25


@dataclass
class BM25Entry:
    """Represents an indexed chunk in the BM25 keyword store."""
    id: str
    content: str
    tokens: List[str]
    metadata: Dict[str, Any]


class BM25Service:
    """In-memory academic keyword search engine using BM25 with STAIR filtering."""

    def __init__(self):
        self._entries: Dict[str, BM25Entry] = {}
        self._index: Optional[RobustBM25Okapi] = None
        self._indexed_ids: List[str] = []

    def clear(self) -> None:
        """Clear the in-memory BM25 index and document registry."""
        self._entries.clear()
        self._index = None
        self._indexed_ids.clear()
        logger.debug("BM25 index cleared.")

    @property
    def document_count(self) -> int:
        return len(self._entries)

    def add_chunks(self, chunks: List[Any]) -> int:
        """Add or update chunks in the BM25 index.

        Accepts either DocumentChunkData, DocumentChunk OR dicts with id, content, metadata.
        """
        added = 0
        for chunk in chunks:
            if hasattr(chunk, "content"):
                content = chunk.content
            elif isinstance(chunk, dict):
                content = chunk.get("content", "")
            else:
                continue

            metadata: Dict[str, Any] = {}
            if hasattr(chunk, "metadata_json") and isinstance(chunk.metadata_json, dict):
                metadata = dict(chunk.metadata_json)
            elif hasattr(chunk, "metadata") and isinstance(chunk.metadata, dict):
                metadata = dict(chunk.metadata)
            elif isinstance(chunk, dict):
                metadata = dict(chunk.get("metadata", {}))

            chunk_id = ""
            if hasattr(chunk, "id") and chunk.id:
                chunk_id = str(chunk.id)
            elif "document_id" in metadata and "chunk_index" in metadata:
                chunk_id = f"{metadata['document_id']}_{metadata['chunk_index']}"
            elif isinstance(chunk, dict) and "id" in chunk:
                chunk_id = str(chunk["id"])
            else:
                chunk_id = f"chunk_{len(self._entries) + added}"

            # Include STAIR metadata prefix so subject_code, module, topic are searchable
            meta_prefix = " ".join(
                str(metadata[k])
                for k in ("subject_code", "subject_name", "module", "topic")
                if metadata.get(k)
            )
            indexed_text = f"{meta_prefix} {content}".strip()
            tokens = academic_tokenize(indexed_text)
            self._entries[chunk_id] = BM25Entry(
                id=chunk_id,
                content=content,
                tokens=tokens,
                metadata=metadata,
            )
            added += 1


        self._rebuild_index()
        logger.info(f"Indexed {added} chunks into BM25 engine (total: {len(self._entries)})")
        return added

    def remove_document(self, document_id: str) -> int:
        """Remove all chunks associated with a parent document_id."""
        doc_id_str = str(document_id)
        keys_to_remove = [
            k for k, entry in self._entries.items()
            if str(entry.metadata.get("document_id")) == doc_id_str
        ]
        for k in keys_to_remove:
            del self._entries[k]

        if keys_to_remove:
            self._rebuild_index()
            logger.info(f"Removed {len(keys_to_remove)} BM25 entries for document {doc_id_str}")
        return len(keys_to_remove)

    def _rebuild_index(self) -> None:
        """Reconstruct RobustBM25Okapi inverted index from registered entries."""
        if not self._entries:
            self._index = None
            self._indexed_ids = []
            return

        self._indexed_ids = list(self._entries.keys())
        tokenized_corpus = [self._entries[doc_id].tokens for doc_id in self._indexed_ids]
        self._index = RobustBM25Okapi(tokenized_corpus)

    async def load_from_db(
        self,
        session: AsyncSession,
        filters: Optional[Dict[str, Any]] = None,
    ) -> int:
        """Load chunks from the database into the BM25 index, excluding incomplete/failed documents."""
        from app.db.models.document_processing_job import DocumentProcessingJob, ProcessingStatus

        invalid_job_subquery = (
            select(DocumentProcessingJob.document_id)
            .where(DocumentProcessingJob.status.in_([
                ProcessingStatus.FAILED.value,
                ProcessingStatus.PROCESSING.value,
            ]))
        )
        query = select(DocumentChunk).where(DocumentChunk.document_id.not_in(invalid_job_subquery))
        result = await session.execute(query)
        db_chunks = result.scalars().all()

        added = self.add_chunks(db_chunks)
        logger.info(f"Loaded {added} chunks from database into BM25 index.")
        return added

    def _matches_filters(self, metadata: Dict[str, Any], filters: Dict[str, Any]) -> bool:
        """Check if an entry's STAIR metadata satisfies the given query filters."""
        for key, val in filters.items():
            if val is None or val == "":
                continue
            if key == "exclude_document_types":
                excluded = {str(x).strip().lower() for x in val if str(x).strip()}
                doc_type = str(metadata.get("document_type", "")).strip().lower()
                if doc_type and doc_type in excluded:
                    return False
                continue
            meta_val = metadata.get(key)
            if meta_val is None:
                if key == "subject":
                    subject_code = str(metadata.get("subject_code", "")).upper()
                    subject_name = str(metadata.get("subject_name", "")).upper()
                    target = str(val).upper()
                    if target != subject_code and target not in subject_name:
                        return False
                    continue
                return False

            if key in ("branch", "semester", "subject_code"):
                if str(meta_val).strip().upper() != str(val).strip().upper():
                    return False
            elif key == "document_type":
                if str(meta_val).strip().lower() != str(val).strip().lower():
                    return False
            elif key == "module":
                from app.services.structure_detector import get_structure_detector

                det = get_structure_detector()
                meta_mod = str(det.normalize_module_str(meta_val)).strip().lower()
                target_mod = str(det.normalize_module_str(val)).strip().lower()
                if meta_mod != target_mod and target_mod not in meta_mod:
                    return False
            elif key == "document_id":
                if str(meta_val).strip() != str(val).strip():
                    return False
            else:
                if str(meta_val).strip() != str(val).strip():
                    return False

        return True

    def search(
        self,
        query: str,
        limit: int = 5,
        filters: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Perform keyword search using BM25 with STAIR metadata filtering.

        Args:
            query: User search query string.
            limit: Maximum number of results to return.
            filters: Academic metadata filters (branch, semester, subject_code, document_type, module).

        Returns:
            List of result dicts: [{"id": str, "score": float, "content": str, "metadata": dict}]
        """
        if not query or not query.strip() or not self._entries:
            return []

        clean_filters = {k: v for k, v in (filters or {}).items() if v is not None and v != ""}

        candidate_entries: List[BM25Entry] = []
        if clean_filters:
            for entry in self._entries.values():
                if self._matches_filters(entry.metadata, clean_filters):
                    candidate_entries.append(entry)
        else:
            candidate_entries = list(self._entries.values())

        if not candidate_entries:
            return []

        query_tokens = academic_tokenize(query)
        if not query_tokens:
            return []

        candidate_corpus = [entry.tokens for entry in candidate_entries]
        bm25_model = RobustBM25Okapi(candidate_corpus)
        scores = bm25_model.get_scores(query_tokens)

        scored_results: List[Tuple[float, BM25Entry]] = []
        for score, entry in zip(scores, candidate_entries):
            if score > 0.0:
                scored_results.append((float(score), entry))

        scored_results.sort(key=lambda x: x[0], reverse=True)

        results: List[Dict[str, Any]] = []
        for score, entry in scored_results[:limit]:
            results.append(
                {
                    "id": entry.id,
                    "score": round(score, 4),
                    "content": entry.content,
                    "metadata": entry.metadata,
                }
            )

        logger.info(
            f"BM25 retrieved {len(results)} keyword matches for query '{query}' (filters={filters})"
        )
        return results


_bm25_service: Optional[BM25Service] = None


def get_bm25_service() -> BM25Service:
    """Retrieve singleton BM25Service instance."""
    global _bm25_service
    if _bm25_service is None:
        _bm25_service = BM25Service()
    return _bm25_service
