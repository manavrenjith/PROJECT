import asyncio
import logging
import re
from datetime import datetime, timezone
from typing import Optional, Set
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.academic_document import AcademicDocument
from app.db.models.document_chunk import DocumentChunk
from app.db.models.document_processing_job import DocumentProcessingJob, ProcessingStatus
from app.db.session import async_session_factory
from app.services.chunker import DocumentChunker, get_document_chunker
from app.services.embedding import EmbeddingService, get_embedding_service
from app.services.qdrant import QdrantService, get_qdrant_service
from app.services.storage import StorageService, get_storage_service
from app.services.text_extractor import (
    DocumentTextExtractor,
    PDFTextExtractor,
    PPTXTextExtractor,
    get_pdf_extractor,
    get_text_extractor,
)

logger = logging.getLogger("app.processor")

_active_document_locks: Set[UUID] = set()
_lock_mutex = asyncio.Lock()


async def acquire_document_lock(document_id: UUID) -> bool:
    """Attempt to acquire processing lock for document_id. Returns True if acquired, False if already locked."""
    async with _lock_mutex:
        if document_id in _active_document_locks:
            return False
        _active_document_locks.add(document_id)
        return True


async def release_document_lock(document_id: UUID) -> None:
    """Release processing lock for document_id."""
    async with _lock_mutex:
        _active_document_locks.discard(document_id)


def extract_module_number(title: str, file_name: Optional[str] = None) -> Optional[int]:
    """Helper to detect syllabus/notes module number from title or filename (e.g. 'Module 3 Notes')."""
    target = f"{title} {file_name or ''}"
    match = re.search(r"(?:module|mod|unit|chapter|chap|part)[\s_.:-]*([1-6])\b", target, re.IGNORECASE)
    if match:
        try:
            return int(match.group(1))
        except ValueError:
            pass
    return None


