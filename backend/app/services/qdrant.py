import logging
import uuid
from typing import Any, Dict, List, Optional
from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    VectorParams,
    PointStruct,
    Filter,
    FieldCondition,
    MatchValue,
    FilterSelector,
    PayloadSchemaType,
)

from app.core.config import Settings, get_settings
from app.services.chunker import DocumentChunkData

logger = logging.getLogger("app.qdrant")


_shared_test_client: Optional[QdrantClient] = None


class QdrantService:
    """Service abstraction for Qdrant Cloud / Vector Database interactions."""

    def __init__(
        self,
        url: Optional[str] = None,
        api_key: Optional[str] = None,
        collection_name: Optional[str] = None,
        settings: Optional[Settings] = None,
    ):
        self.settings = settings or get_settings()
        self.url = url or self.settings.QDRANT_URL
        self.api_key = api_key or self.settings.QDRANT_API_KEY
        self.collection_name = collection_name or self.settings.QDRANT_COLLECTION_NAME
        self.is_test_env = self.settings.APP_ENV == "test"
        self._client: Optional[QdrantClient] = None

    @property
    def client(self) -> QdrantClient:
        """Lazy loader for Qdrant client connection."""
        if self._client is None:
            if self.is_test_env:
                global _shared_test_client
                if _shared_test_client is None:
                    logger.info("Initializing in-memory QdrantClient for test environment")
                    _shared_test_client = QdrantClient(":memory:")
                self._client = _shared_test_client
            elif self.url:
                logger.info(f"Connecting to Qdrant Cloud cluster at: {self.url}")
                self._client = QdrantClient(
                    url=self.url,
                    api_key=self.api_key,
                    timeout=30.0,
                )
            else:
                logger.warning("No QDRANT_URL configured, defaulting to in-memory Qdrant client")
                self._client = QdrantClient(":memory:")
        return self._client

    def ensure_collection(
        self,
        collection_name: Optional[str] = None,
        vector_size: int = 384,
        distance: Distance = Distance.COSINE,
    ) -> bool:
        """Verify if collection exists; create with correct vector parameters if missing.

        Args:
            collection_name: Target collection name (defaults to self.collection_name).
            vector_size: Embedding dimensionality (default 384 for BAAI/bge-small-en-v1.5).
            distance: Vector metric distance (default Distance.COSINE).

        Returns:
            bool: True if created, False if already existed.
        """
        target_name = collection_name or self.collection_name
        if not target_name:
            raise ValueError("Target Qdrant collection name cannot be empty")

        client = self.client
        try:
            exists = client.collection_exists(target_name)
            created = False
            if not exists:
                logger.info(f"Creating Qdrant collection '{target_name}' (dim={vector_size}, metric={distance})")
                client.create_collection(
                    collection_name=target_name,
                    vectors_config=VectorParams(size=vector_size, distance=distance),
                )
                logger.info(f"Successfully created Qdrant collection '{target_name}'")
                created = True

            # Ensure payload indices exist for filtering
            for field in (
                "document_id",
                "subject",
                "subject_code",
                "subject_name",
                "branch",
                "semester",
                "document_type",
                "module",
            ):
                try:
                    client.create_payload_index(
                        collection_name=target_name,
                        field_name=field,
                        field_schema=PayloadSchemaType.KEYWORD,
                    )
                except Exception:
                    # Index might already exist or not supported in test mock
                    pass

            return created
        except Exception as exc:
            logger.error(f"Error checking/creating Qdrant collection '{target_name}': {exc}")
            raise RuntimeError(f"Qdrant collection management failed: {exc}") from exc

    def upsert_chunks(
        self,
        chunks: List[DocumentChunkData],
        embeddings: List[List[float]],
        collection_name: Optional[str] = None,
    ) -> int:
        """Upsert document chunks and their dense embeddings into Qdrant with STAIR metadata.

        Args:
            chunks: List of DocumentChunkData objects.
            embeddings: List of embedding vectors matching chunks.
            collection_name: Target collection override.

        Returns:
            int: Number of points upserted.
        """
        if not chunks or not embeddings:
            logger.info("No chunks or embeddings provided for upsert; skipping.")
            return 0

        if len(chunks) != len(embeddings):
            raise ValueError(
                f"Mismatch between number of chunks ({len(chunks)}) and embeddings ({len(embeddings)})"
            )

        target_name = collection_name or self.collection_name
        self.ensure_collection(target_name, vector_size=len(embeddings[0]))

        points: List[PointStruct] = []
        for chunk, embedding in zip(chunks, embeddings):
            doc_id = str(chunk.metadata.get("document_id", "doc"))
            chunk_idx = chunk.chunk_index
            # Deterministic UUIDv5 point ID to enable idempotent re-indexing
            point_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{doc_id}_{chunk_idx}"))

            # Full STAIR metadata payload
            from app.services.structure_detector import get_structure_detector

            raw_mod = chunk.metadata.get("module", "")
            norm_mod = str(get_structure_detector().normalize_module_str(raw_mod)) if raw_mod else ""
            payload: Dict[str, Any] = {
                "branch": chunk.metadata.get("branch", ""),
                "semester": chunk.metadata.get("semester", ""),
                "subject_code": chunk.metadata.get("subject_code", ""),
                "subject_name": chunk.metadata.get("subject_name", ""),
                "module": norm_mod,
                "topic": chunk.metadata.get("topic", ""),
                "document_type": chunk.metadata.get("document_type", ""),
                "document_id": doc_id,
                "chunk_index": chunk_idx,
                "content": chunk.content,
                # Preserved existing metadata
                "subject": chunk.metadata.get("subject", ""),
            }

            # Preserve any extra metadata fields
            for k, v in chunk.metadata.items():
                if k not in payload:
                    payload[k] = v

            points.append(
                PointStruct(
                    id=point_id,
                    vector=embedding,
                    payload=payload,
                )
            )

        try:
            # Batch upsert in chunks of 100 points
            batch_size = 100
            for i in range(0, len(points), batch_size):
                batch = points[i : i + batch_size]
                self.client.upsert(collection_name=target_name, points=batch)

            logger.info(f"Successfully upserted {len(points)} vectors into Qdrant collection '{target_name}'")
            return len(points)
        except Exception as exc:
            logger.error(f"Failed to upsert points into Qdrant collection '{target_name}': {exc}")
            raise RuntimeError(f"Qdrant vector upsert failed: {exc}") from exc

    def search(
        self,
        query_vector: List[float],
        limit: int = 5,
        filters: Optional[Dict[str, Any]] = None,
        collection_name: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Perform dense vector similarity search with academic metadata filters.

        Args:
            query_vector: Dense embedding vector for user query.
            limit: Maximum number of points to retrieve.
            filters: Dictionary of academic filters (branch, semester, subject, subject_code, document_type, module).
            collection_name: Target collection override.

        Returns:
            List of result dicts: [{"id": str, "score": float, "content": str, "metadata": dict}]
        """
        target_name = collection_name or self.collection_name
        try:
            if not self.client.collection_exists(target_name):
                logger.warning(f"Qdrant collection '{target_name}' does not exist; returning empty results.")
                return []

            must_conditions: List[FieldCondition] = []
            must_not_conditions: List[FieldCondition] = []
            if filters:
                branch = filters.get("branch")
                if branch:
                    must_conditions.append(
                        FieldCondition(key="branch", match=MatchValue(value=str(branch).strip().upper()))
                    )

                semester = filters.get("semester")
                if semester:
                    must_conditions.append(
                        FieldCondition(key="semester", match=MatchValue(value=str(semester).strip().upper()))
                    )

                subject_code = filters.get("subject_code")
                if subject_code:
                    must_conditions.append(
                        FieldCondition(
                            key="subject_code",
                            match=MatchValue(value=str(subject_code).strip().upper()),
                        )
                    )

                document_type = filters.get("document_type")
                if document_type:
                    must_conditions.append(
                        FieldCondition(
                            key="document_type",
                            match=MatchValue(value=str(document_type).strip().lower()),
                        )
                    )

                module = filters.get("module")
                if module:
                    from app.services.structure_detector import get_structure_detector

                    norm_mod = str(get_structure_detector().normalize_module_str(module)).strip()
                    if norm_mod:
                        must_conditions.append(
                            FieldCondition(key="module", match=MatchValue(value=norm_mod))
                        )

                document_id = filters.get("document_id")
                if document_id:
                    must_conditions.append(
                        FieldCondition(key="document_id", match=MatchValue(value=str(document_id).strip()))
                    )

                subject = filters.get("subject")
                if subject and not subject_code:
                    must_conditions.append(
                        FieldCondition(key="subject", match=MatchValue(value=str(subject).strip()))
                    )

                exclude_doc_types = filters.get("exclude_document_types")
                if exclude_doc_types:
                    for dt in exclude_doc_types:
                        dt_clean = str(dt).strip().lower()
                        if dt_clean:
                            must_not_conditions.append(
                                FieldCondition(key="document_type", match=MatchValue(value=dt_clean))
                            )

            q_filter = (
                Filter(
                    must=must_conditions or None,
                    must_not=must_not_conditions or None,
                )
                if (must_conditions or must_not_conditions)
                else None
            )

            # Support modern query_points API or fallback to search if present
            if hasattr(self.client, "query_points"):
                response = self.client.query_points(
                    collection_name=target_name,
                    query=query_vector,
                    query_filter=q_filter,
                    limit=limit,
                    with_payload=True,
                )
                points = response.points
            else:
                points = getattr(self.client, "search")(
                    collection_name=target_name,
                    query_vector=query_vector,
                    query_filter=q_filter,
                    limit=limit,
                    with_payload=True,
                )

            results: List[Dict[str, Any]] = []
            for point in points:
                payload = point.payload or {}
                content = payload.get("content", "")
                metadata = {k: v for k, v in payload.items() if k != "content"}
                results.append(
                    {
                        "id": str(point.id),
                        "score": float(point.score),
                        "content": content,
                        "metadata": metadata,
                    }
                )

            logger.info(
                f"Retrieved {len(results)} vector candidates from '{target_name}' with filters: {filters}"
            )
            return results

        except Exception as exc:
            logger.error(f"Error executing vector search in Qdrant '{target_name}': {exc}")
            return []

    def delete_document_vectors(
        self,
        document_id: str | uuid.UUID,
        collection_name: Optional[str] = None,
    ) -> bool:
        """Delete all vector points belonging to a specific document_id."""
        target_name = collection_name or self.collection_name
        doc_id_str = str(document_id)

        try:
            if not self.client.collection_exists(target_name):
                return True

            self.client.delete(
                collection_name=target_name,
                points_selector=FilterSelector(
                    filter=Filter(
                        must=[
                            FieldCondition(
                                key="document_id",
                                match=MatchValue(value=doc_id_str),
                            )
                        ]
                    )
                ),
            )
            logger.info(f"Deleted vectors for document '{doc_id_str}' from Qdrant collection '{target_name}'")
            return True
        except Exception as exc:
            logger.warning(f"Error deleting document vectors for '{doc_id_str}': {exc}")
            return False



_qdrant_service: Optional[QdrantService] = None


def get_qdrant_service(
    url: Optional[str] = None,
    api_key: Optional[str] = None,
    collection_name: Optional[str] = None,
) -> QdrantService:
    """Retrieve singleton QdrantService instance."""
    global _qdrant_service
    settings = get_settings()
    target_coll = collection_name or settings.QDRANT_COLLECTION_NAME
    if collection_name and collection_name != settings.QDRANT_COLLECTION_NAME:
        return QdrantService(url=url, api_key=api_key, collection_name=target_coll, settings=settings)

    if _qdrant_service is None or _qdrant_service.collection_name != target_coll:
        _qdrant_service = QdrantService(url=url, api_key=api_key, collection_name=target_coll, settings=settings)
    return _qdrant_service

