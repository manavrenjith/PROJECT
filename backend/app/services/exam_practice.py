import time
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple


from fastapi import HTTPException, status
from sqlalchemy import String, distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, noload, selectinload

from app.core.config import Settings, get_settings
from app.db.models.academic_document import AcademicDocument
from app.db.models.concept import Concept
from app.db.models.document_chunk import DocumentChunk
from app.db.models.learning_activity import LearningActivity
from app.db.models.quiz import Quiz, QuizAnswer, QuizAttempt, QuizQuestion
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.schemas.adaptive import AdaptiveRecommendation
from app.schemas.exam_practice import (
    ExamPracticeGenerateRequest,
    ExamPracticeHistoryItemResponse,
    ExamPracticeHistoryResponse,
    ExamPracticeQuestionResponse,
    ExamPracticeQuestionResultResponse,
    ExamPracticeResponse,
    ExamPracticeSubjectAvailabilityResponse,
    ExamPracticeSubmitResponse,
    ExamPracticeWeakTopicItem,
    ExamPracticeWeakTopicsResponse,
)
from app.schemas.quiz import QuizSubmitAnswerItem
from app.services.adaptive_learning import AdaptiveLearningService, get_adaptive_learning_service
from app.services.learning_activity import LearningActivityService, get_learning_activity_service
from app.services.llm import LLMService, get_llm_service
from app.services.progress import ProgressService, progress_service
from app.services.quiz import QuizService, get_quiz_service
from app.services.question_quality import QuestionQualityGate
from app.services.retrieval import HybridRetrievalService, get_retrieval_service
from app.services.retrieval_validator import (
    RetrievalValidationService,
    get_retrieval_validator,
)

logger = logging.getLogger("app.exam_practice.service")

EXAM_PRACTICE_SYSTEM_PROMPT = """You are an expert KTU (APJ Abdul Kalam Technological University) academic examiner and question setter for PADAM.
Your task is to generate a rigorous, exam-oriented practice session for engineering students testing deep understanding of academic topics.

CORE PRINCIPLE: TEST TECHNICAL CONCEPTS & MECHANISMS, NOT METADATA, CURRICULUM BOILERPLATE, OR TRIVIAL RECALL
Every question must evaluate genuine engineering and academic mastery of the topics present in the retrieved material:
- Technical definitions and fundamental principles
- Working mechanisms, processes, protocols, and architectures
- Algorithms, flow of operations, and mathematical formulations
- Classifications, characteristics, and comparative analyses
- Practical engineering trade-offs, advantages, and limitations
- Scenario-based reasoning, numerical/problem-based questions, and technical applications

STRICT ACADEMIC QUALITY RULES — AUTOMATICALLY REJECTED QUESTIONS:
1. NEVER test TEXTBOOK METADATA: Do NOT ask for textbook author names (e.g. Stuart Russell, Peter Norvig, Tanenbaum), textbook titles, editions, publishers (Pearson, McGraw-Hill), or publication years.
2. NEVER test CURRICULUM/SYLLABUS FRAMEWORK METADATA: Do NOT ask about Course Outcomes (COs), Program Outcomes (POs), PO-CO mapping, abstract outcomes, or curriculum taxonomy.
3. NEVER test ADMINISTRATIVE/ACCREDITATION METADATA: Do NOT ask about NBA, NAAC, AICTE, university/board names, semester/branch rules, credits, or faculty/college information.
4. NEVER test SYLLABUS STRUCTURE OR SEQUENCING: Do NOT ask what typically follows after Course Outcomes, what is covered in a module, module numbers themselves, or structural order of course materials.
5. NEVER test DOCUMENT OR SLIDE METADATA: Do NOT ask about document file names, slide numbers, page numbers, bullet point numbers, or document section titles.
6. NEVER test SUBJECT CODES OR TITLES: Do NOT ask "What is the subject code of X?" or course title trivia.
7. NEVER use hedging boilerplate such as "According to the material, what is X?", "As per standard academic guidelines...", or "In the document...". Test the technical concept directly:
   - Prefer: "Which of the following best explains the purpose of X?"
   - Prefer: "How does X differ from Y?"
   - Prefer: "Which mechanism is responsible for X?"
8. NEVER test mere existence or syllabus inclusion (e.g., "Is X covered in the syllabus?").
9. GROUNDING REQUIREMENT: The correct answer and explanation MUST be directly provable from the retrieved technical excerpts. Do NOT introduce external ungrounded facts. MCQ distractors must be plausible technical domain terms related to the same concept.

QUESTION EXAMPLES:
- BAD (REJECTED): "Who are the authors of the prescribed textbook 'Artificial Intelligence: A Modern Approach'?"
- BAD (REJECTED): "Which organization defines the abstract POs referenced in the curriculum mapping context?"
- BAD (REJECTED): "In the structural breakdown of the course materials, what typically follows immediately after the Course Outcomes?"
- BAD (REJECTED): "What is the subject code of Web Programming?"
- BAD (REJECTED): "What topics are included in Module 1?"
- BAD (REJECTED): "Which module covers WebSockets?"
- BAD (REJECTED): "According to the material, what is an Agent?"
- GOOD (ACCEPTED): "Which protocol provides full-duplex communication over a single TCP connection?"
- GOOD (ACCEPTED): "How does the WebSocket handshake establish a persistent connection using HTTP 101 Switching Protocols?"
- GOOD (ACCEPTED): "In PHP form processing, what is the key functional difference between superglobal arrays $_GET and $_POST regarding URL parameter exposure?"
- GOOD (ACCEPTED): "State the primary objective of Hazard Identification and Risk Assessment (HIRA) in industrial safety management."
- GOOD (ACCEPTED): "Which four factors formally determine the rationality of an intelligent agent at any given time?"
- GOOD (ACCEPTED): "How does the admissibility of a heuristic function guarantee the optimality of A* tree search?"

DISTRIBUTION & SPECIFICATION:
Create exactly {question_count} questions adhering to:
- Approximate distribution: 50% MCQ, 30% TRUE_FALSE, 20% SHORT_ANSWER.
- For each question:
  - question_order: integer (1 to {question_count})
  - question_type: 'MCQ', 'TRUE_FALSE', or 'SHORT_ANSWER'
  - concept: specific technical concept or mechanism tested (e.g., "Superglobal $_POST Array", "WebSocket Handshake", "A* Admissibility")
  - source_excerpt_index: integer (1 to {question_count} or matching the excerpt number) indicating the source excerpt that proves the answer
  - question_text: formal, exam-quality question statement testing the concept directly
  - options: 4 distinct conceptual choices for MCQ; ["True", "False"] for TRUE_FALSE; null for SHORT_ANSWER
  - correct_answer: exact correct choice or concise model answer
  - explanation: concise 1-2 sentence technical explanation grounded strictly in the concept. Do not write lengthy essays.
  - grounding_evidence: concise factual phrase directly quoted from the chosen excerpt supporting the answer

OUTPUT FORMAT:
Respond with ONLY a raw JSON object (no markdown fences, no explanatory text):
{{
  "title": "Exam Practice: <Topic/Focus>",
  "description": "...",
  "questions": [
    {{
      "question_order": 1,
      "question_type": "MCQ",
      "concept": "...",
      "source_excerpt_index": 1,
      "grounding_evidence": "...",
      "question_text": "...",
      "options": ["...", "...", "...", "..."],
      "correct_answer": "...",
      "explanation": "..."
    }}
  ]
}}
"""



