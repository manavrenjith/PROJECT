"""Grounding hardening tests (reproduction + verification).

Demonstrates and verifies:
1a. Cross-subject leakage in chat, quiz, and daily-task retrieval.
1b. Syllabus / PYQ leakage into chat, quiz, daily-task, and hint-tutor retrieval.
1c. Silent module fallback in MODULE_PRACTICE when requested module has 0 chunks.
"""

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.security import hash_password
from app.db.models.academic_document import AcademicDocument
from app.db.models.concept import Concept
from app.db.models.document_chunk import DocumentChunk
from app.db.models.document_processing_job import DocumentProcessingJob, ProcessingStatus
from app.db.models.learning_activity import LearningActivity
from app.db.models.quiz import Quiz, QuizQuestion
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.schemas.adaptive import AdaptiveRecommendation, AdaptiveRecommendationsResponse
from app.schemas.chat import ChatRequest
from app.schemas.exam_practice import ExamPracticeGenerateRequest
from app.schemas.tutor import HintRequest
from app.services.bm25 import get_bm25_service
from app.services.chat import ChatService
from app.services.daily_task import DailyTaskService
from app.services.exam_practice import ExamPracticeService
from app.services.hint_tutor import HintTutorService
from app.services.qdrant import get_qdrant_service
from app.services.retrieval import HybridRetrievalService


