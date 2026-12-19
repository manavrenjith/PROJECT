import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from uuid import UUID

from app.core.config import Settings, get_settings
from app.services.structure_detector import (
    AcademicModule,
    DocumentStructureDetector,
    get_structure_detector,
)

logger = logging.getLogger("app.chunker")


@dataclass
class DocumentChunkData:
    """Represents an extracted text chunk with full academic STAIR context metadata."""
    chunk_index: int
    content: str
    char_count: int
    metadata: Dict[str, Any] = field(default_factory=dict)


class DocumentChunker:
    """Configurable semantic recursive chunking service with STAIR metadata and structure detection."""

    def __init__(
        self,
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
        settings: Optional[Settings] = None,
        structure_detector: Optional[DocumentStructureDetector] = None,
    ):
        self.settings = settings or get_settings()
        self.chunk_size = chunk_size or self.settings.CHUNK_SIZE
        self.chunk_overlap = chunk_overlap or self.settings.CHUNK_OVERLAP
        self.structure_detector = structure_detector or get_structure_detector()

        if self.chunk_overlap >= self.chunk_size:
            raise ValueError(
                f"chunk_overlap ({self.chunk_overlap}) must be strictly smaller than chunk_size ({self.chunk_size})"
            )

    def _split_text(self, text: str, separators: List[str]) -> List[str]:
        """Recursively split text using hierarchy of separators."""
        final_chunks: List[str] = []
        separator = separators[-1]
        new_separators: List[str] = []

        for i, s in enumerate(separators):
            if s == "":
                separator = s
                break
            if s in text:
                separator = s
                new_separators = separators[i + 1:]
                break

        splits = text.split(separator) if separator else list(text)

        good_splits: List[str] = []
        for s in splits:
            if not s:
                continue
            if len(s) < self.chunk_size:
                good_splits.append(s)
            else:
                if new_separators:
                    sub_splits = self._split_text(s, new_separators)
                    good_splits.extend(sub_splits)
                else:
                    # Hard character slicing fallback if no further separators exist
                    start = 0
                    while start < len(s):
                        good_splits.append(s[start:start + self.chunk_size])
                        start += self.chunk_size - self.chunk_overlap

        # Merge small splits up to chunk_size with chunk_overlap
        current_chunk: List[str] = []
        current_len = 0

        for piece in good_splits:
            piece_len = len(piece)
            sep_len = len(separator) if current_chunk else 0

            if current_len + piece_len + sep_len <= self.chunk_size:
                current_chunk.append(piece)
                current_len += piece_len + sep_len
            else:
                if current_chunk:
                    merged = separator.join(current_chunk).strip()
                    if merged:
                        final_chunks.append(merged)

                    # Calculate overlap: keep tail pieces whose combined length <= overlap
                    overlap_chunk: List[str] = []
                    overlap_len = 0
                    for rev_piece in reversed(current_chunk):
                        if overlap_len + len(rev_piece) + len(separator) <= self.chunk_overlap:
                            overlap_chunk.insert(0, rev_piece)
                            overlap_len += len(rev_piece) + len(separator)
                        else:
                            break
                    current_chunk = overlap_chunk
                    current_len = sum(len(p) for p in current_chunk) + (
                        len(separator) * max(0, len(current_chunk) - 1)
                    )

                current_chunk.append(piece)
                current_len += len(piece) + (len(separator) if len(current_chunk) > 1 else 0)

        if current_chunk:
            merged = separator.join(current_chunk).strip()
            if merged:
                final_chunks.append(merged)

        return final_chunks

    def _chunk_slides(
        self,
        slides: List[Any],
        document_id: str,
        subject: str,
        branch: str,
        semester: str,
        document_type: str,
        base_module: Optional[int | str],
        resolved_subject_code: str,
        resolved_subject_name: str,
        base_topic: str,
        extra_metadata: Optional[Dict[str, Any]],
        force_module: bool = False,
    ) -> List[DocumentChunkData]:
        """Chunk PPTX slides preserving slide boundaries, inheriting modules, and avoiding tiny fragments."""
        result: List[DocumentChunkData] = []
        doc_module = self.structure_detector.normalize_module_str(base_module)
        active_module = doc_module
        active_topic = base_topic

        # Accumulator for combining short consecutive slides
        current_slides: List[Any] = []
        current_len = 0
        current_module = active_module
        current_topic = active_topic

        def flush_current_chunk(idx: int) -> None:
            nonlocal current_slides, current_len
            if not current_slides:
                return

            slide_texts = [s.text.strip() for s in current_slides if getattr(s, "text", "").strip()]
            merged_content = "\n\n".join(slide_texts).strip()
            if not merged_content:
                current_slides = []
                current_len = 0
                return

            slide_start = min(getattr(s, "page_number", 1) for s in current_slides)
            slide_end = max(getattr(s, "page_number", 1) for s in current_slides)
            primary_slide = slide_start

            meta: Dict[str, Any] = {
                "branch": branch,
                "semester": semester,
                "subject_code": resolved_subject_code,
                "subject_name": resolved_subject_name,
                "module": current_module,
                "topic": current_topic,
                "document_type": document_type,
                "document_id": document_id,
                "chunk_index": idx,
                "subject": subject,
                "char_count": len(merged_content),
                "source_type": "pptx",
                "slide_number": primary_slide,
                "slide_start": slide_start,
                "slide_end": slide_end,
            }
            if extra_metadata:
                for k, v in extra_metadata.items():
                    if k not in meta or meta[k] == "":
                        meta[k] = v

            result.append(
                DocumentChunkData(
                    chunk_index=idx,
                    content=merged_content,
                    char_count=len(merged_content),
                    metadata=meta,
                )
            )
            current_slides = []
            current_len = 0

        separators = ["\n\n", "\n", ". ", "? ", "! ", "; ", ", ", " ", ""]

        for slide in slides:
            text = (getattr(slide, "text", "") or "").strip()
            if not text:
                continue

            # Detect structure on this slide
            detected = self.structure_detector.detect(
                text,
                fallback_module=active_module,
                fallback_topic=active_topic,
            )
            # If a new module is detected on this slide, flush any pending slides and update active module
            if not force_module and detected.module and str(detected.module) != str(active_module):
                if current_slides:
                    flush_current_chunk(len(result))
                active_module = detected.module
                current_module = active_module
            elif not current_slides:
                current_module = active_module

            if detected.topic:
                active_topic = detected.topic
                if not current_slides or not current_topic:
                    current_topic = active_topic

            slide_num = getattr(slide, "page_number", 1)
            slide_len = len(text)

            # If slide by itself is bigger than chunk_size, flush pending and split slide
            if slide_len > self.chunk_size:
                if current_slides:
                    flush_current_chunk(len(result))

                # Split long slide text
                sub_parts = self._split_text(text, separators)
                for part in sub_parts:
                    p_clean = part.strip()
                    if not p_clean:
                        continue
                    c_idx = len(result)
                    meta = {
                        "branch": branch,
                        "semester": semester,
                        "subject_code": resolved_subject_code,
                        "subject_name": resolved_subject_name,
                        "module": active_module,
                        "topic": active_topic,
                        "document_type": document_type,
                        "document_id": document_id,
                        "chunk_index": c_idx,
                        "subject": subject,
                        "char_count": len(p_clean),
                        "source_type": "pptx",
                        "slide_number": slide_num,
                        "slide_start": slide_num,
                        "slide_end": slide_num,
                    }
                    if extra_metadata:
                        for k, v in extra_metadata.items():
                            if k not in meta or meta[k] == "":
                                meta[k] = v
                    result.append(
                        DocumentChunkData(
                            chunk_index=c_idx,
                            content=p_clean,
                            char_count=len(p_clean),
                            metadata=meta,
                        )
                    )
                continue

            # Check if adding this slide exceeds chunk_size
            sep_len = 2 if current_slides else 0
            if current_len + slide_len + sep_len <= self.chunk_size:
                current_slides.append(slide)
                current_len += slide_len + sep_len
            else:
                flush_current_chunk(len(result))
                current_slides.append(slide)
                current_len = slide_len
                current_module = active_module
                current_topic = active_topic

        # Flush any remaining slides
        if current_slides:
            flush_current_chunk(len(result))

        return result

    def chunk_document(
        self,
        full_text: str,
        document_id: str | UUID,
        subject: str,
        branch: str,
        semester: str,
        document_type: str,
        module: Optional[int | str] = None,
        subject_code: Optional[str] = None,
        subject_name: Optional[str] = None,
        topic: Optional[str] = None,
        extra_metadata: Optional[Dict[str, Any]] = None,
        pages: Optional[List[Any]] = None,
        source_type: Optional[str] = None,
        force_module: bool = False,
    ) -> List[DocumentChunkData]:
        """Split document full text into contextual chunks equipped with STAIR metadata.

        Args:
            full_text: Complete extracted and cleaned text of the document.
            document_id: UUID of the academic document.
            subject: Subject code or title (e.g. 'CS401 Computer Networks').
            branch: Academic branch (e.g. 'CSE').
            semester: Academic semester (e.g. 'S7').
            document_type: Document type ('syllabus', 'notes', 'previous_question').
            module: Optional module number / identifier (1..6 or 'Module 1').
            subject_code: Optional subject code override (e.g. 'CST401').
            subject_name: Optional subject name override (e.g. 'Artificial Intelligence').
            topic: Optional document-level topic override.
            extra_metadata: Additional key-value metadata to attach and preserve.
            pages: Optional list of ExtractedPage/ExtractedSlide objects.
            source_type: Optional document format ('pptx' or 'pdf').

        Returns:
            List[DocumentChunkData] with ordered chunk_index and enriched STAIR metadata.
        """
        if not full_text or not full_text.strip():
            logger.warning(f"Empty text provided for document {document_id}; 0 chunks generated.")
            return []

        # Parse subject_code and subject_name from subject string if omitted
        resolved_subject_code = subject_code or ""
        resolved_subject_name = subject_name or ""
        if (not resolved_subject_code or not resolved_subject_name) and subject:
            match = re.match(r"^([A-Za-z]{2,4}\s*\d{3})\s*[-:]?\s*(.*)$", subject.strip())
            if match:
                if not resolved_subject_code:
                    resolved_subject_code = match.group(1).replace(" ", "").upper()
                if not resolved_subject_name:
                    resolved_subject_name = match.group(2).strip() or subject
            else:
                if not resolved_subject_code:
                    resolved_subject_code = subject
                if not resolved_subject_name:
                    resolved_subject_name = subject

        resolved_source_type = source_type or (
            extra_metadata.get("source_type", "pdf") if extra_metadata else "pdf"
        )
        doc_id_str = str(document_id)

        # 1. Slide-aware chunking for PPTX presentations
        if resolved_source_type == "pptx" and pages:
            chunks = self._chunk_slides(
                slides=pages,
                document_id=doc_id_str,
                subject=subject,
                branch=branch,
                semester=semester,
                document_type=document_type,
                base_module=module,
                resolved_subject_code=resolved_subject_code,
                resolved_subject_name=resolved_subject_name,
                base_topic=topic or (extra_metadata.get("topic", "") if extra_metadata else ""),
                extra_metadata=extra_metadata,
                force_module=force_module,
            )
            if chunks:
                logger.info(
                    f"Slide-chunked PPTX document {doc_id_str} into {len(chunks)} chunks with STAIR metadata "
                    f"(chunk_size={self.chunk_size}, overlap={self.chunk_overlap})"
                )
                return chunks

        # 2. Standard recursive chunking (PDF, syllabus, raw text, OCR)
        doc_module = self.structure_detector.normalize_module_str(module)
        active_module = doc_module
        active_topic = topic or (extra_metadata.get("topic", "") if extra_metadata else "")

        # Precompute page character spans if pages are provided
        page_spans: List[tuple[int, int, int]] = []
        if pages:
            cur_search = 0
            for p in pages:
                p_text = (getattr(p, "text", "") or "").strip()
                p_num = getattr(p, "page_number", 1)
                if not p_text:
                    continue
                s_idx = full_text.find(p_text, cur_search)
                if s_idx != -1:
                    e_idx = s_idx + len(p_text)
                    page_spans.append((p_num, s_idx, e_idx))
                    cur_search = s_idx + 1

        # Standard recursive separators
        separators = ["\n\n", "\n", ". ", "? ", "! ", "; ", ", ", " ", ""]
        raw_chunks = self._split_text(full_text.strip(), separators)

        result: List[DocumentChunkData] = []
        chunk_search_pos = 0

        for idx, chunk_text in enumerate(raw_chunks):
            cleaned_chunk = chunk_text.strip()
            if not cleaned_chunk:
                continue

            # Detect module and topic structure from chunk text
            detected = self.structure_detector.detect(
                cleaned_chunk,
                fallback_module=active_module,
                fallback_topic=active_topic,
            )
            if not force_module and detected.module:
                active_module = detected.module
            if detected.topic:
                active_topic = detected.topic

            chunk_module = (
                doc_module
                if force_module
                else (detected.module if str(detected.module) else active_module)
            )
            chunk_topic = detected.topic or active_topic or ""

            # Check if chunk text contains Slide N: header
            slide_num_match = re.search(r"\bSlide\s+(\d+):", cleaned_chunk, re.IGNORECASE)

            # Determine page number from page spans
            chunk_page_num: Optional[int] = None
            chunk_page_start: Optional[int] = None
            chunk_page_end: Optional[int] = None

            if page_spans:
                c_start = full_text.find(cleaned_chunk, chunk_search_pos)
                if c_start == -1:
                    c_start = full_text.find(cleaned_chunk)
                if c_start != -1:
                    chunk_search_pos = c_start + 1
                    c_end = c_start + len(cleaned_chunk)
                    overlapping_pages = [
                        p_num
                        for p_num, p_start, p_end in page_spans
                        if not (c_end <= p_start or c_start >= p_end)
                    ]
                    if overlapping_pages:
                        chunk_page_num = overlapping_pages[0]
                        chunk_page_start = overlapping_pages[0]
                        chunk_page_end = overlapping_pages[-1]

            # STAIR Metadata Model
            chunk_meta: Dict[str, Any] = {
                "branch": branch,
                "semester": semester,
                "subject_code": resolved_subject_code,
                "subject_name": resolved_subject_name,
                "module": chunk_module,
                "topic": chunk_topic,
                "document_type": document_type,
                "document_id": doc_id_str,
                "chunk_index": idx,
                # Preserved existing metadata
                "subject": subject,
                "char_count": len(cleaned_chunk),
                "source_type": resolved_source_type,
            }

            if chunk_page_num is not None:
                chunk_meta["page_number"] = chunk_page_num
                chunk_meta["page_start"] = chunk_page_start or chunk_page_num
                chunk_meta["page_end"] = chunk_page_end or chunk_page_num

            if slide_num_match:
                s_num = int(slide_num_match.group(1))
                chunk_meta["slide_number"] = s_num
                chunk_meta["slide_start"] = s_num
                chunk_meta["slide_end"] = s_num
                chunk_meta["source_type"] = "pptx"

            if extra_metadata:
                for k, v in extra_metadata.items():
                    if k not in chunk_meta or chunk_meta[k] == "":
                        chunk_meta[k] = v

            result.append(
                DocumentChunkData(
                    chunk_index=idx,
                    content=cleaned_chunk,
                    char_count=len(cleaned_chunk),
                    metadata=chunk_meta,
                )
            )

        logger.info(
            f"Chunked document {doc_id_str} into {len(result)} chunks with STAIR metadata "
            f"(chunk_size={self.chunk_size}, overlap={self.chunk_overlap})"
        )
        return result


_chunker: Optional[DocumentChunker] = None


def get_document_chunker(
    chunk_size: Optional[int] = None, chunk_overlap: Optional[int] = None
) -> DocumentChunker:
    """Retrieve DocumentChunker instance."""
    global _chunker
    if _chunker is None or chunk_size is not None or chunk_overlap is not None:
        _chunker = DocumentChunker(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    return _chunker

