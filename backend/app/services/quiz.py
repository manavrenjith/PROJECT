import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings, get_settings
from app.db.models.academic_document import AcademicDocument
from app.db.models.document_chunk import DocumentChunk
from app.db.models.learning_activity import LearningActivity
from app.db.models.quiz import Quiz, QuizAnswer, QuizAttempt, QuizQuestion
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.schemas.quiz import QuizSubmitAnswerItem
from app.services.learning_activity import LearningActivityService, get_learning_activity_service
from app.services.llm import LLMService, get_llm_service
from app.services.retrieval import HybridRetrievalService, get_retrieval_service
from app.services.retrieval_validator import (
    RetrievalValidationService,
    get_retrieval_validator,
)
from app.services.progress import progress_service
from app.services.question_quality import QuestionQualityGate

logger = logging.getLogger("app.quiz.service")

QUIZ_GENERATION_SYSTEM_PROMPT = """You are an expert KTU (APJ Abdul Kalam Technological University) academic examiner and question setter for PADAM.
Your task is to generate a comprehensive, strictly curriculum-grounded Knowledge Check / Quiz for an engineering student.

STRICT GROUNDING & ACADEMIC INTEGRITY INSTRUCTIONS:
1. Retrieved KTU academic context is authoritative and exclusive.
2. Use ONLY the supplied retrieved context. Do NOT use outside knowledge or introduce concepts absent from the context.
3. Do NOT invent syllabus facts, formulas, definitions, examples, module numbers, or terminology.
4. Every single question MUST be directly answerable from the supplied context.
5. Create exactly {question_count} questions adhering to this distribution:
   - 2 MCQ (Multiple Choice Questions with 4 options each, exactly one correct)
   - 1 TRUE_FALSE (Question with options ["True", "False"])
   - 2 SHORT_ANSWER (Concise conceptual/analytical questions testing core principles)
6. For each question, provide:
   - question_order: integer (1 to {question_count})
   - question_type: 'MCQ', 'TRUE_FALSE', or 'SHORT_ANSWER'
   - question_text: clear, unambiguous question statement
   - options: list of string choices (for MCQ: 4 options; for TRUE_FALSE: ["True", "False"]; for SHORT_ANSWER: omit or null)
   - correct_answer: the exact correct choice or concise model answer
   - explanation: 1-2 sentences explaining why the answer is correct based on the context

CRITICAL QUALITY RULES - WHAT TO GENERATE VS FORBIDDEN:
- FOCUS ON REAL ACADEMIC CONCEPTS:
  Generate exam-oriented engineering questions testing:
  * Technical definitions of core concepts
  * Fundamental principles, mechanisms, and workflows
  * Algorithms, protocols, and architectural models
  * Technical comparisons (differences, trade-offs, advantages/disadvantages)
  * Real-world engineering applications and problem-solving
- STRICTLY FORBIDDEN QUESTION TYPES (DO NOT GENERATE):
  * Questions testing TEXTBOOK METADATA: Do NOT ask for textbook author names (e.g. Stuart Russell, Peter Norvig, Tanenbaum), textbook titles, editions, publishers (Pearson, McGraw-Hill), or publication years.
  * Questions testing CURRICULUM/SYLLABUS FRAMEWORK METADATA: Do NOT ask about Course Outcomes (COs), Program Outcomes (POs), PO-CO mapping, abstract outcomes, or curriculum taxonomy.
  * Questions testing ADMINISTRATIVE/ACCREDITATION METADATA: Do NOT ask about NBA, NAAC, AICTE, university/board names, semester/branch rules, credits, or faculty/college information.
  * Questions testing SYLLABUS STRUCTURE OR SEQUENCING: Do NOT ask what typically follows after Course Outcomes, what is covered in a module, module numbers themselves, or structural order of course materials.
  * Questions asking for subject codes, course numbers, or course titles (e.g. 'What is the course code for Web Programming?').
  * Questions asking which module covers a topic or what is covered in a module (e.g. 'Which module covers WebSockets?' or 'What topics are in Module 1?').
  * Questions testing mere presence in the syllabus (e.g. 'Is HTML5 included in the syllabus?').
  * Questions asking about document titles, file names, slide numbers, page numbers, or excerpt references (e.g. 'According to Slide 4...').
  * Questions using boilerplate phrasing such as 'According to the material, what is X?' or 'As per standard academic guidelines...'. Test the technical concept directly (e.g. 'Which of the following best explains...', 'How does X differ from Y?').
  * Questions testing administrative metadata (branch, semester, course credits, teaching hours).
  * Trivial placeholder options (e.g. 'Option A', 'Option B').

7. Output format: Return strictly valid JSON with no markdown formatting, no code fences, and no extra text.

JSON Schema:
{{
  "title": "Knowledge Check: <Topic Name>",
  "description": "Evaluate and reinforce your understanding of <Topic Name> from <Subject Code> <Module>.",
  "questions": [
    {{
      "question_order": 1,
      "question_type": "MCQ",
      "question_text": "...",
      "options": ["...", "...", "...", "..."],
      "correct_answer": "...",
      "explanation": "..."
    }},
    {{
      "question_order": 2,
      "question_type": "MCQ",
      "question_text": "...",
      "options": ["...", "...", "...", "..."],
      "correct_answer": "...",
      "explanation": "..."
    }},
    {{
      "question_order": 3,
      "question_type": "TRUE_FALSE",
      "question_text": "...",
      "options": ["True", "False"],
      "correct_answer": "True",
      "explanation": "..."
    }},
    {{
      "question_order": 4,
      "question_type": "SHORT_ANSWER",
      "question_text": "...",
      "correct_answer": "...",
      "explanation": "..."
    }},
    {{
      "question_order": 5,
      "question_type": "SHORT_ANSWER",
      "question_text": "...",
      "correct_answer": "...",
      "explanation": "..."
    }}
  ]
}}
"""