class DocumentProcessor:
    """Service orchestrating PDF and PPTX download, text extraction, semantic chunking,

    dense embedding generation, Qdrant vector storage, and database persistence.
    """

    def __init__(
        self,
        storage_service: Optional[StorageService] = None,
        extractor: Optional[DocumentTextExtractor] = None,
        chunker: Optional[DocumentChunker] = None,
        embedding_service: Optional[EmbeddingService] = None,
        qdrant_service: Optional[QdrantService] = None,
    ):
        self.storage = storage_service or get_storage_service()
        self.extractor = extractor
        self.chunker = chunker or get_document_chunker()
        self.embedding = embedding_service or get_embedding_service()
        self.qdrant = qdrant_service or get_qdrant_service()

    async def process_document(
        self,
        document_id: UUID,
        job_id: Optional[UUID] = None,
        session: Optional[AsyncSession] = None,
        module_override: Optional[int] = None,
    ) -> DocumentProcessingJob:
        """Run the end-to-end document processing pipeline.

        Args:
            document_id: Academic document UUID to process.
            job_id: Optional existing DocumentProcessingJob UUID.
            session: Optional open AsyncSession; creates one if None.

        Returns:
            DocumentProcessingJob: Updated processing job record.
        """
        if module_override is not None:
            if isinstance(module_override, bool) or not isinstance(module_override, int) or not (1 <= module_override <= 6):
                raise ValueError("module_override must be an integer between 1 and 6.")

        if not await acquire_document_lock(document_id):
            logger.warning(
                f"[Pipeline] Document {document_id} is already actively being processed. Rejecting concurrent run."
            )
            raise RuntimeError(f"Document {document_id} is currently being processed by another task.")

        try:
            if session is not None:
                return await self._execute_pipeline(document_id, job_id, session, module_override=module_override)

            async with async_session_factory() as db_session:
                return await self._execute_pipeline(document_id, job_id, db_session, module_override=module_override)
        finally:
            await release_document_lock(document_id)

    async def _execute_pipeline(
        self,
        document_id: UUID,
        job_id: Optional[UUID],
        session: AsyncSession,
        module_override: Optional[int] = None,
    ) -> DocumentProcessingJob:
        # 1. Retrieve or create processing job
        job: Optional[DocumentProcessingJob] = None
        if job_id:
            job_res = await session.execute(
                select(DocumentProcessingJob).where(DocumentProcessingJob.id == job_id)
            )
            job = job_res.scalar_one_or_none()

        if not job:
            job = DocumentProcessingJob(
                document_id=document_id,
                status=ProcessingStatus.PROCESSING.value,
                processing_started_at=datetime.now(timezone.utc),
            )
            session.add(job)
        else:
            job.status = ProcessingStatus.PROCESSING.value
            job.processing_started_at = datetime.now(timezone.utc)
            job.processing_completed_at = None
            job.error_message = None

        await session.commit()
        await session.refresh(job)
        current_job_id = job.id

        try:
            # 2. Fetch AcademicDocument with Subject relationship
            doc_query = (
                select(AcademicDocument)
                .where(AcademicDocument.id == document_id)
                .options(selectinload(AcademicDocument.subject))
            )
            doc_res = await session.execute(doc_query)
            document = doc_res.scalar_one_or_none()

            if not document:
                raise ValueError(f"AcademicDocument with ID {document_id} does not exist.")

            logger.info(
                f"[Pipeline] Processing doc '{document.title}' ({document.id}) from storage: {document.storage_path}"
            )

            file_name = document.file_name or ""
            is_pptx = file_name.lower().endswith(".pptx")
            source_type = "pptx" if is_pptx else "pdf"

            # 3. Determine text extractor
            if self.extractor is not None:
                if is_pptx and isinstance(self.extractor, PDFTextExtractor):
                    active_extractor = get_text_extractor(file_name)
                else:
                    active_extractor = self.extractor
            else:
                active_extractor = get_text_extractor(file_name)

            # 4. Download file bytes from Storage (Supabase / S3)
            doc_bytes = await self.storage.download_file(document.storage_path)
            if not doc_bytes:
                format_label = "PPTX" if is_pptx else "PDF"
                raise ValueError(f"Downloaded {format_label} content is empty for path: {document.storage_path}")

            # 5. Extract and clean text from document
            extraction = active_extractor.extract_from_bytes(doc_bytes)
            if extraction.is_empty or not extraction.full_text.strip():
                if is_pptx:
                    raise ValueError(
                        f"PPTX presentation '{document.file_name}' contains no readable text."
                    )
                else:
                    raise ValueError(
                        f"PDF document '{document.file_name}' contains no readable text."
                    )

            logger.info(
                f"[Pipeline] Extraction completed for '{document.title}' ({document.id}): "
                f"source_type={extraction.source_type}, pages={extraction.total_pages}, chars={len(extraction.full_text)}"
            )

            # 6. Metadata extraction
            subject_name = document.subject.name if document.subject else "General"
            subject_code = document.subject.code if document.subject else ""
            subject_full = f"{subject_code} - {subject_name}".strip(" -")
            branch = document.subject.branch if document.subject else "KTU"
            semester = document.subject.semester if document.subject else "S7"
            module_num = (
                module_override
                if module_override is not None
                else extract_module_number(document.title, document.file_name)
            )

            # 7. Chunking with STAIR metadata
            resolved_source_type = extraction.source_type or source_type
            extra_meta = {
                "title": document.title,
                "file_name": document.file_name,
                "source_type": resolved_source_type,
            }

            if is_pptx:
                extra_meta["total_slides"] = extraction.total_pages
            else:
                extra_meta["total_pages"] = extraction.total_pages

            chunks = self.chunker.chunk_document(
                full_text=extraction.full_text,
                document_id=str(document.id),
                subject=subject_full,
                branch=branch,
                semester=semester,
                document_type=document.document_type,
                module=module_num,
                subject_code=subject_code,
                subject_name=subject_name,
                extra_metadata=extra_meta,
                pages=extraction.pages,
                source_type=resolved_source_type,
                force_module=(module_override is not None),
            )

            if not chunks:
                raise ValueError("Chunking resulted in 0 text chunks.")

            # 7. Generate embeddings
            texts_to_embed = [c.content for c in chunks]
            embeddings = self.embedding.generate_embeddings(texts_to_embed)

            # 8. Qdrant vector database upsert
            self.qdrant.ensure_collection(vector_size=self.embedding.dimension)
            # Remove previous vectors if any to prevent stale points
            self.qdrant.delete_document_vectors(document.id)
            self.qdrant.upsert_chunks(chunks, embeddings)

            # 9. PostgreSQL chunks persistence (Replace existing chunks)
            await session.execute(
                delete(DocumentChunk).where(DocumentChunk.document_id == document.id)
            )

            for chunk_data in chunks:
                db_chunk = DocumentChunk(
                    document_id=document.id,
                    chunk_index=chunk_data.chunk_index,
                    content=chunk_data.content,
                    metadata_json=chunk_data.metadata,
                )
                session.add(db_chunk)

            # 10. BM25 keyword index update
            from app.services.bm25 import get_bm25_service

            bm25 = get_bm25_service()
            bm25.remove_document(str(document.id))
            bm25.add_chunks(chunks)

            # 11. Update job status to COMPLETED
            job.status = ProcessingStatus.COMPLETED.value
            job.processing_completed_at = datetime.now(timezone.utc)
            job.error_message = None


            await session.commit()
            await session.refresh(job)
            logger.info(
                f"[Pipeline] Successfully processed document {document.id} ({len(chunks)} chunks embedded & indexed)"
            )
            return job

        except Exception as exc:
            logger.exception(f"[Pipeline] Failed to process document {document_id}: {exc}")
            await session.rollback()

            # Record failure status in job
            job_fail_query = select(DocumentProcessingJob).where(
                DocumentProcessingJob.id == current_job_id
            )
            fail_res = await session.execute(job_fail_query)
            fail_job = fail_res.scalar_one_or_none()
            if fail_job:
                fail_job.status = ProcessingStatus.FAILED.value
                fail_job.processing_completed_at = datetime.now(timezone.utc)
                fail_job.error_message = str(exc)
                await session.commit()
                await session.refresh(fail_job)
                return fail_job

            return job


_document_processor: Optional[DocumentProcessor] = None


def get_document_processor() -> DocumentProcessor:
    """Singleton getter for DocumentProcessor."""
    global _document_processor
    if _document_processor is None:
        _document_processor = DocumentProcessor()
    return _document_processor


async def run_document_processing_task(document_id: UUID, job_id: UUID) -> None:
    """Async background task entrypoint."""
    processor = get_document_processor()
    await processor.process_document(document_id=document_id, job_id=job_id)