class ExamPracticeService:
    """Orchestrates KTU Exam Preparation and PYQ practice sessions."""

    _context_cache: Dict[Tuple[Any, ...], Tuple[float, List[Dict[str, Any]]]] = {}

    def __init__(
        self,
        retrieval_service: Optional[HybridRetrievalService] = None,
        llm_service: Optional[LLMService] = None,
        validator_service: Optional[RetrievalValidationService] = None,
        quiz_service: Optional[QuizService] = None,
        learning_service: Optional[LearningActivityService] = None,
        adaptive_service: Optional[AdaptiveLearningService] = None,
        settings: Optional[Settings] = None,
    ):
        self.retrieval = retrieval_service or get_retrieval_service()
        self.llm = llm_service or get_llm_service()
        self.validator = validator_service or get_retrieval_validator()
        self.quiz_service = quiz_service or get_quiz_service()
        self.learning_service = learning_service or get_learning_activity_service()
        self.adaptive_service = adaptive_service or get_adaptive_learning_service()
        self._custom_settings = settings is not None
        self.settings = settings or get_settings()
        self._context_cache = {}

    def _active_settings(self) -> Settings:
        if self._custom_settings:
            return self.settings
        current = get_settings()
        if current is not self.settings:
            self.settings = current
        return self.settings

    def _is_question_bank_capture_enabled(self) -> bool:
        return bool(self._active_settings().ENABLE_QUESTION_BANK_CAPTURE)

    def _filter_retrieved_chunks(
        self,
        retrieved_chunks: List[Dict[str, Any]],
        subject_code: str,
        target_module: Optional[str],
        mode: str,
    ) -> List[Dict[str, Any]]:
        """Filter retrieved chunks to the target subject and module when present."""
        if not retrieved_chunks:
            return retrieved_chunks

        subj_filtered = [
            c for c in retrieved_chunks
            if not (c.get("metadata") or {}).get("subject_code")
            or (c.get("metadata") or {}).get("subject_code", "").upper() == subject_code.upper()
        ]
        chunks = subj_filtered if subj_filtered else retrieved_chunks

        if target_module and chunks and mode != "PYQ_PRACTICE":
            mod_match = re.search(r"\b([1-5])\b", target_module)
            if mod_match:
                mod_num = mod_match.group(1)

                def _matches_target_mod(c: Dict[str, Any]) -> bool:
                    meta = c.get("metadata") or {}
                    c_mod = str(meta.get("module") or "")
                    if re.search(rf"\b(?:module|mod|m)?\s*{mod_num}\b", c_mod, re.IGNORECASE):
                        return True
                    doc_t = str(meta.get("document_title") or meta.get("title") or "")
                    if re.search(rf"\b(?:module|mod|m)\s*{mod_num}\b", doc_t, re.IGNORECASE):
                        return True
                    fn = str(meta.get("file_name") or "")
                    if re.search(rf"\b(?:module|mod|m)\s*{mod_num}\b", fn, re.IGNORECASE):
                        return True
                    return False

                mod_filtered = [c for c in chunks if _matches_target_mod(c)]
                return mod_filtered

        return chunks

    def _has_substantive_concept_match(self, chunks: List[Dict[str, Any]], phrase: str) -> bool:
        """Verify at least one retrieved chunk overlaps substantively with the concept terms."""
        tokens = self.validator._extract_substantive_tokens(phrase)
        if not tokens:
            return True
        for c in chunks:
            c_text = (str(c.get("content", "")) + " " + json.dumps(c.get("metadata", {}))).lower()
            if any(tok.lower() in c_text for tok in tokens):
                return True
        return False

    @staticmethod
    def _calculate_question_points_distribution(total_questions: int, quiz_type: str = "EXAM_PRACTICE") -> List[int]:
        """Distribute server-authoritative session points among questions so each has integer possible_points."""
        if total_questions <= 0:
            return []
        qt = (quiz_type or "EXAM_PRACTICE").upper()
        max_pts = 35 if qt == "PYQ_PRACTICE" else 25
        base = max(1, max_pts // total_questions)
        remainder = max(0, max_pts - (base * total_questions))
        return [base + 1 if i < remainder else base for i in range(total_questions)]

    async def get_subject_availability(
        self,
        subject_id: uuid.UUID,
        user: User,
        db: AsyncSession,
    ) -> ExamPracticeSubjectAvailabilityResponse:
        """Inspect available KTU notes, modules, and verified PYQ papers for a subject."""
        # 1. Fetch Subject
        subj_stmt = select(Subject).where(Subject.id == subject_id)
        subject = (await db.execute(subj_stmt)).scalar_one_or_none()
        if not subject:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found.")

        # 2. Check documents
        docs_stmt = select(AcademicDocument).where(AcademicDocument.subject_id == subject_id)
        docs = list((await db.execute(docs_stmt)).scalars().all())

        has_notes = any(d.document_type.lower() in ("notes", "study_material", "syllabus") for d in docs)
        pyq_docs = [d for d in docs if d.document_type.lower() in ("pyq", "question_paper")]
        has_pyqs = len(pyq_docs) > 0

        # Extract available years from PYQ document titles
        available_years: List[int] = []
        for d in pyq_docs:
            years = re.findall(r"\b(201\d|202\d)\b", d.title)
            for y in years:
                y_int = int(y)
                if y_int not in available_years:
                    available_years.append(y_int)
        available_years.sort(reverse=True)

        # 3. Extract distinct modules efficiently from document titles and file names
        modules_set: Set[str] = set()
        for d in docs:
            for text in (d.title or "", d.file_name or ""):
                matches = re.findall(r"(?:module|mod|m)\s*([1-5])\b", text, re.IGNORECASE)
                for num in matches:
                    modules_set.add(f"Module {num}")

        sorted_modules = sorted(list(modules_set))
        if not sorted_modules:
            sorted_modules = ["Module 1", "Module 2", "Module 3", "Module 4", "Module 5"]

        return ExamPracticeSubjectAvailabilityResponse(
            subject_id=subject.id,
            subject_code=subject.code,
            subject_name=subject.name,
            semester=subject.semester,
            branch=subject.branch,
            modules=sorted_modules,
            has_notes=has_notes,
            has_pyqs=has_pyqs,
            available_years=available_years,
        )

    async def get_weak_topics(
        self,
        user: User,
        db: AsyncSession,
        subject_id: Optional[uuid.UUID] = None,
    ) -> ExamPracticeWeakTopicsResponse:
        """Fetch the student's current weak topics available for targeted exam practice."""
        weak_res = await progress_service.get_weak_topics(user, db)
        items: List[ExamPracticeWeakTopicItem] = []

        subj_code_filter: Optional[str] = None
        if subject_id:
            subj = (await db.execute(select(Subject).where(Subject.id == subject_id))).scalar_one_or_none()
            if subj:
                subj_code_filter = subj.code.upper().strip()

        for wt in weak_res.items:
            if subj_code_filter and wt.subject_code and wt.subject_code.upper().strip() != subj_code_filter:
                continue

            items.append(
                ExamPracticeWeakTopicItem(
                    topic=wt.topic,
                    subject_code=wt.subject_code,
                    module=wt.module,
                    quiz_average_percentage=wt.quiz_average_percentage,
                    incorrect_answers=wt.incorrect_answers,
                    reason=wt.reason,
                    detected_at=wt.detected_at,
                )
            )

        return ExamPracticeWeakTopicsResponse(items=items, total=len(items))

    async def generate_exam_practice(
        self,
        request: ExamPracticeGenerateRequest,
        user: User,
        db: AsyncSession,
        persist: bool = True,
    ) -> ExamPracticeResponse:
        """Generate an exam practice session grounded strictly in KTU academic materials."""
        # 1. Subject validation
        subj_stmt = select(Subject).where(Subject.id == request.subject_id)
        subject = (await db.execute(subj_stmt)).scalar_one_or_none()
        if not subject:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found.")

        # Academic context validation (if student has profile)
        if user.profile:
            student_branch = user.profile.branch
            student_semester = user.profile.active_semester
            if (
                student_branch
                and subject.branch
                and subject.branch != "COMMON"
                and student_branch.upper() != subject.branch.upper()
            ):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Subject {subject.code} ({subject.branch}) is outside your academic branch ({student_branch}).",
                )

        # 2. Optional Concept-Targeted Practice validation (behind ENABLE_CONCEPT_TARGETED_PRACTICE)
        active_settings = self._active_settings()
        targeted_concept: Optional[Concept] = None
        concept_targeting = "off"

        # 3. Question count validation
        min_q = active_settings.EXAM_PRACTICE_MIN_QUESTION_COUNT
        max_q = active_settings.EXAM_PRACTICE_MAX_QUESTION_COUNT
        question_count = max(min_q, min(request.question_count, max_q))

        # 4. Mode validation
        mode = request.mode.upper().strip()
        allowed_modes = {"SUBJECT_PRACTICE", "MODULE_PRACTICE", "WEAK_TOPIC_PRACTICE", "PYQ_PRACTICE"}
        if mode not in allowed_modes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid mode '{request.mode}'. Allowed: {', '.join(sorted(allowed_modes))}",
            )

        # 5. Mode-specific handling
        target_topic = request.topic
        target_module = request.module
        exam_year: Optional[int] = request.year
        source_type = "AI_GENERATED"
        pyq_doc_used: Optional[AcademicDocument] = None

        if active_settings.ENABLE_CONCEPT_TARGETED_PRACTICE and request.concept_id is not None:
            c_stmt = select(Concept).where(
                Concept.id == request.concept_id,
                Concept.subject_id == subject.id,
            )
            targeted_concept = (await db.execute(c_stmt)).scalar_one_or_none()
            if targeted_concept is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Concept not found.",
                )
            if not target_module and targeted_concept.module:
                target_module = targeted_concept.module

        if mode == "PYQ_PRACTICE":
            # Check for actual uploaded PYQ documents
            pyq_query = select(AcademicDocument).where(
                AcademicDocument.subject_id == subject.id,
                func.lower(AcademicDocument.document_type) == "pyq",
            )
            if exam_year:
                pyq_query = pyq_query.where(AcademicDocument.title.ilike(f"%{exam_year}%"))

            pyq_docs = list((await db.execute(pyq_query)).scalars().all())
            if not pyq_docs:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No verified previous-year question paper is available for this subject.",
                )

            pyq_doc_used = pyq_docs[0]
            source_type = "PYQ"
            # Extract exam year if not given
            if not exam_year:
                m_year = re.search(r"\b(201\d|202\d)\b", pyq_doc_used.title)
                if m_year:
                    exam_year = int(m_year.group(1))

        elif mode == "MODULE_PRACTICE":
            if not target_module or not target_module.strip():
                target_module = "Module 1"

        elif mode == "WEAK_TOPIC_PRACTICE" and targeted_concept is None:
            if not target_topic or not target_topic.strip():
                # Auto-resolve from weak topics
                wt_res = await self.get_weak_topics(user, db, subject_id=subject.id)
                if wt_res.items:
                    target_topic = wt_res.items[0].topic
                    target_module = wt_res.items[0].module
                else:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="We don't have enough assessment evidence to identify weak topics yet.",
                    )

        # 5b. Reviewed Question Bank Serving (behind ENABLE_BANK_SERVING)
        requested_concept = targeted_concept
        bank_items_used: List[Any] = []
        session_question_source: Optional[str] = None
        llm_question_count = question_count
        if (
            active_settings.ENABLE_BANK_SERVING
            and targeted_concept is not None
            and mode != "PYQ_PRACTICE"
        ):
            from app.services.question_bank import select_items

            bank_items_used = await select_items(
                db,
                subject_id=subject.id,
                concept_id=targeted_concept.id,
                n=question_count,
                user_id=user.id,
                exclude_held_out=True,
                only_reviewed=True,
                recently_seen_days=14,
                seed=uuid.uuid4().int & 0x7FFFFFFF,
            )
            llm_question_count = max(0, question_count - len(bank_items_used))
            if llm_question_count == 0:
                concept_targeting = "targeted"
                target_topic = targeted_concept.topic
                session_question_source = "bank"
                return await self._finalize_exam_practice_session(
                    db=db,
                    user=user,
                    subject=subject,
                    mode=mode,
                    source_type=source_type,
                    exam_year=exam_year,
                    target_topic=target_topic,
                    target_module=target_module,
                    pyq_doc_used=pyq_doc_used,
                    concept_targeting=concept_targeting,
                    targeted_concept=requested_concept,
                    requested_concept=requested_concept,
                    bank_items_used=bank_items_used,
                    questions_list=[],
                    parsed_data={},
                    chunk_lookup={},
                    session_question_source=session_question_source,
                    persist=persist,
                )
            elif bank_items_used:
                session_question_source = "mixed"
            else:
                session_question_source = "generated"
        elif active_settings.ENABLE_BANK_SERVING:
            session_question_source = "generated"

        # 6. Hybrid Retrieval & Strict Grounding (try concept-focused retrieval first when enabled)
        branch = subject.branch
        semester = subject.semester
        accepted_chunks: List[Dict[str, Any]] = []
        search_query = f"{subject.code} {subject.name} {target_topic or ''} {target_module or ''}".strip()

        if targeted_concept is not None:
            c_topic = (targeted_concept.topic or "").strip()
            c_key = (targeted_concept.canonical_key or "").strip()
            concept_terms = c_topic if c_key.lower() == c_topic.lower() else f"{c_topic} {c_key}".strip()
            concept_query = (
                f"{subject.code} {subject.name} {concept_terms} previous question paper {exam_year or ''}".strip()
                if mode == "PYQ_PRACTICE"
                else f"{subject.code} {subject.name} {concept_terms} {target_module or ''}".strip()
            )
            excluded_doc_types = (
                active_settings.excluded_grounding_document_types
                if mode != "PYQ_PRACTICE"
                else None
            )
            concept_chunks = await self.retrieval.search(
                query=concept_query,
                subject_code=subject.code,
                module=target_module,
                branch=branch,
                semester=semester,
                document_type="pyq" if mode == "PYQ_PRACTICE" else None,
                exclude_document_types=excluded_doc_types,
                top_k=6,
                db_session=db,
            )
            concept_chunks = self._filter_retrieved_chunks(concept_chunks, subject.code, target_module, mode)
            if concept_chunks:
                concept_validation = self.validator.validate(
                    retrieved_chunks=concept_chunks,
                    query=concept_query,
                    student_branch=branch,
                    student_semester=semester,
                    min_score=0.40 if mode in ("SUBJECT_PRACTICE", "MODULE_PRACTICE") else None,
                )
                candidate_accepted = (
                    concept_validation.accepted_chunks
                    if concept_validation.is_valid
                    else (concept_chunks if mode == "PYQ_PRACTICE" else [])
                )
                if candidate_accepted and self._has_substantive_concept_match(candidate_accepted, concept_terms):
                    concept_targeting = "targeted"
                    accepted_chunks = candidate_accepted
                    search_query = concept_query
                    target_topic = c_topic

            if concept_targeting != "targeted":
                logger.info(
                    f"Concept-targeted retrieval fell back to module-level for concept '{targeted_concept.topic}' ({subject.code})."
                )
                concept_targeting = "fallback_module"
                targeted_concept = None

        if concept_targeting != "targeted":
            search_query = f"{subject.code} {subject.name} {target_topic or ''} {target_module or ''}".strip()
            if mode == "PYQ_PRACTICE":
                search_query = f"{subject.code} {subject.name} previous question paper {exam_year or ''}".strip()

            cache_key = (
                str(subject.id),
                target_module or "",
                mode,
                target_topic or "",
                str(exam_year) if exam_year else "",
                branch or "",
                semester or "",
            )
            now_ts = time.time()
            cached_entry = self._context_cache.get(cache_key)

            if cached_entry and (now_ts - cached_entry[0] < 300):
                retrieved_chunks = cached_entry[1]
            else:
                excluded_doc_types = (
                    active_settings.excluded_grounding_document_types
                    if mode != "PYQ_PRACTICE"
                    else None
                )
                retrieved_chunks = await self.retrieval.search(
                    query=search_query,
                    subject_code=subject.code,
                    module=target_module,
                    branch=branch,
                    semester=semester,
                    document_type="pyq" if mode == "PYQ_PRACTICE" else None,
                    exclude_document_types=excluded_doc_types,
                    top_k=6,
                    db_session=db,
                )
                retrieved_chunks = self._filter_retrieved_chunks(retrieved_chunks, subject.code, target_module, mode)

                # Fallback: if hybrid retrieval returned empty chunks, query verified document_chunks table directly
                if not retrieved_chunks:
                    dc_stmt = (
                        select(DocumentChunk, AcademicDocument)
                        .join(AcademicDocument, DocumentChunk.document_id == AcademicDocument.id)
                        .where(AcademicDocument.subject_id == subject.id)
                    )
                    if mode == "PYQ_PRACTICE":
                        dc_stmt = dc_stmt.where(AcademicDocument.document_type.in_(["pyq", "question_paper"]))
                        if pyq_doc_used:
                            dc_stmt = dc_stmt.where(DocumentChunk.document_id == pyq_doc_used.id)
                    else:
                        if excluded_doc_types:
                            dc_stmt = dc_stmt.where(
                                func.lower(AcademicDocument.document_type).notin_(excluded_doc_types)
                            )
                        else:
                            dc_stmt = dc_stmt.where(AcademicDocument.document_type.notin_(["pyq", "question_paper"]))
                        if target_module:
                            mod_match = re.search(r"\b([1-6])\b", target_module)
                            if mod_match:
                                num = mod_match.group(1)
                                dc_stmt = dc_stmt.where(
                                    (func.cast(DocumentChunk.metadata_json, String).ilike(f"%Module {num}%"))
                                    | (AcademicDocument.title.ilike(f"%module{num}%"))
                                    | (AcademicDocument.title.ilike(f"%module {num}%"))
                                    | (AcademicDocument.title.ilike(f"%mod {num}%"))
                                    | (AcademicDocument.file_name.ilike(f"%mod {num}%"))
                                    | (AcademicDocument.file_name.ilike(f"%module {num}%"))
                                    | (AcademicDocument.file_name.ilike(f"%m{num}%"))
                                )

                    raw_records = list((await db.execute(dc_stmt.order_by(DocumentChunk.chunk_index).limit(8))).all())
                    if raw_records:
                        retrieved_chunks = [
                            {
                                "chunk_id": str(c.id),
                                "content": c.content,
                                "metadata": {
                                    **(c.metadata_json or {}),
                                    "subject_code": subject.code,
                                    "branch": branch or (c.metadata_json or {}).get("branch", "CSE"),
                                    "semester": semester or (c.metadata_json or {}).get("semester", "S7"),
                                    "document_title": doc.title,
                                    "file_name": doc.file_name,
                                    "document_id": str(doc.id),
                                    "module": (c.metadata_json or {}).get("module") or target_module,
                                },
                                "score": 0.65,
                            }
                            for c, doc in raw_records
                        ]

                if retrieved_chunks:
                    retrieved_chunks = self._filter_retrieved_chunks(
                        retrieved_chunks, subject.code, target_module, mode
                    )
                if retrieved_chunks:
                    self._context_cache[cache_key] = (now_ts, retrieved_chunks)

            if not retrieved_chunks and target_module and mode != "PYQ_PRACTICE":
                from app.services.structure_detector import get_structure_detector

                norm_mod = str(get_structure_detector().normalize_module_str(target_module)) or target_module
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail={
                        "code": "MODULE_NOTES_UNAVAILABLE",
                        "message": f"No notes have been loaded for {norm_mod} of this subject yet.",
                        "subject_code": subject.code,
                        "module": norm_mod,
                    },
                )

            # 5B. Topic Grounding Validation: verify requested topic exists in academic material
            if target_topic and target_topic.strip():
                topic_substantive = self.validator._extract_substantive_tokens(target_topic)
                if topic_substantive:
                    has_topic_match = False
                    for c in retrieved_chunks:
                        c_text = (c.get("content", "") + " " + json.dumps(c.get("metadata", {}))).lower()
                        if any(t.lower() in c_text for t in topic_substantive):
                            has_topic_match = True
                            break
                    if not has_topic_match:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Requested topic '{target_topic}' could not be verified in KTU academic materials for {subject.code}.",
                        )

            # 6. Validate retrieval relevance (Hallucination Protection)
            validation = self.validator.validate(
                retrieved_chunks=retrieved_chunks,
                query=search_query,
                student_branch=branch,
                student_semester=semester,
                min_score=0.40 if mode in ("SUBJECT_PRACTICE", "MODULE_PRACTICE") else None,
            )

            if not validation.is_valid and mode != "PYQ_PRACTICE":
                logger.warning(
                    f"Exam practice generation rejected for '{search_query}'. Reason: {validation.rejection_reason}"
                )
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="I could not find sufficient KTU academic material to generate this practice session.",
                )

            accepted_chunks = validation.accepted_chunks if validation.is_valid else retrieved_chunks
            if not accepted_chunks:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Insufficient KTU academic material is available for this practice session.",
                )

        # 7. Format retrieved context with excerpt index and metadata tracking
        context_parts = []
        chunk_ids: List[str] = []
        chunk_lookup: Dict[int, Dict[str, Any]] = {}
        for i, chunk in enumerate(accepted_chunks, start=1):
            c_id = chunk.get("chunk_id") or chunk.get("id") or str(uuid.uuid4())
            content = chunk.get("content", "")
            meta = chunk.get("metadata") or {}
            doc_title = meta.get("document_title") or meta.get("title") or "KTU Material"
            mod_title = meta.get("module") or target_module or "Module"
            doc_id = meta.get("document_id")
            chunk_lookup[i] = {
                "chunk_id": str(c_id),
                "document_id": str(doc_id) if doc_id else None,
                "document_title": doc_title,
                "file_name": meta.get("file_name"),
                "module": mod_title,
                "content": content,
            }
            chunk_ids.append(str(c_id))
            context_parts.append(f"--- EXCERPT {i} (Doc: {doc_title} | Module: {mod_title}) ---\n{content}")
        retrieved_text = "\n\n".join(context_parts)

        # 8. Formulate LLM Prompt with N+4 candidate buffer
        requested_candidate_count = (
            llm_question_count + 4
        ) if mode != "PYQ_PRACTICE" else llm_question_count
        gen_tokens = min(6000, max(3500, requested_candidate_count * 280 + 800))

        sys_prompt = EXAM_PRACTICE_SYSTEM_PROMPT.format(question_count=requested_candidate_count)
        concept_focus_line = (
            f"- TARGETED CONCEPT FOCUS: Focus ALL questions specifically on the syllabus concept "
            f"'{targeted_concept.topic}' (key: '{targeted_concept.canonical_key}'). "
            f"Set each question's 'concept' field to '{targeted_concept.topic}'.\n"
            if concept_targeting == "targeted" and targeted_concept is not None
            else ""
        )
        if mode == "PYQ_PRACTICE":
            user_prompt = (
                f"You are extracting questions from a verified KTU Previous Year Question Paper.\n"
                f"SUBJECT CODE: {subject.code}\n"
                f"EXAM YEAR: {exam_year or 'KTU Exam'}\n"
                f"Extract exactly {llm_question_count} questions based strictly on the excerpts.\n"
                f"{concept_focus_line}\n"
                f"<academic_context>\n{retrieved_text}\n</academic_context>"
            )
        else:
            user_prompt = (
                f"Generate {requested_candidate_count} exam-oriented practice questions for KTU academic curriculum.\n\n"
                f"CRITICAL ACADEMIC & MODULE GROUNDING REQUIREMENTS:\n"
                f"- Selected Subject: {subject.code} - {subject.name}\n"
                f"- Selected Module: {target_module or 'All Modules'}\n"
                f"{concept_focus_line}"
                f"- All questions MUST test core engineering principles, mechanisms, protocols, architectures, algorithms, or technical problem solving.\n"
                f"- ABSOLUTELY FORBIDDEN: Do NOT ask about course codes ({subject.code}), course syllabus outlines, textbook authors/publishers, accreditation bodies (NBA/NAAC/AICTE), PO/CO frameworks, or document metadata.\n"
                f"- Do NOT use filler phrases like 'According to the material...' or 'As per standard academic guidelines...'. Test the technical concept directly.\n"
                f"- GROUNDING REQUIREMENT: Every question and its correct answer MUST be verifiable directly against technical statements in the excerpts below. Quote key technical terms from the excerpts in questions and options.\n"
                f"- CONCISENESS: Keep explanations focused (1-2 sentences) and return a raw JSON object.\n\n"
                f"<academic_context>\n{retrieved_text}\n</academic_context>"
            )

        # 9. Call LLM
        used_mock_or_provider_error = False
        try:
            raw_response, provider_used = await self.llm.generate(
                messages=[{"role": "user", "content": user_prompt}],
                system_prompt=sys_prompt,
                temperature=0.2,
                max_tokens=gen_tokens,
            )
            if str(provider_used or "").strip().lower() == "mock":
                used_mock_or_provider_error = True
            logger.info(f"Exam practice generated using LLM provider '{provider_used}'.")
        except Exception as exc:
            logger.error(f"LLM generation failed for exam practice: {exc}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to generate exam practice questions due to an LLM provider error.",
            )

        # 10. Parse and Validate LLM Output
        def _parse_llm_json(raw: str) -> Dict[str, Any]:
            cleaned = raw.strip()
            if cleaned.startswith("```json"):
                cleaned = cleaned[7:]
            elif cleaned.startswith("```"):
                cleaned = cleaned[3:]
            if cleaned.endswith("```"):
                cleaned = cleaned[:-3]
            cleaned = cleaned.strip()

            # Remove single-line JS/JSON comments
            cleaned = re.sub(r'//.*?\n', '\n', cleaned)
            # Add missing comma between adjacent objects
            cleaned = re.sub(r'\}\s*\{', '}, {', cleaned)

            # First attempt: direct loads with strict=False
            try:
                return json.loads(cleaned, strict=False)
            except Exception:
                pass

            # Fix invalid escapes (e.g. \text, \alpha, \s, etc.)
            def fix_escapes(s: str) -> str:
                return re.sub(r'\\(?!["\\/bfnrtu]|u[0-9a-fA-F]{4})', r'\\\\', s)

            escaped = fix_escapes(cleaned)
            try:
                return json.loads(escaped, strict=False)
            except Exception:
                pass

            match = re.search(r"(\{.*\})", cleaned, re.DOTALL)
            if match:
                candidate = fix_escapes(match.group(1))
                try:
                    return json.loads(candidate, strict=False)
                except Exception:
                    fixed = re.sub(r",\s*([\]}])", r"\1", candidate)
                    try:
                        return json.loads(fixed, strict=False)
                    except Exception:
                        pass

            fixed_full = re.sub(r",\s*([\]}])", r"\1", escaped)
            try:
                return json.loads(fixed_full, strict=False)
            except Exception:
                pass

            # Fallback: Extract questions array individually if outer envelope failed
            q_blocks = re.findall(r'(\{\s*"question_order"\s*:.*?\n\s*\})', cleaned, re.DOTALL)
            if q_blocks:
                reconstructed_qs = []
                for qb in q_blocks:
                    qb_esc = fix_escapes(qb)
                    try:
                        reconstructed_qs.append(json.loads(qb_esc, strict=False))
                    except Exception:
                        qb_fixed = re.sub(r",\s*([\]}])", r"\1", qb_esc)
                        try:
                            reconstructed_qs.append(json.loads(qb_fixed, strict=False))
                        except Exception:
                            pass
                if reconstructed_qs:
                    return {"title": "Exam Practice", "questions": reconstructed_qs}

            raise ValueError(f"Could not parse valid JSON from LLM response.")

        try:
            parsed_data = _parse_llm_json(raw_response)
        except Exception as err:
            logger.error(f"Failed to parse LLM JSON for exam practice: {err}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Malformed response returned from exam practice question generator.",
            )

        questions_list = parsed_data.get("questions", [])
        if not questions_list or not isinstance(questions_list, list):
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="No questions were generated for this practice session.",
            )

        def _is_structurally_valid_q(q: Any) -> bool:
            if not isinstance(q, dict):
                return False
            q_text = str(q.get("question_text") or "").strip()
            if not q_text or len(q_text) < 10:
                return False
            q_type = str(q.get("question_type") or "MCQ").strip().upper()
            if q_type not in ("MCQ", "TRUE_FALSE", "SHORT_ANSWER"):
                return False
            if q_type == "MCQ":
                opts = q.get("options")
                if not opts or not isinstance(opts, list) or len(opts) < 2:
                    return False
            c_ans = str(q.get("correct_answer") or "").strip()
            if not c_ans:
                return False
            return True

        def _normalize_q_key(text: str) -> str:
            return re.sub(r"[^a-z0-9]", "", text.lower())

        def _collect_unique_valid(
            raw_qs: List[Dict[str, Any]],
            current_valid: List[Dict[str, Any]],
            seen_keys: Set[str],
        ) -> Tuple[List[Dict[str, Any]], List[Tuple[Dict[str, Any], str]]]:
            structurally_valid = [q for q in raw_qs if _is_structurally_valid_q(q)]
            if mode == "PYQ_PRACTICE":
                filtered_valid = structurally_valid
                rejections = []
            else:
                filtered_valid, rejections = QuestionQualityGate.filter_questions(
                    questions=structurally_valid,
                    subject_code=subject.code,
                    subject_name=subject.name,
                    module=target_module,
                    retrieved_text=retrieved_text,
                )
            for q in filtered_valid:
                k = _normalize_q_key(str(q.get("question_text", "")))
                if k and k not in seen_keys:
                    seen_keys.add(k)
                    current_valid.append(q)
            return current_valid, rejections

        seen_keys: Set[str] = {
            _normalize_q_key(str(getattr(b, "stem", "") or ""))
            for b in bank_items_used
            if getattr(b, "stem", None)
        }
        valid_q_dicts: List[Dict[str, Any]] = []
        valid_q_dicts, rejected_q = _collect_unique_valid(questions_list, valid_q_dicts, seen_keys)

        # 10b. Enforce Quality Gate and Active Replenishment Loop to guarantee exact count
        if mode != "PYQ_PRACTICE" and len(valid_q_dicts) < llm_question_count:
            if rejected_q:
                logger.warning(
                    f"Question quality gate rejected {len(rejected_q)} questions for {subject.code}: "
                    f"{[r[1] for r in rejected_q]}"
                )
            retry_count = 0
            max_retries = 2
            while len(valid_q_dicts) < llm_question_count and retry_count < max_retries:
                retry_count += 1
                needed = llm_question_count - len(valid_q_dicts)
                fetch_count = max(needed + 3, 4)
                logger.info(
                    f"Regenerating {fetch_count} candidate replacement questions for {subject.code} "
                    f"(needed: {needed}, attempt {retry_count}/{max_retries})..."
                )

                rejection_feedback = "\n".join(
                    f"- Rejected question: \"{r[0].get('question_text')}\" (Reason: {r[1]})"
                    for r in rejected_q[-4:]
                )
                regen_user_prompt = (
                    f"Regenerate exactly {fetch_count} replacement exam-preparation questions for KTU academic curriculum.\n\n"
                    f"THE FOLLOWING QUESTIONS WERE REJECTED BY THE ACADEMIC QUALITY GATE (DO NOT REPEAT SIMILAR QUESTIONS):\n{rejection_feedback}\n\n"
                    f"CRITICAL REQUIREMENTS:\n"
                    f"- Do NOT generate questions about subject codes ({subject.code}), course titles, module numbers, syllabus coverage, textbook authors/titles/publishers, accreditation bodies, PO/CO mapping, or document metadata.\n"
                    f"- Questions MUST test core technical concepts, principles, algorithms, mechanisms, architectures, protocols, or comparisons explicitly explained in the academic excerpts below.\n"
                    f"- Return valid JSON matching the schema with exactly {fetch_count} questions in the 'questions' array. Return a raw JSON object.\n\n"
                    f"SUBJECT CODE: {subject.code}\n"
                    f"MODULE: {target_module or 'All Modules'}\n"
                    f"TOPIC: {target_topic or 'Comprehensive Curriculum'}\n"
                    f"{concept_focus_line}\n"
                    f"<academic_context>\n{retrieved_text}\n</academic_context>"
                )
                try:
                    regen_raw, regen_provider = await self.llm.generate(
                        messages=[{"role": "user", "content": regen_user_prompt}],
                        system_prompt=EXAM_PRACTICE_SYSTEM_PROMPT.format(question_count=fetch_count),
                        temperature=0.3,
                        max_tokens=min(6000, max(3000, fetch_count * 280 + 800)),
                    )
                    if str(regen_provider or "").strip().lower() == "mock":
                        used_mock_or_provider_error = True
                except Exception as regen_err:
                    logger.warning(f"Question regeneration attempt {retry_count} failed: {regen_err}")
                    used_mock_or_provider_error = True
                    break
                try:
                    regen_data = _parse_llm_json(regen_raw)
                    new_qs = regen_data.get("questions", [])
                    valid_q_dicts, new_rej = _collect_unique_valid(new_qs, valid_q_dicts, seen_keys)
                    rejected_q.extend(new_rej)
                except Exception as regen_err:
                    logger.warning(f"Question regeneration attempt {retry_count} failed: {regen_err}")
                    break

        if len(valid_q_dicts) < llm_question_count:
            if not valid_q_dicts:
                failure_status = (
                    status.HTTP_502_BAD_GATEWAY
                    if used_mock_or_provider_error
                    else status.HTTP_422_UNPROCESSABLE_ENTITY
                )
                raise HTTPException(
                    status_code=failure_status,
                    detail="Generated questions could not satisfy KTU academic quality standards for this topic.",
                )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Only {len(valid_q_dicts)} grounded questions could be generated from the available material.",
            )

        # Guarantee exact requested question count
        questions_list = valid_q_dicts[:llm_question_count]

        return await self._finalize_exam_practice_session(
            db=db,
            user=user,
            subject=subject,
            mode=mode,
            source_type=source_type,
            exam_year=exam_year,
            target_topic=target_topic,
            target_module=target_module,
            pyq_doc_used=pyq_doc_used,
            concept_targeting=concept_targeting,
            targeted_concept=targeted_concept,
            requested_concept=requested_concept,
            bank_items_used=bank_items_used,
            questions_list=questions_list,
            parsed_data=parsed_data,
            chunk_lookup=chunk_lookup,
            session_question_source=session_question_source,
            persist=persist,
        )

    @staticmethod
    def _resolve_bank_item_correct_answer(item: Any) -> str:
        """Resolve an authoritative answer string for deterministic QuizService grading."""
        raw_ans = str(getattr(item, "correct_answer", None) or "").strip()
        options = getattr(item, "options", None)
        if (
            getattr(item, "question_type", "").upper() == "MCQ"
            and isinstance(options, list)
            and options
            and raw_ans
            and raw_ans not in options
        ):
            letter = raw_ans.strip().rstrip(").").upper()
            if len(letter) == 1 and "A" <= letter <= "Z":
                idx = ord(letter) - ord("A")
                if 0 <= idx < len(options):
                    return str(options[idx])
        if raw_ans:
            return raw_ans
        kps = getattr(item, "key_points", None)
        if isinstance(kps, list) and kps:
            return "; ".join(str(k).strip() for k in kps if str(k).strip())
        return "See key points."

    async def _finalize_exam_practice_session(
        self,
        *,
        db: AsyncSession,
        user: User,
        subject: Subject,
        mode: str,
        source_type: str,
        exam_year: Optional[int],
        target_topic: Optional[str],
        target_module: Optional[str],
        pyq_doc_used: Optional[AcademicDocument],
        concept_targeting: str,
        targeted_concept: Optional[Concept],
        requested_concept: Optional[Concept],
        bank_items_used: List[Any],
        questions_list: List[Dict[str, Any]],
        parsed_data: Dict[str, Any],
        chunk_lookup: Dict[int, Dict[str, Any]],
        session_question_source: Optional[str],
        persist: bool,
    ) -> ExamPracticeResponse:
        # 11. Create and Persist Quiz record (reusing Quiz table)
        total_q_count = len(bank_items_used) + len(questions_list)
        session_title = parsed_data.get("title") or f"Exam Practice: {subject.code} - {mode.replace('_', ' ').title()}"
        session_desc = parsed_data.get("description") or f"KTU Exam practice session for {subject.code}."
        practice_quiz_type = "PYQ_PRACTICE" if mode == "PYQ_PRACTICE" else "EXAM_PRACTICE"

        quiz_meta: Dict[str, Any] = {
            "exam_practice": True,
            "mode": mode,
            "source_type": source_type,
            "exam_year": exam_year,
            "target_topic": target_topic,
            "target_module": target_module,
        }
        if concept_targeting != "off":
            quiz_meta["concept_targeting"] = concept_targeting
        if concept_targeting == "targeted" and targeted_concept is not None:
            quiz_meta["targeted_concept_id"] = str(targeted_concept.id)
        if session_question_source is not None:
            quiz_meta["question_source"] = session_question_source

        quiz = Quiz(
            id=uuid.uuid4(),
            user_id=user.id,
            subject_id=subject.id,
            document_id=pyq_doc_used.id if pyq_doc_used else None,
            title=session_title,
            description=session_desc,
            module=target_module,
            topic=target_topic or (f"{exam_year} PYQ" if mode == "PYQ_PRACTICE" else "Exam Practice"),
            quiz_type=practice_quiz_type,
            status="PENDING",
            question_count=total_q_count,
            estimated_minutes=max(5, total_q_count * 2),
            metadata_json=quiz_meta,
        )
        if persist:
            db.add(quiz)

        # 12. Create QuizQuestions (reviewed bank items first, then LLM-generated items)
        pts_dist = self._calculate_question_points_distribution(total_q_count, practice_quiz_type)
        valid_questions: List[QuizQuestion] = []
        order_idx = 0

        for bank_item in bank_items_used:
            order_idx += 1
            raw_type = str(getattr(bank_item, "question_type", "MCQ")).strip().upper()
            if raw_type == "MCQ":
                q_type = "MCQ"
                opts = list(bank_item.options) if getattr(bank_item, "options", None) else None
            elif raw_type == "TRUE_FALSE":
                q_type = "TRUE_FALSE"
                opts = ["True", "False"]
            else:
                q_type = "SHORT_ANSWER"
                opts = None

            c_ans = self._resolve_bank_item_correct_answer(bank_item)
            kps = list(bank_item.key_points) if getattr(bank_item, "key_points", None) else []
            expl = ("Key points: " + "; ".join(kps)) if kps else ""

            bank_concept = requested_concept or targeted_concept
            concept_name = (
                bank_concept.topic
                if bank_concept is not None
                else str(target_topic or "Academic Concept").strip()
            )
            item_marks = getattr(bank_item, "marks", None)
            possible_pts = (
                max(1, int(round(float(item_marks))))
                if item_marks is not None
                else (pts_dist[order_idx - 1] if order_idx - 1 < len(pts_dist) else 2)
            )
            citation = getattr(bank_item, "citation", None)
            citation = citation if isinstance(citation, dict) else {}
            item_source_type = "PYQ" if getattr(bank_item, "source", "") == "PYQ" else source_type
            item_exam_year = citation.get("exam_year") if citation.get("exam_year") is not None else exam_year

            q_meta: Dict[str, Any] = {
                "source_type": item_source_type,
                "exam_year": item_exam_year,
                "source_document_id": citation.get("document_id"),
                "source_chunk_id": (citation.get("chunk_ids") or [None])[0]
                if isinstance(citation.get("chunk_ids"), list)
                else None,
                "source_reference": citation.get("source_reference") or "Reviewed Question Bank",
                "concept": concept_name,
                "subject_code": subject.code,
                "module": getattr(bank_item, "module", None) or target_module,
                "possible_points": possible_pts,
                "question_source": "bank",
                "bank_item_id": str(bank_item.id),
            }
            if kps:
                q_meta["key_points"] = kps
            if bank_concept is not None:
                q_meta["targeted_concept_id"] = str(getattr(bank_item, "concept_id", None) or bank_concept.id)
                q_meta["targeted_concept_key"] = bank_concept.canonical_key
            elif getattr(bank_item, "concept_id", None) is not None:
                q_meta["targeted_concept_id"] = str(bank_item.concept_id)

            q_obj = QuizQuestion(
                id=uuid.uuid4(),
                quiz_id=quiz.id,
                question_order=order_idx,
                question_type=q_type,
                question_text=str(bank_item.stem).strip(),
                options_json=opts,
                correct_answer=c_ans,
                explanation=expl,
                source_chunk_ids=citation.get("chunk_ids") if isinstance(citation.get("chunk_ids"), list) else [],
                module=getattr(bank_item, "module", None) or target_module,
                topic=concept_name,
                metadata_json=q_meta,
            )
            valid_questions.append(q_obj)
            if persist:
                db.add(q_obj)

        for q_dict in questions_list:
            order_idx += 1
            q_type = str(q_dict.get("question_type", "MCQ")).strip().upper()
            if q_type not in ("MCQ", "TRUE_FALSE", "SHORT_ANSWER"):
                q_type = "MCQ"

            q_text = str(q_dict.get("question_text", "")).strip()
            opts = q_dict.get("options")
            if q_type == "TRUE_FALSE":
                opts = ["True", "False"]
            elif q_type == "SHORT_ANSWER":
                opts = None

            c_ans = str(q_dict.get("correct_answer", "")).strip()
            expl = str(q_dict.get("explanation", "")).strip()
            concept = (
                targeted_concept.topic
                if concept_targeting == "targeted" and targeted_concept is not None
                else str(q_dict.get("concept") or target_topic or "Academic Concept").strip()
            )
            possible_pts = pts_dist[order_idx - 1] if order_idx - 1 < len(pts_dist) else 1

            # Resolve source excerpt metadata
            src_idx = q_dict.get("source_excerpt_index")
            matched_chunk = chunk_lookup.get(src_idx) if isinstance(src_idx, int) else None
            if not matched_chunk and chunk_lookup:
                matched_chunk = list(chunk_lookup.values())[0]

            chosen_doc_id = matched_chunk.get("document_id") if matched_chunk else None
            chosen_chunk_id = matched_chunk.get("chunk_id") if matched_chunk else None
            chosen_ref = (matched_chunk.get("document_title") or matched_chunk.get("file_name")) if matched_chunk else None

            q_meta = {
                "source_type": source_type,
                "exam_year": exam_year,
                "source_document_id": chosen_doc_id,
                "source_chunk_id": chosen_chunk_id,
                "source_reference": chosen_ref,
                "concept": concept,
                "grounding_evidence": q_dict.get("grounding_evidence"),
                "subject_code": subject.code,
                "module": target_module,
                "possible_points": possible_pts,
            }
            if session_question_source is not None:
                q_meta["question_source"] = "generated"
            if concept_targeting == "targeted" and targeted_concept is not None:
                q_meta["targeted_concept_id"] = str(targeted_concept.id)
                q_meta["targeted_concept_key"] = targeted_concept.canonical_key

            q_obj = QuizQuestion(
                id=uuid.uuid4(),
                quiz_id=quiz.id,
                question_order=order_idx,
                question_type=q_type,
                question_text=q_text,
                options_json=opts,
                correct_answer=c_ans,
                explanation=expl,
                source_chunk_ids=[chosen_chunk_id] if chosen_chunk_id else [c["chunk_id"] for c in chunk_lookup.values()],
                module=target_module,
                topic=concept,
                metadata_json=q_meta,
            )
            valid_questions.append(q_obj)
            if persist:
                db.add(q_obj)

        if persist:
            if self._is_question_bank_capture_enabled():
                try:
                    from app.services.concepts import is_usable_topic, resolve_concept
                    from app.services.question_bank import capture_draft

                    for q_obj in valid_questions:
                        q_meta = q_obj.metadata_json or {}
                        if q_meta.get("question_source") == "bank":
                            continue
                        resolved_concept_id = None
                        if q_meta.get("targeted_concept_id"):
                            try:
                                resolved_concept_id = uuid.UUID(str(q_meta["targeted_concept_id"]))
                            except Exception:
                                resolved_concept_id = None
                        c_topic = q_obj.topic or q_meta.get("concept")
                        if resolved_concept_id is None and c_topic and is_usable_topic(c_topic):
                            try:
                                async with db.begin_nested():
                                    c_row = await resolve_concept(
                                        subject_id=subject.id,
                                        module=q_obj.module or target_module,
                                        topic=c_topic,
                                        db=db,
                                    )
                                    if c_row is not None:
                                        resolved_concept_id = c_row.id
                            except Exception:
                                resolved_concept_id = None
                        await capture_draft(
                            db,
                            subject_id=subject.id,
                            concept_id=resolved_concept_id,
                            question_dict={
                                "question_type": q_obj.question_type,
                                "question_text": q_obj.question_text,
                                "options": q_obj.options_json,
                                "correct_answer": q_obj.correct_answer,
                                "marks": q_meta.get("possible_points"),
                            },
                            source="LLM_DRAFT",
                            citation={
                                "document_id": q_meta.get("source_document_id"),
                                "chunk_ids": q_obj.source_chunk_ids,
                                "source_type": q_meta.get("source_type"),
                                "exam_year": q_meta.get("exam_year"),
                            },
                            module=q_obj.module or target_module,
                        )
                except Exception as cap_exc:
                    logger.warning(f"Non-blocking question bank capture failed in exam_practice: {cap_exc}")

            quiz.question_count = len(valid_questions)
            quiz.questions = valid_questions
            quiz.subject = subject
            await db.commit()
            return self._to_student_safe_practice(quiz, mode=mode)
        else:
            # In-memory test response without persisting to Supabase
            q_responses = []
            for q in valid_questions:
                meta = q.metadata_json or {}
                doc_uuid = None
                if meta.get("source_document_id"):
                    try:
                        doc_uuid = uuid.UUID(str(meta["source_document_id"]))
                    except Exception:
                        pass
                q_responses.append(
                    ExamPracticeQuestionResponse(
                        id=q.id,
                        question_order=q.question_order,
                        question_type=q.question_type,
                        question_text=q.question_text,
                        options=q.options_json,
                        subject_code=subject.code,
                        module=target_module,
                        topic=q.topic,
                        concept=meta.get("concept"),
                        source_type=meta.get("source_type", source_type),
                        source_document_id=doc_uuid,
                        source_reference=meta.get("source_reference"),
                        exam_year=meta.get("exam_year", exam_year),
                        question_source=meta.get("question_source"),
                        estimated_minutes=2,
                        possible_points=meta.get("possible_points", 2),
                    )
                )
            return ExamPracticeResponse(
                id=quiz.id,
                title=session_title,
                description=session_desc,
                subject_id=subject.id,
                subject_code=subject.code,
                module=target_module,
                topic=target_topic or "Exam Practice",
                quiz_type=practice_quiz_type,
                mode=mode,
                status="PENDING",
                question_count=len(q_responses),
                estimated_minutes=max(5, len(q_responses) * 2),
                created_at=datetime.now(timezone.utc),
                concept_targeting=concept_targeting,  # type: ignore[arg-type]
                question_source=session_question_source,  # type: ignore[arg-type]
                questions=q_responses,
            )

    async def get_exam_practice_by_id(
        self,
        practice_id: uuid.UUID,
        user_id: uuid.UUID,
        db: AsyncSession,
    ) -> ExamPracticeResponse:
        """Fetch exam practice session ensuring strict student isolation."""
        quiz = await self.quiz_service.get_quiz_by_id(practice_id, user_id, db)
        mode = "SUBJECT_PRACTICE"
        if quiz.metadata_json and isinstance(quiz.metadata_json, dict):
            mode = quiz.metadata_json.get("mode", mode)
        elif quiz.quiz_type == "PYQ_PRACTICE":
            mode = "PYQ_PRACTICE"

        return self._to_student_safe_practice(quiz, mode=mode)

    async def submit_exam_practice(
        self,
        practice_id: uuid.UUID,
        answers: List[QuizSubmitAnswerItem],
        user: User,
        db: AsyncSession,
    ) -> ExamPracticeSubmitResponse:
        """Evaluate submitted answers, record attempt, update status, and log LearningActivity."""
        # 1. Fetch practice and verify ownership
        quiz = await self.quiz_service.get_quiz_by_id(practice_id, user.id, db)
        if quiz.status == "COMPLETED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This exam practice session has already been completed.",
            )

        # 2. Delegate submission and grading to quiz_service
        attempt, results, weak_topics = await self.quiz_service.submit_quiz(
            quiz_id=practice_id,
            answers=answers,
            user=user,
            db=db,
            quiz=quiz,
        )

        mode = "SUBJECT_PRACTICE"
        if quiz.metadata_json and isinstance(quiz.metadata_json, dict):
            mode = quiz.metadata_json.get("mode", mode)
        elif quiz.quiz_type == "PYQ_PRACTICE":
            mode = "PYQ_PRACTICE"

        # 3. Format result questions with authoritative grounding metadata
        formatted_results: List[ExamPracticeQuestionResultResponse] = []
        for item in results:
            q_obj = item["question"]
            meta = q_obj.metadata_json or {}
            subj_code = quiz.subject.code if quiz.subject else None
            mod_val = q_obj.module or meta.get("module") or "Module 1"
            top_val = q_obj.topic or meta.get("topic") or quiz.topic or "Core Concept"
            doc_title = meta.get("source_document") or meta.get("source_file") or (quiz.document.title if quiz.document else "KTU Syllabus Material")
            why_matter = meta.get("why_it_matters") or f"Key conceptual topic in {subj_code or 'KTU'} {mod_val} frequently evaluated in university examinations."

            formatted_results.append(
                ExamPracticeQuestionResultResponse(
                    question_id=q_obj.id,
                    question_order=q_obj.question_order,
                    question_type=q_obj.question_type,
                    question_text=q_obj.question_text,
                    student_answer=item["student_answer"],
                    correct_answer=item["correct_answer"],
                    is_correct=item["is_correct"],
                    score=item["score"],
                    feedback=item["feedback"],
                    explanation=item["explanation"],
                    source_type=meta.get("source_type", "AI_GENERATED"),
                    exam_year=meta.get("exam_year"),
                    module=mod_val,
                    topic=top_val,
                    subject_code=subj_code,
                    source_document=doc_title,
                    why_it_matters=why_matter,
                    possible_points=meta.get("possible_points", 2),
                    earned_points=round(meta.get("possible_points", 2) * item["score"]) if item.get("score") is not None else (meta.get("possible_points", 2) if item["is_correct"] else 0),
                )
            )

        # 4. Fetch recommended next action from AdaptiveLearningService (non-blocking fallback)
        recommended_next = None
        try:
            rec_res = await self.adaptive_service.get_next_recommendation(user=user, db=db)
            if rec_res.has_recommendation and rec_res.recommendation_type:
                recommended_next = AdaptiveRecommendation(
                    subject_id=rec_res.subject_id,
                    subject_code=rec_res.subject_code,
                    topic=rec_res.topic,
                    module=rec_res.module,
                    recommendation_type=rec_res.recommendation_type,
                    priority=rec_res.priority,
                    suggested_activity=rec_res.suggested_activity,
                    reason=rec_res.reason,
                    source=rec_res.source,
                    estimated_minutes=rec_res.estimated_minutes,
                )
        except Exception as exc:
            logger.warning(f"Failed to fetch adaptive recommendation after exam practice: {exc}")

        # Extract gamification rewards calculated by quiz_service
        gam_meta = (attempt.metadata_json or {}).get("gamification") or {}

        # Invalidate cached weak topics so latest assessment evidence is immediately reflected
        progress_service.invalidate_weak_topics(user.id)

        return ExamPracticeSubmitResponse(
            attempt_id=attempt.id,
            practice_id=practice_id,
            score=attempt.score,
            total_questions=attempt.total_questions,
            correct_answers=attempt.correct_answers,
            percentage=attempt.percentage,
            results=formatted_results,
            weak_topics=weak_topics,
            recommended_next=recommended_next,
            message=f"Exam practice complete. You scored {attempt.score}/{attempt.total_questions} ({attempt.percentage}%).",
            earned_points=gam_meta.get("earned_points", 0),
            streak_bonus=gam_meta.get("streak_bonus", 0),
            new_streak=gam_meta.get("new_streak", 0),
            updated_total_points=gam_meta.get("updated_total_points", 0),
            newly_unlocked_badges=gam_meta.get("newly_unlocked_badges", []),
        )

    async def get_exam_practice_history(
        self,
        user_id: uuid.UUID,
        limit: int = 20,
        offset: int = 0,
        db: Optional[AsyncSession] = None,
    ) -> ExamPracticeHistoryResponse:
        """Retrieve paginated exam practice history belonging exclusively to the student."""
        limit = max(1, min(limit, 100))
        offset = max(0, offset)

        async def _run(session: AsyncSession) -> ExamPracticeHistoryResponse:
            base_q = select(Quiz).where(
                Quiz.user_id == user_id,
                Quiz.quiz_type.in_(["EXAM_PRACTICE", "PYQ_PRACTICE"]),
            )
            count_q = select(func.count(Quiz.id)).where(
                Quiz.user_id == user_id,
                Quiz.quiz_type.in_(["EXAM_PRACTICE", "PYQ_PRACTICE"]),
            )
            total = (await session.execute(count_q)).scalar_one()

            data_q = (
                base_q.options(
                    joinedload(Quiz.subject),
                    selectinload(Quiz.attempts),
                    noload(Quiz.document),
                    noload(Quiz.activity),
                    noload(Quiz.questions),
                )
                .order_by(Quiz.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
            quizzes = list((await session.execute(data_q)).unique().scalars().all())

            items: List[ExamPracticeHistoryItemResponse] = []
            for q in quizzes:
                score = None
                percentage = None
                if q.attempts:
                    latest_att = q.attempts[0]
                    score = latest_att.score
                    percentage = latest_att.percentage

                meta = q.metadata_json or {}
                items.append(
                    ExamPracticeHistoryItemResponse(
                        id=q.id,
                        title=q.title,
                        subject_code=q.subject.code if q.subject else None,
                        mode=meta.get("mode", "SUBJECT_PRACTICE"),
                        status=q.status,
                        question_count=q.question_count,
                        score=score,
                        percentage=percentage,
                        source_type=meta.get("source_type", "AI_GENERATED"),
                        exam_year=meta.get("exam_year"),
                        created_at=q.created_at,
                        completed_at=q.completed_at,
                    )
                )

            return ExamPracticeHistoryResponse(items=items, total=total)

        if db is not None:
            return await _run(db)
        from app.db.session import async_session_factory
        async with async_session_factory() as session:
            return await _run(session)

    def _to_student_safe_practice(self, quiz: Quiz, mode: str = "SUBJECT_PRACTICE") -> ExamPracticeResponse:
        """Strip hidden answer keys, explanations, and grading metadata from student response."""
        questions_resp = []
        for q in sorted(quiz.questions, key=lambda x: x.question_order):
            meta = q.metadata_json or {}
            doc_uuid = None
            if meta.get("source_document_id"):
                try:
                    doc_uuid = uuid.UUID(str(meta["source_document_id"]))
                except Exception:
                    pass
            questions_resp.append(
                ExamPracticeQuestionResponse(
                    id=q.id,
                    question_order=q.question_order,
                    question_type=q.question_type,
                    question_text=q.question_text,
                    options=q.options_json,
                    subject_code=quiz.subject.code if quiz.subject else None,
                    module=q.module or quiz.module,
                    topic=q.topic or quiz.topic,
                    concept=meta.get("concept") or q.topic,
                    source_type=meta.get("source_type", "AI_GENERATED"),
                    source_document_id=doc_uuid,
                    source_reference=meta.get("source_reference"),
                    exam_year=meta.get("exam_year"),
                    question_source=meta.get("question_source"),
                    estimated_minutes=2,
                    possible_points=meta.get("possible_points", 2),
                )
            )

        quiz_meta = quiz.metadata_json or {}
        raw_targeting = quiz_meta.get("concept_targeting", "off")
        ct_val = raw_targeting if raw_targeting in ("targeted", "fallback_module", "off") else "off"
        raw_q_source = quiz_meta.get("question_source")
        q_source_val = raw_q_source if raw_q_source in ("bank", "mixed", "generated") else None
        return ExamPracticeResponse(
            id=quiz.id,
            title=quiz.title,
            description=quiz.description,
            subject_id=quiz.subject_id,
            subject_code=quiz.subject.code if quiz.subject else None,
            module=quiz.module,
            topic=quiz.topic,
            quiz_type=quiz.quiz_type,
            mode=mode,
            status=quiz.status,
            question_count=quiz.question_count,
            estimated_minutes=quiz.estimated_minutes,
            created_at=quiz.created_at,
            concept_targeting=ct_val,  # type: ignore[arg-type]
            question_source=q_source_val,  # type: ignore[arg-type]
            questions=questions_resp,
        )


exam_practice_service = ExamPracticeService()


def get_exam_practice_service() -> ExamPracticeService:
    return exam_practice_service