SHORT_ANSWER_EVALUATION_SYSTEM_PROMPT = """You are an expert KTU academic evaluator for PADAM.
Evaluate a student's submitted short answer against the expected authoritative answer and supplied KTU context.

EVALUATION RULES:
1. Base your evaluation strictly on the expected answer and supplied context.
2. Evaluate conceptual understanding: do NOT penalize harmless phrasing differences or minor grammar variations.
3. Scoring criteria:
   - 1.0 (Full credit): Student captures the core principle and key concepts accurately.
   - 0.5 - 0.7 (Partial credit): Student captures part of the principle but omits crucial context or precision.
   - 0.1 - 0.4 (Minimal credit): Student mentions a relevant term but fails to explain the concept.
   - 0.0 (No credit): Answer is incorrect, irrelevant, contradictory, or empty.
4. Set "is_correct" to true if score >= 0.6, otherwise false.
5. Provide concise, constructive feedback explaining the evaluation and list any missing points.
6. Return strictly valid JSON:
{{
  "is_correct": boolean,
  "score": float (between 0.0 and 1.0),
  "feedback": "...",
  "missing_points": ["..."]
}}
"""


class QuizService:
    """Orchestrates AI Knowledge Check generation, RAG grounding, validation, and multi-tier evaluation."""

    _retrieval_cache: Dict[Tuple[str, str, str, str, str], Tuple[float, List[Any]]] = {}

    def __init__(
        self,
        retrieval_service: Optional[HybridRetrievalService] = None,
        llm_service: Optional[LLMService] = None,
        validator_service: Optional[RetrievalValidationService] = None,
        learning_service: Optional[LearningActivityService] = None,
        settings: Optional[Settings] = None,
    ):
        self.retrieval = retrieval_service or get_retrieval_service()
        self.llm = llm_service or get_llm_service()
        self.validator = validator_service or get_retrieval_validator()
        self.learning_service = learning_service or get_learning_activity_service()
        self._custom_settings = settings is not None
        self.settings = settings or get_settings()

    def _is_question_bank_capture_enabled(self) -> bool:
        if self._custom_settings:
            return bool(self.settings.ENABLE_QUESTION_BANK_CAPTURE)
        current = get_settings()
        if current is not self.settings:
            self.settings = current
        return bool(self.settings.ENABLE_QUESTION_BANK_CAPTURE)

    async def get_today_quiz(
        self,
        user_id: uuid.UUID,
        db: AsyncSession,
    ) -> Optional[Quiz]:
        """Fetch active (PENDING or IN_PROGRESS) quiz for the student created today."""
        now = datetime.now(timezone.utc)
        start_of_day = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)

        stmt = (
            select(Quiz)
            .options(
                selectinload(Quiz.subject),
                selectinload(Quiz.questions),
            )
            .where(
                Quiz.user_id == user_id,
                Quiz.created_at >= start_of_day,
                Quiz.status.in_(["PENDING", "IN_PROGRESS"]),
            )
            .order_by(Quiz.created_at.desc())
            .limit(1)
        )
        res = await db.execute(stmt)
        return res.scalar_one_or_none()

    async def get_quiz_by_id(
        self,
        quiz_id: uuid.UUID,
        user_id: uuid.UUID,
        db: AsyncSession,
    ) -> Quiz:
        """Fetch a specific quiz ensuring strict user isolation."""
        stmt = (
            select(Quiz)
            .options(
                selectinload(Quiz.subject),
                selectinload(Quiz.questions),
                selectinload(Quiz.attempts).selectinload(QuizAttempt.answers),
            )
            .where(Quiz.id == quiz_id)
        )
        res = await db.execute(stmt)
        quiz = res.scalar_one_or_none()

        if not quiz or quiz.user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Knowledge check not found.",
            )
        return quiz

    async def get_quiz_history(
        self,
        user_id: uuid.UUID,
        limit: int = 20,
        offset: int = 0,
        db: Optional[AsyncSession] = None,
    ) -> Tuple[List[Quiz], int]:
        """Retrieve paginated quiz history belonging exclusively to the student."""
        limit = max(1, min(limit, 100))
        offset = max(0, offset)

        async def _run(session: AsyncSession) -> Tuple[List[Quiz], int]:
            count_q = select(func.count(Quiz.id)).where(Quiz.user_id == user_id)
            total = (await session.execute(count_q)).scalar_one()

            data_q = (
                select(Quiz)
                .options(
                    selectinload(Quiz.subject),
                    selectinload(Quiz.attempts),
                )
                .where(Quiz.user_id == user_id)
                .order_by(Quiz.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
            res = await session.execute(data_q)
            return list(res.scalars().all()), total

        if db is not None:
            return await _run(db)
        async with async_session_factory() as session:
            return await _run(session)

    async def _select_learning_context(
        self,
        user: User,
        db: AsyncSession,
    ) -> Optional[Dict[str, Any]]:
        """Identify candidate subject, module, topic using deterministic personalization rules."""
        # 1. Inspect recent grounded learning activities
        act_stmt = (
            select(LearningActivity)
            .options(selectinload(LearningActivity.subject))
            .where(
                LearningActivity.user_id == user.id,
                LearningActivity.subject_id.isnot(None),
                LearningActivity.topic.isnot(None),
                LearningActivity.topic != "",
            )
            .order_by(LearningActivity.created_at.desc())
            .limit(10)
        )
        res = await db.execute(act_stmt)
        recent_acts = list(res.scalars().all())

        grounded_acts = [
            a for a in recent_acts
            if a.metadata_json is None
            or (a.metadata_json.get("grounded") is not False and a.metadata_json.get("retrieval_sufficient") is not False)
        ]

        # Prioritize topics where student demonstrated weakness in a recent quiz (< 70% or weak topics recorded)
        weak_topic_act = None
        for act in grounded_acts:
            if act.activity_type == "QUIZ_COMPLETED" and act.metadata_json:
                pct = act.metadata_json.get("percentage", 100.0)
                weak_topics = act.metadata_json.get("weak_topics", [])
                if pct < self.settings.QUIZ_PASSING_PERCENTAGE or weak_topics:
                    weak_topic_act = act
                    break

        if weak_topic_act:
            subj_code = weak_topic_act.subject.code if weak_topic_act.subject else None
            return {
                "subject_id": weak_topic_act.subject_id,
                "document_id": weak_topic_act.document_id,
                "subject_code": subj_code,
                "topic": weak_topic_act.topic,
                "module": weak_topic_act.module or "Module 1",
                "source_activity_id": weak_topic_act.id,
                "reason": "weak_topic_reinforcement",
            }

        # Otherwise, inspect recent quizzes to avoid immediate duplicate quiz topics
        quizzes_stmt = (
            select(Quiz)
            .where(Quiz.user_id == user.id)
            .order_by(Quiz.created_at.desc())
            .limit(5)
        )
        recent_quizzes = list((await db.execute(quizzes_stmt)).scalars().all())
        used_topics = {q.topic.strip().lower() for q in recent_quizzes if q.topic}

        if grounded_acts:
            chosen_act = None
            for act in grounded_acts:
                if act.topic and act.topic.strip().lower() not in used_topics:
                    chosen_act = act
                    break
            if not chosen_act:
                chosen_act = grounded_acts[0]

            subj_code = chosen_act.subject.code if chosen_act.subject else None
            return {
                "subject_id": chosen_act.subject_id,
                "document_id": chosen_act.document_id,
                "subject_code": subj_code,
                "topic": chosen_act.topic,
                "module": chosen_act.module or "Module 1",
                "source_activity_id": chosen_act.id,
                "reason": "recent_grounded_activity",
            }

        # 2. First-time student fallback: available KTU documents for student's branch/semester
        branch = user.profile.branch if user.profile else "CSE"
        semester = user.profile.active_semester if user.profile else "S7"

        subj_stmt = (
            select(Subject)
            .join(AcademicDocument, Subject.id == AcademicDocument.subject_id)
            .join(DocumentChunk, AcademicDocument.id == DocumentChunk.document_id)
            .where(Subject.branch == branch, Subject.semester == semester)
            .order_by(Subject.code)
            .limit(1)
        )
        subj_res = await db.execute(subj_stmt)
        subj = subj_res.scalar_one_or_none()

        if not subj:
            fallback_subj_stmt = (
                select(Subject)
                .join(AcademicDocument, Subject.id == AcademicDocument.subject_id)
                .join(DocumentChunk, AcademicDocument.id == DocumentChunk.document_id)
                .order_by(Subject.code)
                .limit(1)
            )
            fallback_res = await db.execute(fallback_subj_stmt)
            subj = fallback_res.scalar_one_or_none()

        if not subj:
            return None

        # Fetch a sample chunk from this subject to extract module/topic
        chunk_stmt = (
            select(DocumentChunk)
            .join(AcademicDocument, DocumentChunk.document_id == AcademicDocument.id)
            .where(AcademicDocument.subject_id == subj.id)
            .order_by(DocumentChunk.chunk_index)
            .limit(1)
        )
        chunk_res = await db.execute(chunk_stmt)
        chunk = chunk_res.scalar_one_or_none()

        topic = "Core Curriculum"
        module = "Module 1"
        doc_id = None
        if chunk:
            doc_id = chunk.document_id
            if chunk.metadata_json:
                topic = str(chunk.metadata_json.get("topic") or chunk.metadata_json.get("section") or topic)
                raw_m = chunk.metadata_json.get("module")
                module = f"Module {raw_m}" if isinstance(raw_m, int) else (str(raw_m) if raw_m else module)

        return {
            "subject_id": subj.id,
            "document_id": doc_id,
            "subject_code": subj.code,
            "topic": str(topic) if topic else None,
            "module": str(module) if module else None,
            "source_activity_id": None,
            "reason": "first_time_student_syllabus",
        }

    @staticmethod
    def _parse_llm_json(raw: str) -> Optional[Dict[str, Any]]:
        """Robustly parse LLM JSON output handling escapes, markdown fences, comments, and trailing commas."""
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

        # Strip trailing commas
        fixed_commas = re.sub(r",\s*([\]}])", r"\1", escaped)
        try:
            return json.loads(fixed_commas, strict=False)
        except Exception:
            pass

        # Regex search for outer JSON object
        match = re.search(r"(\{.*\})", cleaned, re.DOTALL)
        if match:
            candidate = fix_escapes(match.group(1))
            try:
                return json.loads(candidate, strict=False)
            except Exception:
                fixed_candidate = re.sub(r",\s*([\]}])", r"\1", candidate)
                try:
                    return json.loads(fixed_candidate, strict=False)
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
                return {"title": "Knowledge Check", "description": "Knowledge check assessment", "questions": reconstructed_qs}

        return None

    def _validate_generated_quiz(
        self,
        quiz_data: Dict[str, Any],
        retrieved_text: str,
        expected_count: int,
        candidate_topic: Optional[str] = None,
        candidate_subject: Optional[str] = None,
    ) -> Tuple[bool, Optional[str]]:
        """Validate generated quiz JSON structure, field completeness, and academic grounding."""
        title = quiz_data.get("title")
        description = quiz_data.get("description")
        questions = quiz_data.get("questions")

        if not title or not isinstance(title, str) or not title.strip():
            return False, "Generated quiz missing non-empty 'title'."
        if not description or not isinstance(description, str) or not description.strip():
            return False, "Generated quiz missing non-empty 'description'."
        if not questions or not isinstance(questions, list):
            return False, "Generated quiz missing 'questions' list."
        if len(questions) < 1:
            return False, f"Generated quiz has {len(questions)} questions; expected at least 1."

        valid_types = {"MCQ", "TRUE_FALSE", "SHORT_ANSWER"}
        seen_texts: Set[str] = set()

        all_question_tokens: Set[str] = set()
        for idx, q in enumerate(questions, start=1):
            if not isinstance(q, dict):
                return False, f"Question #{idx} is not a valid JSON object."

            q_type = str(q.get("question_type", "")).strip().upper()
            if q_type not in valid_types:
                return False, f"Question #{idx} has invalid question_type: '{q_type}'."

            q_text = str(q.get("question_text", "")).strip()
            if not q_text or len(q_text) < 5:
                return False, f"Question #{idx} has empty or trivial question_text."

            # Check duplicate questions
            clean_q = re.sub(r"[^\w\s]", "", q_text.lower()).strip()
            if clean_q in seen_texts:
                return False, f"Question #{idx} duplicates an earlier question."
            seen_texts.add(clean_q)

            correct_ans = str(q.get("correct_answer", "")).strip()
            if not correct_ans:
                return False, f"Question #{idx} missing correct_answer."

            if q_type == "MCQ":
                options = q.get("options")
                if not options or not isinstance(options, list) or len(options) < 2:
                    return False, f"MCQ question #{idx} requires at least 2 options."
                clean_opts = [str(o).strip().lower() for o in options if str(o).strip()]
                if len(clean_opts) < 2:
                    return False, f"MCQ question #{idx} has invalid or empty options."
                if correct_ans.strip().lower() not in clean_opts:
                    return False, f"MCQ question #{idx} correct_answer not found among options."

            elif q_type == "TRUE_FALSE":
                options = q.get("options")
                if not options or not isinstance(options, list):
                    q["options"] = ["True", "False"]
                if correct_ans.lower() not in ("true", "false"):
                    return False, f"TRUE_FALSE question #{idx} correct_answer must be 'True' or 'False'."

            # Quality gate validation
            is_valid_q, rej_reason = QuestionQualityGate.validate_question(
                question_text=q_text,
                question_type=q_type,
                options=q.get("options"),
                correct_answer=correct_ans,
                subject_code=candidate_subject or "",
                retrieved_text=retrieved_text,
            )
            if not is_valid_q:
                return False, f"Question #{idx} failed academic quality gate: {rej_reason}"

            # Collect tokens for grounding check
            words = re.findall(r"\b[a-zA-Z0-9]{3,}\b", (q_text + " " + correct_ans).lower())
            all_question_tokens.update(words)

        # Grounding check: verify that question terminology overlaps with topic, subject, or retrieved context
        title_desc_words = set(re.findall(r"\b[a-zA-Z0-9]{3,}\b", (title + " " + description).lower()))
        combined_quiz_tokens = all_question_tokens | title_desc_words

        topic_words = set(re.findall(r"\b[a-zA-Z0-9]{3,}\b", (candidate_topic or "").lower()))
        subject_words = set(re.findall(r"\b[a-zA-Z0-9]{3,}\b", (candidate_subject or "").lower()))
        context_tokens = set(re.findall(r"\b[a-zA-Z0-9]{3,}\b", retrieved_text.lower()))
        stopwords = {"what", "which", "when", "where", "explain", "describe", "identify", "following", "given", "concept", "principle", "question", "answer", "select", "state", "list", "true", "false", "notes", "module", "from"}

        grounded = False
        if topic_words and ((topic_words - stopwords) & combined_quiz_tokens):
            grounded = True
        elif subject_words and ((subject_words - stopwords) & combined_quiz_tokens):
            grounded = True
        elif len((context_tokens - stopwords) & combined_quiz_tokens) >= 1:
            grounded = True

        if not grounded:
            return False, "Generated quiz terminology does not have sufficient overlap with retrieved KTU context."

        return True, None

    async def generate_quiz(
        self,
        user: User,
        db: AsyncSession,
    ) -> Tuple[Optional[Quiz], str, bool]:
        """Generate a personalized AI knowledge check grounded in KTU curriculum notes.

        Returns:
            Tuple[Optional[Quiz], str, bool]: (quiz_instance, message, already_existed)
        """
        # 1. Idempotency check: Return today's active quiz if already available
        existing_today = await self.get_today_quiz(user.id, db)
        if existing_today:
            logger.info(f"Student {user.id} already has active quiz for today ({existing_today.id}).")
            return existing_today, "Active knowledge check already available for today.", True

        # 2. Select learning context based on student history and academic curriculum
        context = await self._select_learning_context(user, db)
        if not context:
            logger.warning(f"No suitable KTU academic context found for student {user.id}.")
            return None, "No suitable KTU academic material available yet for quiz generation.", False

        subject_id = context.get("subject_id")
        document_id = context.get("document_id")
        subject_code = str(context.get("subject_code")) if context.get("subject_code") else None
        topic = str(context.get("topic")) if context.get("topic") is not None else None
        raw_mod = context.get("module")
        module = f"Module {raw_mod}" if isinstance(raw_mod, int) else (str(raw_mod) if raw_mod is not None else None)
        activity_id = context.get("source_activity_id")

        logger.info(
            f"Generating knowledge check for student {user.id}: Subject={subject_code}, "
            f"Topic='{topic}', Module='{module}', Reason={context.get('reason')}"
        )

        # 3. Hybrid RAG retrieval with caching
        branch = user.profile.branch if user.profile else None
        semester = user.profile.active_semester if user.profile else None
        search_query = f"{subject_code or ''} {topic or ''} {module or ''}".strip()

        cache_key = (search_query, branch or "", semester or "", subject_code or "", module or "")
        now_ts = time.time()
        cached_entry = self._retrieval_cache.get(cache_key)

        if cached_entry and (now_ts - cached_entry[0] < 300):
            retrieved_chunks = cached_entry[1]
        else:
            retrieved_chunks = await self.retrieval.search(
                query=search_query,
                branch=branch,
                semester=semester,
                subject_code=subject_code,
                exclude_document_types=self.settings.excluded_grounding_document_types,
                top_k=4,
                db_session=db,
            )
            if retrieved_chunks:
                self._retrieval_cache[cache_key] = (now_ts, retrieved_chunks)

        # 4. Strict Retrieval Relevance Validation (Phase 5.2)
        validation = self.validator.validate(
            retrieved_chunks=retrieved_chunks,
            query=search_query,
            student_branch=branch,
            student_semester=semester,
        )

        if not validation.is_valid:
            logger.warning(
                f"Retrieval validation rejected quiz generation for query '{search_query}'. "
                f"Reason: {validation.rejection_reason}. LLM generation prevented."
            )
            return None, "Suitable KTU academic content could not be verified for this topic.", False

        # Format retrieved context
        context_parts = []
        chunk_ids: List[str] = []
        for i, chunk in enumerate(retrieved_chunks, start=1):
            if isinstance(chunk, dict):
                c_id = chunk.get("chunk_id") or chunk.get("id") or str(uuid.uuid4())
                content = chunk.get("content", "")
                meta = chunk.get("metadata") or {}
                doc_title = meta.get("document_title") if isinstance(meta, dict) else getattr(meta, "document_title", "KTU Notes")
                mod_title = (meta.get("module") if isinstance(meta, dict) else getattr(meta, "module", None)) or module or "Module"
            else:
                c_id = getattr(chunk, "chunk_id", getattr(chunk, "id", str(uuid.uuid4())))
                content = getattr(chunk, "content", "")
                meta = getattr(chunk, "metadata", None)
                doc_title = getattr(meta, "document_title", "KTU Notes") if meta else "KTU Notes"
                mod_title = getattr(meta, "module", module or "Module") if meta else (module or "Module")

            chunk_ids.append(str(c_id))
            context_parts.append(
                f"--- EXCERPT {i} ({doc_title} | {mod_title}) ---\n{content}"
            )
        retrieved_text = "\n\n".join(context_parts)

        # 5. LLM Prompt Construction
        question_count = self.settings.QUIZ_DEFAULT_QUESTION_COUNT
        sys_prompt = QUIZ_GENERATION_SYSTEM_PROMPT.format(question_count=question_count)
        user_prompt = (
            f"Generate a {question_count}-question Knowledge Check for KTU academic curriculum.\n\n"
            f"SUBJECT CODE: {subject_code or 'KTU Engineering'}\n"
            f"MODULE: {module or 'Module 1'}\n"
            f"TOPIC: {topic or 'Engineering Fundamentals'}\n\n"
            f"<academic_context>\n{retrieved_text}\n</academic_context>"
        )

        # 6. Call LLM via existing abstraction
        try:
            raw_response, provider_used = await self.llm.generate(
                messages=[{"role": "user", "content": user_prompt}],
                system_prompt=sys_prompt,
                temperature=0.2,
                max_tokens=4096,
            )
            logger.info(f"Quiz generated using LLM provider '{provider_used}'.")
        except Exception as exc:
            logger.error(f"LLM generation failed for quiz: {exc}")
            return None, "Failed to generate knowledge check questions due to an LLM provider error.", False

        # 7. Parse and Validate LLM JSON Output
        quiz_data = self._parse_llm_json(raw_response)
        if not quiz_data:
            logger.error(f"Malformed JSON returned by LLM for quiz.\nRaw: {raw_response[:300]}")
            return None, "Malformed output received from knowledge check generation.", False

        is_valid, err_msg = self._validate_generated_quiz(
            quiz_data=quiz_data,
            retrieved_text=retrieved_text,
            expected_count=question_count,
            candidate_topic=topic,
            candidate_subject=subject_code,
        )
        if not is_valid:
            logger.warning(f"Generated quiz failed validation: {err_msg}. Retrying once with targeted prompt...")
            retry_prompt = (
                f"{user_prompt}\n\n"
                f"ATTENTION: Your previous attempt failed validation: {err_msg}\n"
                f"Ensure ALL questions strictly test core technical engineering concepts. "
                f"Do NOT generate questions about course codes, course titles, module numbers, syllabus listings, or document metadata."
            )
            try:
                raw_response, _ = await self.llm.generate(
                    messages=[{"role": "user", "content": retry_prompt}],
                    system_prompt=sys_prompt,
                    temperature=0.3,
                    max_tokens=4096,
                )
                retry_quiz_data = self._parse_llm_json(raw_response)
                if retry_quiz_data:
                    quiz_data = retry_quiz_data
                    is_valid, err_msg = self._validate_generated_quiz(
                        quiz_data=quiz_data,
                        retrieved_text=retrieved_text,
                        expected_count=question_count,
                        candidate_topic=topic,
                        candidate_subject=subject_code,
                    )
            except Exception as retry_exc:
                logger.error(f"Quiz retry generation failed: {retry_exc}")

        if not is_valid:
            logger.warning(f"Generated quiz failed validation after retry: {err_msg}")
            return None, f"Generated knowledge check failed validation: {err_msg}", False

        # 8. Persist Quiz and Questions in Database
        quiz = Quiz(
            user_id=user.id,
            subject_id=subject_id,
            document_id=document_id,
            title=quiz_data["title"].strip(),
            description=quiz_data["description"].strip(),
            module=module,
            topic=topic,
            status="PENDING",
            question_count=len(quiz_data["questions"]),
            estimated_minutes=self.settings.QUIZ_DEFAULT_ESTIMATED_MINUTES,
            generated_from_activity_id=activity_id,
            metadata_json={
                "provider_used": provider_used,
                "retrieved_chunk_ids": chunk_ids,
                "generation_context": context.get("reason"),
            },
            created_at=datetime.now(timezone.utc),
        )
        db.add(quiz)
        await db.flush()

        for q_dict in quiz_data["questions"]:
            question = QuizQuestion(
                quiz_id=quiz.id,
                question_order=q_dict["question_order"],
                question_type=q_dict["question_type"].strip().upper(),
                question_text=q_dict["question_text"].strip(),
                options_json=q_dict.get("options"),
                correct_answer=q_dict["correct_answer"].strip(),
                explanation=q_dict.get("explanation", "").strip() if q_dict.get("explanation") else None,
                source_chunk_ids=chunk_ids,
                module=module,
                topic=topic,
                metadata_json={"possible_points": 4},
                created_at=datetime.now(timezone.utc),
            )
            db.add(question)

        if subject_id is not None and self._is_question_bank_capture_enabled():
            try:
                from app.services.question_bank import capture_draft

                resolved_concept_id = None
                if topic:
                    try:
                        from app.services.concepts import is_usable_topic, resolve_concept

                        if is_usable_topic(topic):
                            async with db.begin_nested():
                                concept_obj = await resolve_concept(
                                    subject_id=subject_id,
                                    module=module,
                                    topic=topic,
                                    db=db,
                                )
                                if concept_obj is not None:
                                    resolved_concept_id = concept_obj.id
                    except Exception:
                        resolved_concept_id = None

                citation_payload = {
                    "document_id": str(document_id) if document_id else None,
                    "chunk_ids": chunk_ids,
                }
                for q_dict in quiz_data["questions"]:
                    await capture_draft(
                        db,
                        subject_id=subject_id,
                        concept_id=resolved_concept_id,
                        question_dict=q_dict,
                        source="LLM_DRAFT",
                        citation=citation_payload,
                        module=module,
                    )
            except Exception as cap_exc:
                logger.warning(f"Non-blocking question bank capture failed for quiz {quiz.id}: {cap_exc}")

        await db.commit()
        await db.refresh(quiz)

        # Eager load relationships for clean response
        stmt = (
            select(Quiz)
            .options(
                selectinload(Quiz.subject),
                selectinload(Quiz.questions),
            )
            .where(Quiz.id == quiz.id)
        )
        quiz = (await db.execute(stmt)).scalar_one()

        logger.info(f"Successfully created and persisted Quiz {quiz.id} with {len(quiz.questions)} questions.")
        return quiz, "Knowledge check generated successfully.", False

    async def _evaluate_short_answer(
        self,
        question: QuizQuestion,
        student_answer: str,
        context_text: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Evaluate a short answer question deterministically using authoritative keyword & concept matching."""
        if not student_answer or not student_answer.strip():
            return {
                "is_correct": False,
                "score": 0.0,
                "feedback": "No answer provided.",
                "missing_points": ["Complete answer required."],
                "evaluated_by": "DETERMINISTIC",
            }

        st_clean = student_answer.strip().lower()
        exp_clean = question.correct_answer.strip().lower()
        expl_clean = (question.explanation or "").strip().lower()

        # Extract substantive domain tokens (>= 3 chars, minus stopwords)
        st_tokens = QuestionQualityGate._extract_substantive_tokens(st_clean)
        exp_tokens = QuestionQualityGate._extract_substantive_tokens(exp_clean)
        expl_tokens = QuestionQualityGate._extract_substantive_tokens(expl_clean)

        # Include stems
        st_stems = {QuestionQualityGate._stem_token(t) for t in st_tokens} | st_tokens
        exp_stems = {QuestionQualityGate._stem_token(t) for t in exp_tokens} | exp_tokens
        expl_stems = {QuestionQualityGate._stem_token(t) for t in expl_tokens} | expl_tokens

        # Optional bank-item rubric key_points (deterministic per-point matching)
        q_meta = getattr(question, "metadata_json", None) or {}
        raw_kps = q_meta.get("key_points") if isinstance(q_meta, dict) else None
        if isinstance(raw_kps, list) and raw_kps:
            kp_hits = 0
            kp_total = 0
            missed_kps: List[str] = []
            for kp in raw_kps:
                kp_text = str(kp or "").strip()
                if not kp_text:
                    continue
                kp_total += 1
                kp_tokens = QuestionQualityGate._extract_substantive_tokens(kp_text.lower())
                if not kp_tokens:
                    if kp_text.lower() in st_clean:
                        kp_hits += 1
                    else:
                        missed_kps.append(kp_text)
                    continue
                kp_stems = {QuestionQualityGate._stem_token(t) for t in kp_tokens} | kp_tokens
                overlap = st_stems & kp_stems
                needed = min(2, len(kp_tokens))
                if len(overlap) >= needed or (len(overlap) / len(kp_tokens)) >= 0.5:
                    kp_hits += 1
                else:
                    missed_kps.append(kp_text)
            if kp_total > 0:
                kp_ratio = kp_hits / kp_total
                if kp_ratio >= 0.75:
                    return {
                        "is_correct": True,
                        "score": 1.0,
                        "feedback": f"Correct. Covered {kp_hits}/{kp_total} key points. {question.explanation or ''}".strip(),
                        "missing_points": [],
                        "evaluated_by": "DETERMINISTIC",
                    }
                elif kp_ratio >= 0.4:
                    return {
                        "is_correct": True,
                        "score": 0.7,
                        "feedback": f"Partially correct. Covered {kp_hits}/{kp_total} key points. {question.explanation or ''}".strip(),
                        "missing_points": [f"Key point: {m}" for m in missed_kps[:3]],
                        "evaluated_by": "DETERMINISTIC",
                    }
                # Otherwise fall through to full-answer overlap check before marking incorrect

        # Check overlap with expected answer tokens
        primary_overlap = st_stems & exp_stems
        primary_ratio = len(primary_overlap) / max(1, len(exp_tokens))

        # Check overlap with explanation/context tokens for additional credit
        context_overlap = st_stems & expl_stems
        context_bonus = min(0.25, (len(context_overlap) / max(1, len(expl_tokens))) * 0.25) if expl_tokens else 0.0

        total_score = min(1.0, primary_ratio + context_bonus)

        if len(primary_overlap) >= 3 or total_score >= 0.4:
            matched_terms = [t for t in sorted(primary_overlap) if len(t) > 3][:4]
            terms_str = f" ({', '.join(matched_terms)})" if matched_terms else ""
            return {
                "is_correct": True,
                "score": 1.0,
                "feedback": f"Correct. Your answer accurately identifies core concepts{terms_str}. {question.explanation or ''}".strip(),
                "missing_points": [],
                "evaluated_by": "DETERMINISTIC",
            }
        elif len(primary_overlap) >= 1 or total_score >= 0.2:
            missing = list(exp_tokens - st_tokens)[:3]
            matched_terms = [t for t in sorted(primary_overlap) if len(t) > 3][:3]
            terms_str = f" ({', '.join(matched_terms)})" if matched_terms else ""
            return {
                "is_correct": True,
                "score": 0.7,
                "feedback": f"Partially correct. You identified key terms{terms_str}, but missed complete theoretical context. {question.explanation or ''}".strip(),
                "missing_points": [f"Key concept: {m}" for m in missing] if missing else ["Further elaboration required."],
                "evaluated_by": "DETERMINISTIC",
            }
        else:
            missing = list(exp_tokens - st_tokens)[:4]
            return {
                "is_correct": False,
                "score": 0.0,
                "feedback": f"Incorrect. The authoritative answer is: {question.correct_answer}. {question.explanation or ''}".strip(),
                "missing_points": [f"Missing concept: {m}" for m in missing] if missing else ["Core answer concepts missing."],
                "evaluated_by": "DETERMINISTIC",
            }

    _staged_evaluations: Dict[Tuple[uuid.UUID, uuid.UUID, uuid.UUID], Dict[str, Any]] = {}

    async def stage_answer(
        self,
        quiz_id: uuid.UUID,
        question_id: uuid.UUID,
        answer: str,
        user_id: uuid.UUID,
        db: AsyncSession,
    ) -> Dict[str, Any]:
        """Asynchronously pre-evaluate and stage a student's answer in the background without leaking correct answers."""
        quiz = await self.get_quiz_by_id(quiz_id, user_id, db)
        if quiz.status == "COMPLETED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This knowledge check has already been completed.",
            )

        question = next((q for q in quiz.questions if q.id == question_id), None)
        if not question:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Question ID {question_id} does not belong to this knowledge check.",
            )

        st_clean = answer.strip()
        q_type = question.question_type.upper()

        if q_type == "MCQ":
            is_match = st_clean.lower() == question.correct_answer.strip().lower()
            eval_res = {
                "is_correct": is_match,
                "score": 1.0 if is_match else 0.0,
                "feedback": question.explanation if is_match else (
                    f"Incorrect. The correct answer is: {question.correct_answer}. "
                    + (question.explanation or "")
                ),
                "evaluated_by": "DETERMINISTIC",
                "staged_answer": st_clean,
            }
        elif q_type == "TRUE_FALSE":
            st_norm = "true" if "true" in st_clean.lower() else ("false" if "false" in st_clean.lower() else st_clean.lower())
            exp_norm = "true" if "true" in question.correct_answer.lower() else "false"
            is_match = st_norm == exp_norm
            eval_res = {
                "is_correct": is_match,
                "score": 1.0 if is_match else 0.0,
                "feedback": question.explanation if is_match else (
                    f"Incorrect. The correct answer is: {question.correct_answer}. "
                    + (question.explanation or "")
                ),
                "evaluated_by": "DETERMINISTIC",
                "staged_answer": st_clean,
            }
        elif q_type == "SHORT_ANSWER":
            short_res = await self._evaluate_short_answer(question, st_clean, quiz.description)
            eval_res = {
                "is_correct": short_res["is_correct"],
                "score": short_res["score"],
                "feedback": short_res["feedback"],
                "evaluated_by": short_res["evaluated_by"],
                "staged_answer": st_clean,
            }
        else:
            eval_res = {
                "is_correct": False,
                "score": 0.0,
                "feedback": "Unknown question type.",
                "evaluated_by": "DETERMINISTIC",
                "staged_answer": st_clean,
            }

        # Cache staged evaluation keyed by (quiz_id, user_id, question_id)
        self._staged_evaluations[(quiz.id, user_id, question.id)] = eval_res

        # Security rule: return confirmation without exposing correct answer or score
        return {"question_id": question_id, "status": "staged"}

    async def submit_quiz(
        self,
        quiz_id: uuid.UUID,
        answers: List[QuizSubmitAnswerItem],
        user: User,
        db: AsyncSession,
        quiz: Optional[Quiz] = None,
    ) -> Tuple[QuizAttempt, List[Dict[str, Any]], List[str]]:
        """Evaluate submitted student answers, record attempt, update status, and log LearningActivity."""
        if quiz is None:
            quiz = await self.get_quiz_by_id(quiz_id, user.id, db)

        if quiz.status == "COMPLETED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This knowledge check has already been completed.",
            )

        # Build mapping of question_id -> QuizQuestion
        question_map: Dict[uuid.UUID, QuizQuestion] = {q.id: q for q in quiz.questions}
        submission_map: Dict[uuid.UUID, str] = {}
        telemetry_map: Dict[uuid.UUID, Dict[str, Optional[int]]] = {}

        # Validate answers
        for item in answers:
            if item.question_id not in question_map:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Question ID {item.question_id} does not belong to this knowledge check.",
                )
            if item.question_id in submission_map:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Duplicate submission for question ID {item.question_id}.",
                )
            submission_map[item.question_id] = item.answer
            telemetry_map[item.question_id] = {
                "confidence": getattr(item, "confidence", None),
                "response_ms": getattr(item, "response_ms", None),
                "hints_used": getattr(item, "hints_used", None),
            }

        eval_results: List[Dict[str, Any]] = []
        weak_topics: List[str] = []
        total_score: float = 0.0
        correct_count: int = 0

        # Evaluate each question in defined order
        for question in sorted(quiz.questions, key=lambda q: q.question_order):
            st_answer = submission_map.get(question.id, "").strip()
            q_type = question.question_type.upper()

            # Check if answer was pre-evaluated in background
            staged_key = (quiz.id, user.id, question.id)
            staged = self._staged_evaluations.pop(staged_key, None)

            if staged and staged.get("staged_answer") == st_answer:
                q_score = staged["score"]
                is_corr = staged["is_correct"]
                feedback = staged["feedback"]
                eval_by = staged["evaluated_by"]
            elif q_type == "MCQ":
                # Deterministic MCQ comparison
                is_match = st_answer.lower() == question.correct_answer.strip().lower()
                q_score = 1.0 if is_match else 0.0
                is_corr = is_match
                eval_by = "DETERMINISTIC"
                feedback = question.explanation if is_match else (
                    f"Incorrect. The correct answer is: {question.correct_answer}. "
                    + (question.explanation or "")
                )

            elif q_type == "TRUE_FALSE":
                # Deterministic True/False normalization
                st_norm = "true" if "true" in st_answer.lower() else ("false" if "false" in st_answer.lower() else st_answer.lower())
                exp_norm = "true" if "true" in question.correct_answer.lower() else "false"
                is_match = st_norm == exp_norm
                q_score = 1.0 if is_match else 0.0
                is_corr = is_match
                eval_by = "DETERMINISTIC"
                feedback = question.explanation if is_match else (
                    f"Incorrect. The correct answer is: {question.correct_answer}. "
                    + (question.explanation or "")
                )

            elif q_type == "SHORT_ANSWER":
                # Short Answer evaluation
                eval_res = await self._evaluate_short_answer(question, st_answer, quiz.description)
                q_score = eval_res["score"]
                is_corr = eval_res["is_correct"]
                feedback = eval_res["feedback"]
                eval_by = eval_res["evaluated_by"]

            else:
                q_score = 0.0
                is_corr = False
                eval_by = "DETERMINISTIC"
                feedback = "Unknown question type."


            total_score += q_score
            if is_corr:
                correct_count += 1
            else:
                topic_name = question.topic or quiz.topic or "Academic Topic"
                if topic_name not in weak_topics:
                    weak_topics.append(topic_name)

            possible_pts = (question.metadata_json or {}).get("possible_points", 4)
            earned_pts = round(possible_pts * q_score)

            eval_results.append({
                "question": question,
                "student_answer": st_answer,
                "correct_answer": question.correct_answer,
                "is_correct": is_corr,
                "score": round(q_score, 2),
                "feedback": feedback,
                "explanation": question.explanation,
                "evaluated_by": eval_by,
                "possible_points": possible_pts,
                "earned_points": earned_pts,
            })

        total_questions = len(quiz.questions)
        percentage = round((total_score / total_questions) * 100.0, 1) if total_questions > 0 else 0.0

        # Create QuizAttempt with pre-generated UUID to avoid flush roundtrip
        attempt_id = uuid.uuid4()
        attempt = QuizAttempt(
            id=attempt_id,
            quiz_id=quiz.id,
            user_id=user.id,
            score=round(total_score, 2),
            total_questions=total_questions,
            correct_answers=correct_count,
            percentage=percentage,
            started_at=quiz.created_at,
            completed_at=datetime.now(timezone.utc),
            metadata_json={"weak_topics": weak_topics},
        )
        db.add(attempt)

        # Persist QuizAnswers
        for res_item in eval_results:
            q_obj = res_item["question"]
            ans = QuizAnswer(
                attempt_id=attempt_id,
                question_id=q_obj.id,
                answer_text=res_item["student_answer"],
                is_correct=res_item["is_correct"],
                score=res_item["score"],
                feedback=res_item["feedback"],
                evaluated_by=res_item["evaluated_by"],
                created_at=datetime.now(timezone.utc),
            )
            db.add(ans)

        # Mark Quiz as COMPLETED
        quiz.status = "COMPLETED"
        quiz.completed_at = datetime.now(timezone.utc)

        # Log LearningActivity (Rule 18 / Phase 6F Integration)
        try:
            is_exam = getattr(quiz, "quiz_type", "KNOWLEDGE_CHECK") in ("EXAM_PRACTICE", "PYQ_PRACTICE")
            activity_source = "EXAM_PRACTICE" if is_exam else "QUIZ"
            activity_query = f"Completed Exam Practice: {quiz.title}" if is_exam else f"Completed Knowledge Check: {quiz.title}"
            activity_meta = {
                "quiz_id": str(quiz.id),
                "quiz_type": getattr(quiz, "quiz_type", "KNOWLEDGE_CHECK"),
                "attempt_id": str(attempt.id),
                "score": round(total_score, 2),
                "percentage": percentage,
                "total_questions": total_questions,
                "correct_answers": correct_count,
                "weak_topics": weak_topics,
            }
            if is_exam:
                activity_meta["exam_practice"] = True
                activity_meta["mode"] = (quiz.metadata_json or {}).get("mode", "SUBJECT_PRACTICE")
                activity_meta["source_type"] = (quiz.metadata_json or {}).get("source_type", "AI_GENERATED")

            await self.learning_service.record_activity(
                user_id=user.id,
                activity_type="QUIZ_COMPLETED",
                subject_id=quiz.subject_id,
                document_id=quiz.document_id,
                module=quiz.module,
                topic=quiz.topic,
                query=activity_query,
                source=activity_source,
                db=db,
                metadata_json=activity_meta,
            )
        except Exception as exc:
            logger.warning(f"Failed to record QUIZ_COMPLETED activity for user {user.id}: {exc}")

        # Server-authoritative gamification rewards (Phases 4 & 5)
        try:
            from app.services.gamification import get_gamification_service
            gamification_service = get_gamification_service()
            gam_res = await gamification_service.handle_quiz_submission(
                user=user,
                quiz=quiz,
                attempt=attempt,
                db=db,
            )
            meta_copy = dict(attempt.metadata_json or {})
            meta_copy["gamification"] = gam_res.model_dump(mode="json")
            attempt.metadata_json = meta_copy
        except Exception as g_exc:
            logger.warning(f"Failed to process gamification for quiz {quiz.id}: {g_exc}")

        # Granular AnswerEvent logging (savepoint-isolated, non-blocking)
        try:
            from app.services import answer_events

            await db.flush()
            event_source = answer_events.map_quiz_type_to_source(getattr(quiz, "quiz_type", None))
            async with db.begin_nested():
                from app.services.question_bank import extract_bank_item_id

                for res_item in eval_results:
                    q_obj = res_item["question"]
                    t_meta = telemetry_map.get(q_obj.id, {})
                    raw_hints = t_meta.get("hints_used")
                    evt = await answer_events.record_answer_event(
                        user_id=user.id,
                        subject_id=quiz.subject_id,
                        concept_id=answer_events.extract_targeted_concept_id(q_obj),
                        question_id=q_obj.id,
                        bank_item_id=extract_bank_item_id(q_obj),
                        quiz_attempt_id=attempt_id,
                        source=event_source,
                        score=res_item["score"],
                        is_correct=res_item["is_correct"],
                        response_ms=t_meta.get("response_ms"),
                        hints_used=int(raw_hints) if raw_hints is not None else 0,
                        confidence=t_meta.get("confidence"),
                        grader=answer_events.map_evaluated_by_to_grader(res_item.get("evaluated_by")),
                        module=q_obj.module or quiz.module,
                        topic=q_obj.topic or quiz.topic,
                        db=db,
                    )
                    if evt is not None and self.settings.ENABLE_MASTERY_GAMIFICATION:
                        from app.services import mastery_gamification

                        await mastery_gamification.on_answer_logged(
                            db, user.id, evt, settings=self.settings
                        )
        except Exception as evt_exc:
            logger.warning(f"Failed to record answer events for quiz {quiz.id}: {evt_exc}")

        await db.commit()

        # Invalidate weak topics cache so latest practice evidence is immediately reflected
        progress_service.invalidate_weak_topics(user.id)

        logger.info(
            f"Evaluated Quiz {quiz.id} for student {user.id}: Score={total_score}/{total_questions} "
            f"({percentage}%), WeakTopics={weak_topics}"
        )
        return attempt, eval_results, weak_topics


_quiz_service: Optional[QuizService] = None


def get_quiz_service() -> QuizService:
    """Retrieve singleton QuizService instance."""
    global _quiz_service
    if _quiz_service is None:
        _quiz_service = QuizService()
    return _quiz_service