class _StubLLM:
    """Deterministic stub LLM that captures the academic_context passed to it."""

    def __init__(self, payload_mode: str = "chat"):
        self.payload_mode = payload_mode
        self.calls: List[Dict[str, Any]] = []

    async def generate(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> Tuple[str, str]:
        self.calls.append({"messages": messages, "system_prompt": system_prompt})
        if self.payload_mode == "quiz":
            return (
                json.dumps(
                    {
                        "title": "Knowledge Check: Boolean Algebra",
                        "description": "Quiz on Boolean Algebra.",
                        "questions": [
                            {
                                "question_order": 1,
                                "question_type": "MCQ",
                                "question_text": "Which law states A + A = A in Boolean algebra?",
                                "options": ["Idempotent", "Commutative", "Associative", "Distributive"],
                                "correct_answer": "Idempotent",
                                "explanation": "Idempotent law states A + A = A.",
                            }
                        ],
                    }
                ),
                "stub",
            )
        if self.payload_mode == "daily_task":
            return (
                json.dumps(
                    {
                        "title": "Review Boolean Algebra Laws",
                        "description": "Review idempotent and De Morgan laws in Boolean algebra.",
                        "task_type": "REVIEW",
                        "subject_code": "CST201",
                        "module": "Module 1",
                        "topic": "Boolean Algebra",
                        "estimated_minutes": 15,
                    }
                ),
                "stub",
            )
        if self.payload_mode == "exam_practice":
            return (
                json.dumps(
                    {
                        "title": "Exam Practice: Module 3",
                        "questions": [
                            {
                                "question_order": 1,
                                "question_type": "MCQ",
                                "concept": "Sets and Relations",
                                "source_excerpt_index": 1,
                                "question_text": "What is a reflexive relation on set A?",
                                "options": [
                                    "Every element is related to itself",
                                    "No element is related to itself",
                                    "Symmetric for all pairs",
                                    "Transitive only",
                                ],
                                "correct_answer": "Every element is related to itself",
                                "explanation": "A relation R is reflexive if (a,a) in R for all a in A.",
                                "grounding_evidence": "reflexive relation",
                            }
                        ],
                    }
                ),
                "stub",
            )
        return ("Boolean algebra uses idempotent laws.", "stub")


async def _seed_s3_fixture():
    """Seed CSE S3 student, two subjects (CST201, CST203), and notes/syllabus/pyq docs + chunks."""
    bm25 = get_bm25_service()
    bm25.clear()

    async with async_session_factory() as db:
        user = User(
            username=f"s3_student_{uuid.uuid4().hex[:6]}",
            email=f"s3_{uuid.uuid4().hex[:6]}@ktu.edu",
            password_hash=hash_password("Pass123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        db.add(user)
        await db.flush()

        profile = StudentProfile(user_id=user.id, branch="CSE", active_semester="S3")
        db.add(profile)

        subj_a = Subject(
            branch="CSE",
            semester="S3",
            code="CST201",
            name="Discrete Computational Structures",
        )
        subj_b = Subject(
            branch="CSE",
            semester="S3",
            code="CST203",
            name="Logic System Design",
        )
        db.add_all([subj_a, subj_b])
        await db.flush()

        async def add_doc_with_chunk(
            subject: Subject,
            title: str,
            doc_type: str,
            module: str,
            topic: str,
            content: str,
        ) -> Tuple[AcademicDocument, DocumentChunk]:
            doc = AcademicDocument(
                subject_id=subject.id,
                title=title,
                document_type=doc_type,
                file_name=f"{title.lower().replace(' ', '_')}.pdf",
                storage_path=f"academic/cse/s3/{subject.code.lower()}/{uuid.uuid4().hex}.pdf",
                file_url=f"https://storage.local/{uuid.uuid4().hex}.pdf",
            )
            db.add(doc)
            await db.flush()
            job = DocumentProcessingJob(
                document_id=doc.id,
                status=ProcessingStatus.COMPLETED.value,
            )
            db.add(job)
            meta = {
                "branch": "CSE",
                "semester": "S3",
                "subject_code": subject.code,
                "subject_name": subject.name,
                "subject": f"{subject.code} - {subject.name}",
                "module": module,
                "topic": topic,
                "document_type": doc_type,
                "document_id": str(doc.id),
                "chunk_index": 0,
                "page_number": 1,
                "title": title,
            }
            chunk = DocumentChunk(
                document_id=doc.id,
                chunk_index=0,
                content=content,
                metadata_json=meta,
            )
            db.add(chunk)
            await db.flush()
            bm25.add_chunks([chunk])
            return doc, chunk

        # Subject A (CST201): Module 1 notes, plus syllabus and pyq
        doc_a_notes, _ = await add_doc_with_chunk(
            subj_a,
            "CST201 Module 1 Sets and Relations",
            "notes",
            "Module 1",
            "Sets and Relations",
            "A reflexive relation on set A satisfies (a, a) in R for every element a in A.",
        )
        doc_a_syl, _ = await add_doc_with_chunk(
            subj_a,
            "CST201 Official Syllabus",
            "syllabus",
            "Module 1",
            "Syllabus Overview",
            "CST201 Syllabus: Quantifiers, propositional calculus, and predicate logic.",
        )
        doc_a_pyq, _ = await add_doc_with_chunk(
            subj_a,
            "CST201 PYQ 2023",
            "pyq",
            "Module 2",
            "Graph Theory",
            "Previous year question 2023: Prove Euler handshake lemma for planar graphs.",
        )

        # Subject B (CST203): Module 1 notes on Boolean Algebra (same branch+semester!)
        doc_b_notes, _ = await add_doc_with_chunk(
            subj_b,
            "CST203 Module 1 Boolean Algebra",
            "notes",
            "Module 1",
            "Boolean Algebra",
            "Boolean algebra uses the idempotent law A + A = A and De Morgan theorem for logic gates.",
        )

        await db.commit()
        return {
            "user": user,
            "subj_a": subj_a,
            "subj_b": subj_b,
            "doc_a_notes": doc_a_notes,
            "doc_a_syl": doc_a_syl,
            "doc_a_pyq": doc_a_pyq,
            "doc_b_notes": doc_b_notes,
        }


@pytest.mark.asyncio
async def test_1a_cross_subject_leakage_in_chat_quiz_and_daily_task(monkeypatch):
    """Prove 1a: chat, quiz, and daily_task for CST201 can retrieve CST203 chunks."""
    fx = await _seed_s3_fixture()
    user: User = fx["user"]
    subj_a: Subject = fx["subj_a"]

    async with async_session_factory() as db:
        user = (
            await db.execute(
                select(User).options(selectinload(User.profile)).where(User.id == user.id)
            )
        ).scalar_one()
        # Record a CST201 activity on "Boolean Algebra" (which has no CST201 notes, only CST203 notes)
        act = LearningActivity(
            user_id=user.id,
            activity_type="CHAT",
            subject_id=subj_a.id,
            document_id=fx["doc_a_notes"].id,
            topic="Boolean Algebra",
            module="Module 1",
            source="ASSISTANT",
            query="Boolean Algebra",
            metadata_json={"grounded": True, "retrieval_sufficient": True},
        )
        db.add(act)
        await db.commit()

        # 1. Quiz for CST201 should NOT retrieve CST203 chunks
        from app.services.quiz import QuizService

        quiz_llm = _StubLLM("quiz")
        quiz_svc = QuizService(retrieval_service=HybridRetrievalService(), llm_service=quiz_llm)
        quiz_obj, msg, _ = await quiz_svc.generate_quiz(user=user, db=db)
        # Verify CST203 chunks were never retrieved for CST201 context
        for call in quiz_llm.calls:
            ctx = call["messages"][0]["content"]
            assert "De Morgan" not in ctx and "idempotent" not in ctx, f"Quiz retrieved CST203 chunk: {ctx}"

        # 2. DailyTask for CST201 should NOT retrieve CST203 chunks
        from app.services import adaptive_learning as al_mod

        async def _fake_recs(*args, **kwargs):
            return AdaptiveRecommendationsResponse(
                items=[
                    AdaptiveRecommendation(
                        recommendation_type="REVIEW_WEAK_TOPIC",
                        priority="HIGH",
                        source="ADAPTIVE",
                        subject_id=subj_a.id,
                        subject_code=subj_a.code,
                        subject_name=subj_a.name,
                        module="Module 1",
                        topic="Boolean Algebra",
                        reason="weak",
                        priority_score=1.0,
                        suggested_activity="REVIEW",
                    )
                ],
                total=1,
            )

        monkeypatch.setattr(al_mod.adaptive_learning_service, "get_recommendations", _fake_recs)
        dt_llm = _StubLLM("daily_task")
        dt_svc = DailyTaskService(retrieval_service=HybridRetrievalService(), llm_service=dt_llm)
        task_obj, dt_msg, _ = await dt_svc.generate_daily_task(user=user, db=db)
        for call in dt_llm.calls:
            ctx = call["messages"][0]["content"]
            assert "De Morgan" not in ctx and "idempotent" not in ctx, f"DailyTask retrieved CST203 chunk: {ctx}"

        # 3. Chat scoped to CST201 should NOT retrieve CST203 chunks
        assert "subject_code" in ChatRequest.model_fields, "ChatRequest has no optional subject_code field"
        chat_llm = _StubLLM("chat")
        chat_svc = ChatService(retrieval_service=HybridRetrievalService(), llm_service=chat_llm)
        req = ChatRequest(message="Explain Boolean algebra idempotent law", subject_code="CST201")
        _, _, sources = await chat_svc.answer_chat(request=req, user=user, db=db)
        assert len(sources) == 0, f"Chat leaked non-CST201 sources: {sources}"


@pytest.mark.asyncio
async def test_1b_syllabus_and_pyq_leak_into_grounding_consumers(monkeypatch):
    """Prove 1b: syllabus and pyq chunks leak into chat, quiz, daily_task, and hint_tutor."""
    fx = await _seed_s3_fixture()
    user: User = fx["user"]
    subj_a: Subject = fx["subj_a"]

    async with async_session_factory() as db:
        user = (
            await db.execute(
                select(User).options(selectinload(User.profile)).where(User.id == user.id)
            )
        ).scalar_one()
        # 1. Chat asking about syllabus/PYQ content
        chat_llm = _StubLLM("chat")
        chat_svc = ChatService(retrieval_service=HybridRetrievalService(), llm_service=chat_llm)
        _, _, chat_sources = await chat_svc.answer_chat(
            request=ChatRequest(message="Explain Euler handshake lemma for planar graphs"),
            user=user,
            db=db,
        )
        assert len(chat_sources) == 0, f"Chat returned PYQ chunk: {chat_sources}"

        # 2. Quiz on a topic only present in syllabus ("predicate logic")
        act = LearningActivity(
            user_id=user.id,
            activity_type="CHAT",
            subject_id=subj_a.id,
            document_id=fx["doc_a_syl"].id,
            topic="Predicate Logic",
            module="Module 1",
            source="ASSISTANT",
            query="Predicate Logic",
            metadata_json={"grounded": True, "retrieval_sufficient": True},
        )
        db.add(act)
        await db.commit()

        from app.services.quiz import QuizService

        quiz_svc = QuizService(retrieval_service=HybridRetrievalService(), llm_service=_StubLLM("quiz"))
        quiz_obj, _, _ = await quiz_svc.generate_quiz(user=user, db=db)
        assert quiz_obj is None, "Quiz grounded on syllabus document instead of excluding syllabus"

        # 3. DailyTask on a topic only present in PYQ ("Graph Theory")
        from app.services import adaptive_learning as al_mod

        async def _fake_recs(*args, **kwargs):
            return AdaptiveRecommendationsResponse(
                items=[
                    AdaptiveRecommendation(
                        recommendation_type="REVIEW_WEAK_TOPIC",
                        priority="HIGH",
                        source="ADAPTIVE",
                        subject_id=subj_a.id,
                        subject_code=subj_a.code,
                        subject_name=subj_a.name,
                        module="Module 2",
                        topic="Graph Theory",
                        reason="weak",
                        priority_score=1.0,
                        suggested_activity="REVIEW",
                    )
                ],
                total=1,
            )

        monkeypatch.setattr(al_mod.adaptive_learning_service, "get_recommendations", _fake_recs)
        dt_svc = DailyTaskService(retrieval_service=HybridRetrievalService(), llm_service=_StubLLM("daily_task"))
        task_obj, _, _ = await dt_svc.generate_daily_task(user=user, db=db)
        assert task_obj is None, "DailyTask grounded on PYQ document instead of excluding pyq"

        # 4. HintTutor for a question whose keywords only match PYQ chunk
        q_row = Quiz(
            user_id=user.id,
            subject_id=subj_a.id,
            title="Test Quiz",
            description="Test",
            quiz_type="EXAM_PRACTICE",
            status="IN_PROGRESS",
            question_count=1,
            estimated_minutes=5,
        )
        db.add(q_row)
        await db.flush()
        qq = QuizQuestion(
            quiz_id=q_row.id,
            question_order=1,
            question_type="SHORT_ANSWER",
            question_text="Prove Euler handshake lemma for planar graphs.",
            correct_answer="Sum of degrees equals 2|E|",
            module="Module 2",
            topic="Graph Theory",
        )
        db.add(qq)
        await db.commit()

        hint_svc = HintTutorService(retrieval_service=HybridRetrievalService(), llm_service=_StubLLM("chat"))
        hint_res = await hint_svc.get_hint(
            req=HintRequest(
                question_id=qq.id,
                subject_id=subj_a.id,
                question_stem=qq.question_text,
                level=1,
            ),
            user=user,
            db=db,
        )
        assert hint_res.grounded is False, f"HintTutor grounded on PYQ chunk: {hint_res.citations}"


@pytest.mark.asyncio
async def test_1c_module_practice_zero_chunks_falls_back_to_other_modules():
    """Prove 1c: MODULE_PRACTICE for Module 3 (0 chunks) silently uses Module 1 chunks instead of 422."""
    fx = await _seed_s3_fixture()
    user: User = fx["user"]
    subj_a: Subject = fx["subj_a"]

    async with async_session_factory() as db:
        user = (
            await db.execute(
                select(User).options(selectinload(User.profile)).where(User.id == user.id)
            )
        ).scalar_one()
        ep_svc = ExamPracticeService(
            retrieval_service=HybridRetrievalService(),
            llm_service=_StubLLM("exam_practice"),
        )
        with pytest.raises(HTTPException) as exc_info:
            await ep_svc.generate_exam_practice(
                request=ExamPracticeGenerateRequest(
                    subject_id=subj_a.id,
                    mode="MODULE_PRACTICE",
                    module="Module 3",
                    question_count=5,
                ),
                user=user,
                db=db,
                persist=False,
            )
        assert exc_info.value.status_code == 422
        assert isinstance(exc_info.value.detail, dict)
        assert exc_info.value.detail.get("code") == "MODULE_NOTES_UNAVAILABLE"
        assert "No notes have been loaded for Module 3" in exc_info.value.detail.get("message", "")


def _build_multipage_pdf(page_texts: List[str]) -> bytes:
    """Build a valid minimal multi-page PDF with extractable text per page using pure Python."""
    objects: List[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog_id = add_obj(b"")  # placeholder 1
    pages_id = add_obj(b"")    # placeholder 2
    font_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    page_ids: List[int] = []
    for text in page_texts:
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode("latin-1")
        content_id = add_obj(
            f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1")
            + stream
            + b"\nendstream"
        )
        page_id = add_obj(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>".encode("latin-1")
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("latin-1")
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("latin-1")

    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{idx} 0 obj\n".encode("latin-1"))
        buf.extend(obj)
        buf.extend(b"\nendobj\n")

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return bytes(buf)


class _InMemoryStorage:
    def __init__(self, payload_bytes: bytes):
        self.payload_bytes = payload_bytes

    async def download_file(self, storage_path: str) -> bytes:
        return self.payload_bytes


@pytest.mark.asyncio
async def test_5_module_override_wins_over_regex_and_normalizes_qdrant_filter():
    """Verify module_override wins over regex, writes 'Module N' to PG & Qdrant, and normalizes filters."""
    from app.services.embedding import get_embedding_service
    from app.services.processor import DocumentProcessor
    from app.services.qdrant import QdrantService

    qdrant = QdrantService(collection_name=f"test_hardening_{uuid.uuid4().hex[:8]}")
    get_bm25_service().clear()

    pdf_bytes = _build_multipage_pdf([
        "Module 2 Graph Theory and Trees. An Euler circuit visits every edge once.",
        "Module 2 Planar Graphs and Kuratowski theorem for graph planarity.",
    ])

    async with async_session_factory() as db:
        subj = Subject(branch="CSE", semester="S3", code="CST201", name="Discrete Computational Structures")
        db.add(subj)
        await db.flush()

        doc = AcademicDocument(
            subject_id=subj.id,
            title="CST201 Module 1 Conflicting Title",
            document_type="notes",
            file_name="cst201_mod1.pdf",
            storage_path="academic/cse/s3/cst201/mod4.pdf",
            file_url="https://storage.local/mod4.pdf",
        )
        db.add(doc)
        await db.commit()

        proc = DocumentProcessor(storage_service=_InMemoryStorage(pdf_bytes), qdrant_service=qdrant)

        with pytest.raises(ValueError):
            await proc.process_document(doc.id, session=db, module_override=7)

        job = await proc.process_document(doc.id, session=db, module_override=4)
        assert job.status == ProcessingStatus.COMPLETED.value

        chunks = (
            await db.execute(select(DocumentChunk).where(DocumentChunk.document_id == doc.id))
        ).scalars().all()
        assert len(chunks) >= 1
        assert all(c.metadata_json.get("module") == "Module 4" for c in chunks)

        # Qdrant payload and normalized filter ('4', 'mod 4', 'Module 4') must all match
        qvec = get_embedding_service().generate_query_embedding("Euler circuit")
        for raw_filter in ("4", "mod 4", "Module 4"):
            hits = qdrant.search(qvec, limit=5, filters={"subject_code": "CST201", "module": raw_filter})
            assert len(hits) >= 1, f"Qdrant filter module={raw_filter!r} returned 0 hits"
            assert all(h["metadata"].get("module") == "Module 4" for h in hits)


@pytest.mark.asyncio
async def test_6_multipage_pdf_page_numbers_and_missing_page_citation():
    """Verify page_number survives multi-page PDF extraction/chunking and check citation when missing."""
    from app.services.prompt_builder import format_structured_citations
    from app.services.processor import DocumentProcessor
    from app.services.qdrant import QdrantService

    qdrant = QdrantService(collection_name=f"test_hardening_{uuid.uuid4().hex[:8]}")
    get_bm25_service().clear()

    # 3 distinct pages; each page > 450 chars so chunks stay separated across pages
    p1 = "Page one discusses Propositional Logic truth tables and tautologies. " + ("logic " * 70)
    p2 = "Page two discusses Predicate Logic universal and existential quantifiers. " + ("quantifier " * 60)
    p3 = "Page three discusses Mathematical Induction base case and inductive step. " + ("induction " * 60)
    pdf_bytes = _build_multipage_pdf([p1, p2, p3])

    async with async_session_factory() as db:
        subj = Subject(branch="CSE", semester="S3", code="CST201", name="Discrete Computational Structures")
        db.add(subj)
        await db.flush()
        doc = AcademicDocument(
            subject_id=subj.id,
            title="CST201 MultiPage Notes",
            document_type="notes",
            file_name="cst201_multipage.pdf",
            storage_path="academic/cse/s3/cst201/mp.pdf",
            file_url="https://storage.local/mp.pdf",
        )
        db.add(doc)
        await db.commit()

        proc = DocumentProcessor(storage_service=_InMemoryStorage(pdf_bytes), qdrant_service=qdrant)
        job = await proc.process_document(doc.id, session=db, module_override=1)
        assert job.status == ProcessingStatus.COMPLETED.value

        chunks = (
            await db.execute(
                select(DocumentChunk)
                .where(DocumentChunk.document_id == doc.id)
                .order_by(DocumentChunk.chunk_index)
            )
        ).scalars().all()
        pages_seen = {c.metadata_json.get("page_number") for c in chunks}
        assert {1, 2, 3}.issubset(pages_seen), f"Expected pages 1,2,3 in chunks, got {pages_seen}"

        # Citation formatting with and without page_number
        cit_with_page = format_structured_citations([
            {"metadata": {"subject_code": "CST201", "subject_name": "Discrete Computational Structures", "module": "Module 1", "page_number": 2}}
        ])
        assert "Page:\n2" in cit_with_page

        cit_without_page = format_structured_citations([
            {"metadata": {"subject_code": "CST201", "subject_name": "Discrete Computational Structures", "module": "Module 1"}}
        ])
        assert "📘 CST201 Discrete Computational Structures" in cit_without_page
        assert "Module:\nModule 1" in cit_without_page
        assert "Page:" not in cit_without_page
