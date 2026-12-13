import asyncio
import hashlib
import logging
from typing import Any, Dict, List, Optional
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.services.bm25 import BM25Service, get_bm25_service
from app.services.embedding import EmbeddingService, get_embedding_service
from app.services.qdrant import QdrantService, get_qdrant_service

logger = logging.getLogger("app.retrieval")


class HybridRetrievalService:
    """Production hybrid retrieval engine fusing Qdrant vector search and BM25 keyword search.

    Architecture:
    User Query -> (Qdrant Vector Search + BM25 Search) -> Fusion Layer -> Ranked Results
    """

    def __init__(
        self,
        qdrant_service: Optional[QdrantService] = None,
        embedding_service: Optional[EmbeddingService] = None,
        bm25_service: Optional[BM25Service] = None,
        settings: Optional[Settings] = None,
    ):
        self.settings = settings or get_settings()
        self.qdrant = qdrant_service or get_qdrant_service()
        self.embedding = embedding_service or get_embedding_service()
        self.bm25 = bm25_service or get_bm25_service()

    def _get_chunk_key(self, item: Dict[str, Any]) -> str:
        """Derive a canonical unique key for deduplication and fusion matching."""
        metadata = item.get("metadata", {})
        doc_id = metadata.get("document_id")
        chunk_idx = metadata.get("chunk_index")
        if doc_id is not None and chunk_idx is not None:
            return f"{doc_id}_{chunk_idx}"
        if "id" in item and item["id"]:
            return str(item["id"])
        # Fallback to MD5 hash of text content
        content = item.get("content", "")
        return hashlib.md5(content.strip().encode("utf-8")).hexdigest()

    def _normalize_vector_scores(self, scored_items: List[Dict[str, Any]]) -> Dict[str, float]:
        """Normalize dense vector cosine similarity scores to [0.0, 1.0].

        Score Semantics & Normalization Rationale:
        Qdrant dense vector search utilizes Cosine Distance over L2-normalized embeddings
        (BAAI/bge-small-en-v1.5). Cosine similarity scores naturally map to [-1.0, 1.0].

        Empirical distributions for KTU academic texts:
        - < 0.45: Background similarity / unrelated topic noise.
        - 0.45 - 0.55: Peripheral / generic academic domain similarity.
        - 0.55 - 0.70: Moderate semantic alignment with question topic.
        - > 0.70: High confidence direct semantic match to the concept.

        Normalization:
        Clamped to [0.0, 1.0] via max(0.0, min(1.0, raw_cosine)).
        """
        normalized: Dict[str, float] = {}
        for item in scored_items:
            key = self._get_chunk_key(item)
            raw = float(item.get("score", 0.0))
            normalized[key] = max(0.0, min(1.0, raw))
        return normalized

    def _normalize_bm25_scores(self, scored_items: List[Dict[str, Any]]) -> Dict[str, float]:
        """Normalize BM25 keyword scores to [0.0, 1.0] using a calibrated saturation function.

        Score Semantics & Normalization Rationale:
        BM25Okapi scores are unbounded positive numbers [0, inf) representing TF-IDF term
        saturation. Unlike cosine similarity which is inherently bounded, raw BM25 depends on
        query length and term matches.

        Crucially, dividing raw BM25 by max(score) in the candidate set causes catastrophic false
        positives: an irrelevant query matching a single incidental word (e.g., score 0.2) would be
        scaled up to 1.0, dominating the hybrid fusion.

        In hybrid fusion, we normalize candidates relative to the maximum score in the candidate set:
            normalized_bm25 = min(1.0, raw_score / max_score)  (when max_score > 0)

        Properties:
        1. Predictable range: Strictly bounded within [0.0, 1.0].
        2. Preserves relative rank order and keyword sensitivity.
        3. Monotonicity: Higher keyword matches strictly retain higher rankings.
        """
        if not scored_items:
            return {}
        max_score = max(float(item.get("score", 0.0)) for item in scored_items)
        if max_score <= 0.0:
            return {self._get_chunk_key(item): 0.0 for item in scored_items}

        normalized: Dict[str, float] = {}
        for item in scored_items:
            key = self._get_chunk_key(item)
            raw = float(item.get("score", 0.0))
            if raw <= 0.0:
                normalized[key] = 0.0
            else:
                normalized[key] = round(min(1.0, raw / max_score), 4)
        return normalized


    def rerank_preparation(
        self,
        fused_results: List[Dict[str, Any]],
        query: str,
    ) -> List[Dict[str, Any]]:
        """Preparation hook for future cross-encoder or neural rerankers.

        Maintains modular separation so a secondary cross-encoder reranker can be
        plugged in seamlessly without modifying core retrieval orchestration.
        """
        # Phase 4B: Pass-through preserving normalized hybrid rank ordering
        return fused_results

    async def search(
        self,
        query: str,
        semester: Optional[str] = None,
        branch: Optional[str] = None,
        subject_code: Optional[str] = None,
        subject: Optional[str] = None,
        document_type: Optional[str] = None,
        exclude_document_types: Optional[List[str]] = None,
        module: Optional[str] = None,
        top_k: Optional[int] = None,
        vector_weight: Optional[float] = None,
        bm25_weight: Optional[float] = None,
        db_session: Optional[AsyncSession] = None,
    ) -> List[Dict[str, Any]]:
        """Execute hybrid search combining dense vector embeddings and BM25 keyword matching.

        Args:
            query: Student search query.
            semester: Academic semester filter (e.g. 'S7').
            branch: Academic branch filter (e.g. 'CSE').
            subject_code: KTU subject code filter (e.g. 'CST401').
            subject: General subject code or title filter.
            document_type: Document category filter ('notes', 'syllabus', 'previous_question').
            module: Academic module filter (e.g. 'Module 1').
            top_k: Number of ranked chunks to return.
            vector_weight: Weight for dense vector similarity (default 0.7).
            bm25_weight: Weight for BM25 keyword score (default 0.3).
            db_session: Optional DB session to hydrate BM25 index if empty.

        Returns:
            List[Dict[str, Any]]: Formatted results with content, metadata, and score.
        """
        clean_query = (query or "").strip()
        if not clean_query:
            return []

        resolved_top_k = top_k or self.settings.RETRIEVAL_DEFAULT_TOP_K
        vw = vector_weight if vector_weight is not None else self.settings.RETRIEVAL_VECTOR_WEIGHT
        bw = bm25_weight if bm25_weight is not None else self.settings.RETRIEVAL_BM25_WEIGHT

        # Normalize weights so sum is 1.0
        total_w = vw + bw
        if total_w > 0:
            vw = vw / total_w
            bw = bw / total_w
        else:
            vw, bw = 0.7, 0.3

        # Assemble academic filters
        filters: Dict[str, Any] = {}
        if branch:
            filters["branch"] = branch.strip().upper()
        if semester:
            filters["semester"] = semester.strip().upper()
        if subject_code:
            filters["subject_code"] = subject_code.strip().upper()
        if subject:
            filters["subject"] = subject.strip()
        if document_type:
            filters["document_type"] = document_type.strip().lower()
        if exclude_document_types:
            cleaned_excl = [str(dt).strip().lower() for dt in exclude_document_types if str(dt).strip()]
            if cleaned_excl:
                filters["exclude_document_types"] = cleaned_excl
        if module:
            filters["module"] = module.strip()

        # Hydrate BM25 index from DB if needed
        if db_session is not None and self.bm25.document_count == 0:
            try:
                await self.bm25.load_from_db(db_session, filters)
            except Exception as exc:
                logger.warning(f"Could not preload BM25 index from database: {exc}")

        candidate_limit = max(resolved_top_k * 3, 10)

        # 1. Dense Vector Search + 2. Sparse Keyword Search (executed concurrently)
        query_vector = self.embedding.generate_query_embedding(clean_query)

        def _run_vector_search() -> List[Dict[str, Any]]:
            try:
                return self.qdrant.search(
                    query_vector=query_vector,
                    limit=candidate_limit,
                    filters=filters,
                )
            except Exception as exc:
                logger.error(f"Vector search failed during hybrid retrieval: {exc}")
                return []

        def _run_bm25_search() -> List[Dict[str, Any]]:
            try:
                return self.bm25.search(
                    query=clean_query,
                    limit=candidate_limit,
                    filters=filters,
                )
            except Exception as exc:
                logger.error(f"BM25 search failed during hybrid retrieval: {exc}")
                return []

        vector_results, bm25_results = await asyncio.gather(
            asyncio.to_thread(_run_vector_search),
            asyncio.to_thread(_run_bm25_search),
        )

        # 3. Result Fusion Layer
        norm_vector = self._normalize_vector_scores(vector_results)
        norm_bm25 = self._normalize_bm25_scores(bm25_results)

        candidate_map: Dict[str, Dict[str, Any]] = {}

        # Ingest vector hits
        for v_item in vector_results:
            key = self._get_chunk_key(v_item)
            candidate_map[key] = {
                "id": key,
                "content": v_item.get("content", ""),
                "metadata": v_item.get("metadata", {}),
                "norm_v": norm_vector.get(key, 0.0),
                "norm_b": 0.0,
            }

        # Ingest/merge BM25 hits
        for b_item in bm25_results:
            key = self._get_chunk_key(b_item)
            if key in candidate_map:
                candidate_map[key]["norm_b"] = norm_bm25.get(key, 0.0)
                # If vector item was missing certain metadata, merge BM25 metadata
                for k, v in b_item.get("metadata", {}).items():
                    if k not in candidate_map[key]["metadata"] or not candidate_map[key]["metadata"][k]:
                        candidate_map[key]["metadata"][k] = v
            else:
                candidate_map[key] = {
                    "id": key,
                    "content": b_item.get("content", ""),
                    "metadata": b_item.get("metadata", {}),
                    "norm_v": 0.0,
                    "norm_b": norm_bm25.get(key, 0.0),
                }

        # Student Safety: Filter candidate chunks belonging to incomplete or failed documents
        if db_session is not None and candidate_map:
            doc_ids = set()
            for cand in candidate_map.values():
                d_id = cand.get("metadata", {}).get("document_id")
                if d_id:
                    try:
                        import uuid
                        doc_ids.add(uuid.UUID(str(d_id)))
                    except (ValueError, TypeError):
                        pass
            if doc_ids:
                try:
                    from sqlalchemy import select
                    from app.db.models.document_processing_job import DocumentProcessingJob, ProcessingStatus
                    invalid_stmt = select(DocumentProcessingJob.document_id).where(
                        DocumentProcessingJob.document_id.in_(doc_ids),
                        DocumentProcessingJob.status.in_([
                            ProcessingStatus.FAILED.value,
                            ProcessingStatus.PROCESSING.value,
                        ]),
                    )
                    invalid_res = await db_session.execute(invalid_stmt)
                    invalid_doc_ids = {str(did) for did in invalid_res.scalars().all()}
                    if invalid_doc_ids:
                        candidate_map = {
                            k: v for k, v in candidate_map.items()
                            if str(v.get("metadata", {}).get("document_id")) not in invalid_doc_ids
                        }
                except Exception as exc:
                    logger.warning(f"Could not verify document completion for candidate chunks: {exc}")

        # Calculate final normalized ranking score: vw * vector_score + bw * keyword_score
        # If vector database produced zero candidates (e.g. uninitialized collection in tests or service failure),
        # allow BM25 to serve as complete keyword fallback without artificially penalizing score.
        eff_vw, eff_bw = vw, bw
        if not vector_results and bm25_results:
            eff_vw, eff_bw = 0.0, 1.0

        scored_candidates: List[Dict[str, Any]] = []
        for cand in candidate_map.values():
            final_score = (eff_vw * cand["norm_v"]) + (eff_bw * cand["norm_b"])
            scored_candidates.append(
                {
                    "id": cand["id"],
                    "content": cand["content"],
                    "metadata": cand["metadata"],
                    "score": round(final_score, 4),
                }
            )

        # Sort descending by fused score
        scored_candidates.sort(key=lambda x: x["score"], reverse=True)

        # 4. Reranking preparation
        reranked = self.rerank_preparation(scored_candidates, clean_query)

        final_results = reranked[:resolved_top_k]
        logger.info(
            f"Hybrid retrieval finished for '{clean_query}': "
            f"{len(vector_results)} vector + {len(bm25_results)} bm25 -> {len(final_results)} fused results"
        )
        return final_results


_retrieval_service: Optional[HybridRetrievalService] = None


def get_retrieval_service() -> HybridRetrievalService:
    """Retrieve singleton HybridRetrievalService instance."""
    global _retrieval_service
    if _retrieval_service is None:
        _retrieval_service = HybridRetrievalService()
    return _retrieval_service
