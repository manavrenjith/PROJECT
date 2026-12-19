import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from fastapi import HTTPException, status
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.core.config import Settings, get_settings
from app.db.models.academic_document import AcademicDocument
from app.db.models.daily_task import DailyTask
from app.db.models.document_chunk import DocumentChunk
from app.db.models.learning_activity import LearningActivity
from app.db.models.quiz import Quiz, QuizAnswer, QuizAttempt, QuizQuestion
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.schemas.daily_task import (
    DailyTaskActionResponse,
    DailyTaskResponse,
    DailyTaskVerificationAnswer,
    DailyTaskVerificationResult,
)
from app.services.learning_activity import (
    LearningActivityService,
    get_learning_activity_service,
)
from app.services.llm import LLMService, get_llm_service
from app.services.question_quality import QuestionQualityGate
from app.services.quiz import QuizService, get_quiz_service
from app.services.retrieval import HybridRetrievalService, get_retrieval_service
from app.services.retrieval_validator import (
    RetrievalValidationService,
    get_retrieval_validator,
)

logger = logging.getLogger("app.daily_task")

ALLOWED_TASK_TYPES = {"REVIEW", "EXPLAIN", "RECALL", "APPLICATION"}


class DailyTaskService:
    """Service orchestrating personalized AI daily study task generation, validation, and completion."""

    def __init__(
        self,
        retrieval_service: Optional[HybridRetrievalService] = None,
        llm_service: Optional[LLMService] = None,
        validator_service: Optional[RetrievalValidationService] = None,
        learning_service: Optional[LearningActivityService] = None,
        quiz_service: Optional[Any] = None,
        settings: Optional[Settings] = None,
    ):
        self.retrieval = retrieval_service or get_retrieval_service()
        self.llm = llm_service or get_llm_service()
        self.validator = validator_service or get_retrieval_validator()
        self.learning_service = learning_service or get_learning_activity_service()
        self.quiz_service = quiz_service or get_quiz_service()
        self._custom_settings = settings is not None
        self.settings = settings or get_settings()

    def _is_question_bank_capture_enabled(self) -> bool:
        if self._custom_settings:
            return bool(self.settings.ENABLE_QUESTION_BANK_CAPTURE)
        current = get_settings()
        if current is not self.settings:
            self.settings = current
        return bool(self.settings.ENABLE_QUESTION_BANK_CAPTURE)

    def to_response(self, task: DailyTask) -> DailyTaskResponse:
        """Convert ORM model to API response schema, populating subject and verification details."""
        subject_code = task.subject.code if task.subject else None
        subject_name = task.subject.name if task.subject else None
        meta = task.metadata_json or {}
        v_req = meta.get("verification_required", True)
        v_thresh = float(meta.get("passing_threshold", self.settings.DAILY_TASK_PASSING_THRESHOLD))
        v_score = meta.get("verification_score")
        v_status = meta.get("verification_status") or ("COMPLETED" if task.status == "COMPLETED" else "ASSIGNED")
        raw_quiz_id = meta.get("verification_quiz_id")
        v_quiz_id = None
        if raw_quiz_id:
            try:
                v_quiz_id = uuid.UUID(str(raw_quiz_id))
            except (ValueError, TypeError):
                v_quiz_id = None

        return DailyTaskResponse(
            id=task.id,
            user_id=task.user_id,
            subject_id=task.subject_id,
            document_id=task.document_id,
            title=task.title,
            description=task.description,
            task_type=task.task_type,
            module=task.module,
            topic=task.topic,
            estimated_minutes=task.estimated_minutes,
            status=task.status,
            generated_from_activity_id=task.generated_from_activity_id,
            metadata_json=task.metadata_json,
            created_at=task.created_at,
            completed_at=task.completed_at,
            subject_code=subject_code,
            subject_name=subject_name,
            verification_required=v_req,
            passing_threshold=v_thresh,
            verification_score=v_score,
            verification_status=v_status,
            verification_quiz_id=v_quiz_id,
        )

    async def get_today_task(
        self,
        user_id: uuid.UUID,
        db: AsyncSession,
    ) -> Optional[DailyTask]:
        """Fetch the student's task created today (UTC day boundary)."""
        now = datetime.now(timezone.utc)
        start_of_day = datetime(now.year, now.month, now.day, 0, 0, 0, tzinfo=timezone.utc)

        stmt = (
            select(DailyTask)
            .options(joinedload(DailyTask.subject))
            .where(
                DailyTask.user_id == user_id,
                DailyTask.created_at >= start_of_day,
            )
            .order_by(DailyTask.created_at.desc())
            .limit(1)
        )
        res = await db.execute(stmt)
        return res.scalar_one_or_none()

    async def get_recent_tasks(
        self,
        user_id: uuid.UUID,
        status_filter: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
        db: Optional[AsyncSession] = None,
    ) -> Tuple[List[DailyTask], int]:
        """Retrieve paginated daily tasks belonging exclusively to the student."""
        limit = max(1, min(limit, 100))
        offset = max(0, offset)

        async def _run(session: AsyncSession) -> Tuple[List[DailyTask], int]:
            count_q = select(func.count(DailyTask.id)).where(DailyTask.user_id == user_id)
            if status_filter:
                count_q = count_q.where(DailyTask.status == status_filter.upper())
            total = (await session.execute(count_q)).scalar_one()

            data_q = (
                select(DailyTask)
                .options(selectinload(DailyTask.subject))
                .where(DailyTask.user_id == user_id)
            )
            if status_filter:
                data_q = data_q.where(DailyTask.status == status_filter.upper())
            data_q = data_q.order_by(DailyTask.created_at.desc()).limit(limit).offset(offset)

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
        """Identify candidate subject, module, topic, and source activity using AdaptiveLearningService."""
        from app.services.adaptive_learning import adaptive_learning_service

        recs_resp = await adaptive_learning_service.get_recommendations(user=user, db=db, limit=5)

        # Fetch recent daily tasks to avoid immediate duplicate topics (Rule 15 Task Diversity)
        tasks_stmt = (
            select(DailyTask)
            .where(DailyTask.user_id == user.id)
            .order_by(DailyTask.created_at.desc())
            .limit(5)
        )
        recent_tasks = list((await db.execute(tasks_stmt)).scalars().all())
        used_topics = {t.topic.strip().lower() for t in recent_tasks if t.topic}
        used_task_types = [t.task_type for t in recent_tasks]

        chosen_rec = None
        if recs_resp.items:
            # 1. If highest-priority is a weak topic, prioritize it even if practiced earlier
            for r in recs_resp.items:
                if r.recommendation_type == "REVIEW_WEAK_TOPIC":
                    chosen_rec = r
                    break
            # 2. Otherwise pick first recommendation whose topic is not recently used
            if not chosen_rec:
                for r in recs_resp.items:
                    if r.topic and r.topic.strip().lower() not in used_topics:
                        chosen_rec = r
                        break
            if not chosen_rec:
                chosen_rec = recs_resp.items[0]

        if not chosen_rec or not chosen_rec.topic or not chosen_rec.subject_code:
            return None

        # Choose diverse task type (Weak topics always receive REVIEW)
        preferred_type = "REVIEW"
        if chosen_rec.recommendation_type == "REVIEW_WEAK_TOPIC":
            preferred_type = "REVIEW"
        elif chosen_rec.suggested_activity in ["EXPLAIN", "APPLICATION", "RECALL", "REVIEW"]:
            preferred_type = chosen_rec.suggested_activity
        else:
            for t_type in ["EXPLAIN", "APPLICATION", "RECALL", "REVIEW"]:
                if t_type not in used_task_types[:2]:
                    preferred_type = t_type
                    break

        doc_id = None
        if chosen_rec.subject_id:
            doc_stmt = (
                select(AcademicDocument.id)
                .where(AcademicDocument.subject_id == chosen_rec.subject_id)
                .limit(1)
            )
            doc_id = (await db.execute(doc_stmt)).scalar_one_or_none()

        return {
            "subject_id": chosen_rec.subject_id,
            "document_id": doc_id,
            "subject_code": chosen_rec.subject_code,
            "topic": chosen_rec.topic,
            "module": chosen_rec.module or "Module 1",
            "source_activity_id": None,
            "preferred_task_type": preferred_type,
        }

    def _validate_generated_task(
        self,
        raw_text: str,
        candidate_context: Dict[str, Any],
        accepted_chunks: List[Dict[str, Any]],
    ) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        """Validate LLM output structure, types, constraints, and contextual grounding."""
        # 1. Clean markdown JSON formatting
        clean_text = raw_text.strip()
        if "```json" in clean_text:
            clean_text = clean_text.split("```json")[-1].split("```")[0].strip()
        elif "```" in clean_text:
            clean_text = clean_text.split("```")[-1].split("```")[0].strip()

        try:
            data = json.loads(clean_text)
        except json.JSONDecodeError as exc:
            return False, None, f"Malformed JSON from LLM: {exc}"

        if not isinstance(data, dict):
            return False, None, "LLM response is not a JSON object"

        # 2. Required fields validation
        title = data.get("title")
        description = data.get("description")
        task_type = str(data.get("task_type", "")).upper()
        estimated_minutes = data.get("estimated_minutes")

        if not title or not str(title).strip():
            return False, None, "Generated task title is empty"
        if not description or not str(description).strip():
            return False, None, "Generated task description is empty"

        if task_type not in ALLOWED_TASK_TYPES:
            task_type = candidate_context.get("preferred_task_type") or "REVIEW"
            data["task_type"] = task_type

        try:
            est_min = int(estimated_minutes)
            if est_min < 5 or est_min > 60:
                est_min = 10
        except (ValueError, TypeError):
            est_min = 10
        data["estimated_minutes"] = est_min

        # 3. Grounding check: ensure generated task terminology aligns with retrieved chunks
        chunk_combined_text = " ".join([c.get("content", "") for c in accepted_chunks]).lower()
        task_text = f"{title} {description} {data.get('topic', '')}".lower()

        # Extract meaningful words (length >= 4) from candidate topic and chunk
        cand_topic = str(candidate_context.get("topic", "")).lower()
        topic_words = [w for w in re.findall(r"[a-z0-9]+", cand_topic) if len(w) >= 4]

        # Verify either topic words or significant chunk terms are present in the task
        grounded = False
        if any(w in task_text for w in topic_words):
            grounded = True
        else:
            # Check for chunk term overlap
            chunk_keywords = set(re.findall(r"[a-z0-9]{4,}", chunk_combined_text))
            task_keywords = set(re.findall(r"[a-z0-9]{4,}", task_text))
            overlap = chunk_keywords.intersection(task_keywords)
            if len(overlap) >= 2:
                grounded = True

        if not grounded:
            return False, None, "Generated task lacks substantive grounding in the retrieved KTU material"

        return True, data, "Valid"

    async def generate_daily_task(
        self,
        user: User,
        db: AsyncSession,
    ) -> Tuple[Optional[DailyTask], str, bool]:
        """Generate a personalized daily study task or return today's existing active task.

        Returns:
            Tuple[Optional[DailyTask], str, bool]: (task, status_message, already_existed)
        """
        # 1. Rule 10: Allow at most one primary daily task per student per day
        today_task = await self.get_today_task(user_id=user.id, db=db)
        if today_task:
            logger.info(f"Student {user.id} already has a daily task for today (id={today_task.id})")
            return today_task, "Today's daily task is already active.", True

        # 2. Select learning context based on student learning history
        context = await self._select_learning_context(user, db)
        if not context:
            logger.warning(f"Could not determine learning context for user {user.id}")
            return None, "No suitable KTU academic materials available to generate a grounded task.", False

        topic = context["topic"]
        module = context["module"]
        subject_code = context["subject_code"]
        branch = user.profile.branch if user.profile else "CSE"
        semester = user.profile.active_semester if user.profile else "S7"

        # 3. Retrieve KTU Context via existing Hybrid Retrieval Service
        search_query = f"{subject_code or ''} {topic} {module or ''}".strip()
        logger.info(f"Retrieving KTU material for daily task: query='{search_query}'")

        retrieved_chunks = await self.retrieval.search(
            query=search_query,
            branch=branch,
            semester=semester,
            subject_code=subject_code or None,
            exclude_document_types=self.settings.excluded_grounding_document_types,
            top_k=4,
            db_session=db,
        )

        # 4. Relevance Validation Layer (Phase 5.2 Strict Grounding)
        validation = self.validator.validate(
            retrieved_chunks=retrieved_chunks,
            query=search_query,
            student_branch=branch,
            student_semester=semester,
        )

        if not validation.is_valid:
            logger.info(
                f"Retrieved context insufficient for daily task generation. "
                f"Reason: {validation.rejection_reason}"
            )
            return (
                None,
                f"Could not generate task: insufficient KTU academic material ({validation.rejection_reason}).",
                False,
            )

        # 5. Build strict task generation prompt
        system_prompt = (
            "You are an academic learning assistant for KTU (APJ Abdul Kalam Technological University) students.\n"
            "Generate exactly ONE actionable daily study task based STRICTLY and ONLY on the provided KTU academic context.\n\n"
            "Strict Rules:\n"
            "1. Use ONLY the supplied KTU academic context. Do not invent or use external knowledge.\n"
            "2. The task must be appropriate for the student's subject, module, and topic.\n"
            "3. Allowed task types: REVIEW, EXPLAIN, RECALL, APPLICATION.\n"
            "4. Output MUST be a valid JSON object with keys:\n"
            '   - "title": Short, engaging task title (e.g., "Review the Four E\'s of Safety")\n'
            '   - "description": Clear, actionable task prompt explaining what the student should study or answer\n'
            '   - "task_type": One of "REVIEW", "EXPLAIN", "RECALL", "APPLICATION"\n'
            '   - "subject_code": KTU course code (e.g., "MCN401")\n'
            '   - "module": Module name/number (e.g., "Module 1")\n'
            '   - "topic": Topic name (e.g., "Four\'s of Safety")\n'
            '   - "estimated_minutes": Suggested completion time in minutes (5 to 30)\n'
            "5. Return ONLY the raw JSON object, without markdown backticks or commentary."
        )

        context_str = "\n\n---\n\n".join([c["content"] for c in validation.accepted_chunks])
        user_prompt = (
            f"Subject: {subject_code or 'KTU Course'}\n"
            f"Module: {module or 'Module 1'}\n"
            f"Topic: {topic}\n"
            f"Preferred Task Type: {context.get('preferred_task_type', 'REVIEW')}\n\n"
            f"<academic_context>\n{context_str}\n</academic_context>\n\n"
            f"Generate a grounded study task for the student in valid JSON."
        )

        # 6. LLM Generation via existing LLMService
        raw_output, provider = await self.llm.generate(
            messages=[{"role": "user", "content": user_prompt}],
            system_prompt=system_prompt,
        )

        # 7. Validate generated task output
        is_valid, task_data, err_reason = self._validate_generated_task(
            raw_output, context, validation.accepted_chunks
        )
        if not is_valid or task_data is None:
            logger.warning(f"Task generation validation failed: {err_reason}")
            return None, f"Generated task failed validation: {err_reason}", False

        # Resolve document_id if not present in context
        resolved_doc_id = context.get("document_id")
        if not resolved_doc_id and validation.accepted_chunks:
            meta = validation.accepted_chunks[0].get("metadata", {})
            raw_id = meta.get("document_id")
            if raw_id:
                try:
                    resolved_doc_id = uuid.UUID(str(raw_id))
                except (ValueError, TypeError):
                    pass

        # 8. Store and return DailyTask
        daily_task = DailyTask(
            user_id=user.id,
            subject_id=context["subject_id"],
            document_id=resolved_doc_id,
            title=task_data["title"].strip(),
            description=task_data["description"].strip(),
            task_type=task_data["task_type"].upper(),
            module=task_data.get("module") or module,
            topic=task_data.get("topic") or topic,
            estimated_minutes=int(task_data.get("estimated_minutes", 10)),
            status="PENDING",
            generated_from_activity_id=context.get("source_activity_id"),
            metadata_json={
                "provider": provider,
                "grounded": True,
                "sources_count": len(validation.accepted_chunks),
                "top_score": validation.top_score,
                "verification_required": True,
                "passing_threshold": self.settings.DAILY_TASK_PASSING_THRESHOLD,
                "verification_status": "ASSIGNED",
                "learning_objective": task_data.get("learning_objective") or task_data["description"].strip(),
                "expected_outcome": task_data.get("expected_outcome") or "Demonstrate verified understanding of assigned concepts on verification test.",
            },
            created_at=datetime.now(timezone.utc),
        )

        db.add(daily_task)
        await db.commit()
        await db.refresh(daily_task)
        logger.info(
            f"Successfully created daily task {daily_task.id} for user {user.id} "
            f"[{daily_task.task_type}] '{daily_task.title}'"
        )

        # Dispatch real notification
        try:
            from app.services.notification import get_notification_service
            notif_svc = get_notification_service()
            await notif_svc.create_notification_if_not_exists(
                user_id=user.id,
                type="DAILY_TASK_AVAILABLE",
                title="Your daily task is ready",
                message=f"Today's KTU study task '{daily_task.title}' is ready.",
                link="/",
                reference_id=f"daily_task_{daily_task.id}",
                db=db,
            )
        except Exception as ne:
            logger.warning(f"Could not dispatch daily task notification: {ne}")

        return daily_task, "Daily task successfully generated.", False

    async def complete_task(
        self,
        task_id: uuid.UUID,
        user_id: uuid.UUID,
        db: AsyncSession,
    ) -> DailyTask:
        """Mark daily task as COMPLETED, enforcing verification requirement, and record TASK_COMPLETED LearningActivity."""
        stmt = (
            select(DailyTask)
            .options(selectinload(DailyTask.subject))
            .where(DailyTask.id == task_id, DailyTask.user_id == user_id)
        )
        task = (await db.execute(stmt)).scalar_one_or_none()

        if not task:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Daily task not found.",
            )

        meta = task.metadata_json or {}
        v_status = meta.get("verification_status")
        v_score = meta.get("verification_score", 0.0)
        is_verified = (v_status == "COMPLETED" or v_score >= self.settings.DAILY_TASK_PASSING_THRESHOLD)
        if not is_verified and meta.get("verification_required", True):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Verification test must be completed and passed (minimum 70%) to complete this daily task.",
            )

        if task.status != "COMPLETED":
            task.status = "COMPLETED"
            task.completed_at = datetime.now(timezone.utc)
            meta["verification_status"] = "COMPLETED"
            task.metadata_json = meta

            # Record LearningActivity (Phase 6A integration)
            await self.learning_service.record_activity(
                user_id=user_id,
                activity_type="TASK_COMPLETED",
                subject_id=task.subject_id,
                document_id=task.document_id,
                topic=task.topic,
                module=task.module,
                source="DAILY_TASK",
                query=f"Completed Daily Task: {task.title}",
                duration_seconds=task.estimated_minutes * 60,
                metadata_json={
                    "task_id": str(task.id),
                    "task_type": task.task_type,
                },
                db=db,
            )

            # Server-authoritative gamification (Phases 4 & 5)
            try:
                from app.services.gamification import get_gamification_service
                from app.db.models.user import User
                user_stmt = select(User).where(User.id == user_id)
                user_obj = (await db.execute(user_stmt)).scalar_one_or_none()
                if user_obj:
                    await get_gamification_service().handle_daily_task_completion(
                        user=user_obj,
                        task=task,
                        db=db,
                    )
            except Exception as g_exc:
                logger.warning(f"Failed to process gamification for daily task {task.id}: {g_exc}")

            await db.commit()
            await db.refresh(task)
            logger.info(f"Completed daily task {task_id} for user {user_id}")
            try:
                from app.services.progress import get_progress_service
                get_progress_service().invalidate_student_cache(user_id)
            except Exception:
                pass

        return task

    async def generate_verification_quiz(
        self,
        task_id: uuid.UUID,
        user: User,
        db: AsyncSession,
    ) -> Tuple[Optional[Quiz], str]:
        """Generate a grounded 5-question verification test specifically testing the daily task's academic topic."""
        stmt = (
            select(DailyTask)
            .options(selectinload(DailyTask.subject))
            .where(DailyTask.id == task_id, DailyTask.user_id == user.id)
        )
        task = (await db.execute(stmt)).scalar_one_or_none()
        if not task:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Daily task not found.",
            )

        meta = dict(task.metadata_json or {})
        existing_quiz_id = meta.get("verification_quiz_id")
        if existing_quiz_id:
            try:
                q_id = uuid.UUID(str(existing_quiz_id))
                q_stmt = (
                    select(Quiz)
                    .options(selectinload(Quiz.questions))
                    .where(Quiz.id == q_id)
                )
                existing_quiz = (await db.execute(q_stmt)).scalar_one_or_none()
                if existing_quiz and existing_quiz.status != "COMPLETED":
                    return existing_quiz, "Active verification test retrieved."
            except (ValueError, TypeError):
                pass

        # 1. RAG retrieval for task's topic, module, subject
        subject_code = task.subject.code if task.subject else ""
        branch = user.profile.branch if user.profile else "CSE"
        semester = user.profile.active_semester if user.profile else "S7"
        search_query = f"{subject_code} {task.topic or ''} {task.module or ''} {task.title}".strip()

        excluded_doc_types = self.settings.excluded_grounding_document_types
        retrieved_chunks = await self.retrieval.search(
            query=search_query,
            branch=branch,
            semester=semester,
            subject_code=subject_code or None,
            exclude_document_types=excluded_doc_types,
            top_k=4,
            db_session=db,
        )

        validation = self.validator.validate(
            retrieved_chunks=retrieved_chunks,
            query=search_query,
            student_branch=branch,
            student_semester=semester,
        )

        accepted_chunks = validation.accepted_chunks if validation.is_valid else [
            c if isinstance(c, dict) else {"content": getattr(c, "content", ""), "chunk_id": str(getattr(c, "id", ""))}
            for c in retrieved_chunks
        ]

        if not accepted_chunks and task.document_id:
            chunk_stmt = (
                select(DocumentChunk)
                .join(AcademicDocument, DocumentChunk.document_id == AcademicDocument.id)
                .where(DocumentChunk.document_id == task.document_id)
            )
            if excluded_doc_types:
                chunk_stmt = chunk_stmt.where(
                    func.lower(AcademicDocument.document_type).notin_(excluded_doc_types)
                )
            chunk_stmt = chunk_stmt.limit(4)
            chunks_rows = (await db.execute(chunk_stmt)).scalars().all()
            accepted_chunks = [
                {"content": c.content, "chunk_id": str(c.id)}
                for c in chunks_rows
            ]

        if not accepted_chunks:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unable to find grounded KTU academic material to generate verification test.",
            )

        context_text = "\n\n---\n\n".join([c.get("content", "") for c in accepted_chunks])
        chunk_ids = [str(c.get("chunk_id", "")) for c in accepted_chunks if c.get("chunk_id")]

        q_count = self.settings.DAILY_TASK_VERIFICATION_QUESTION_COUNT
        sys_prompt = f"""You are an expert KTU engineering academic examiner.
Generate exactly {q_count} verification questions to verify if the student learned the assigned daily task material.
Strict Grounding Rules:
1. Ground questions strictly and exclusively in the provided KTU academic context.
2. Question distribution:
   - 3 MCQ (Multiple choice, 4 options each, exactly one correct)
   - 1 TRUE_FALSE (Options ["True", "False"])
   - 1 SHORT_ANSWER (Concise conceptual question)
3. FORBIDDEN QUESTION TYPES (DO NOT GENERATE):
   - Do NOT ask questions about subject codes, module numbers, slide numbers, document titles, or syllabus credits.
   - Test core engineering definitions, mechanisms, principles, trade-offs, and applications.
4. Output strictly valid JSON matching schema:
{{
  "title": "Verification: {task.title}",
  "description": "Daily Task verification quiz for {task.topic or 'Assigned Topic'}",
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
      "question_type": "MCQ",
      "question_text": "...",
      "options": ["...", "...", "...", "..."],
      "correct_answer": "...",
      "explanation": "..."
    }},
    {{
      "question_order": 4,
      "question_type": "TRUE_FALSE",
      "question_text": "...",
      "options": ["True", "False"],
      "correct_answer": "True",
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
        user_prompt = f"""SUBJECT: {subject_code}
MODULE: {task.module or 'Module 1'}
TOPIC: {task.topic}
TASK OBJECTIVE: {task.description}

<academic_context>
{context_text}
</academic_context>
"""
        raw_output, provider = await self.llm.generate(
            messages=[{"role": "user", "content": user_prompt}],
            system_prompt=sys_prompt,
            temperature=0.2,
        )

        clean_text = raw_output.strip()
        if "```json" in clean_text:
            clean_text = clean_text.split("```json")[-1].split("```")[0].strip()
        elif "```" in clean_text:
            clean_text = clean_text.split("```")[-1].split("```")[0].strip()

        try:
            quiz_data = json.loads(clean_text)
        except Exception as e:
            logger.error(f"Failed to parse LLM JSON for verification quiz: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Verification quiz generation produced invalid format.",
            )

        questions = quiz_data.get("questions", [])
        if not questions:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="No questions generated for verification quiz.",
            )

        valid_questions = []
        for idx, q_dict in enumerate(questions, start=1):
            q_type = str(q_dict.get("question_type", "MCQ")).upper()
            q_text = str(q_dict.get("question_text", "")).strip()
            c_ans = str(q_dict.get("correct_answer", "")).strip()
            options = q_dict.get("options")
            is_valid, _ = QuestionQualityGate.validate_question(
                question_text=q_text,
                question_type=q_type,
                options=options,
                correct_answer=c_ans,
                subject_code=subject_code,
                retrieved_text=context_text,
            )
            valid_questions.append({
                "question_order": idx,
                "question_type": q_type,
                "question_text": q_text,
                "options": options if q_type in ("MCQ", "TRUE_FALSE") else None,
                "correct_answer": c_ans,
                "explanation": str(q_dict.get("explanation", "")).strip(),
            })

        quiz = Quiz(
            user_id=user.id,
            subject_id=task.subject_id,
            document_id=task.document_id,
            title=f"Verification Test: {task.title}",
            description=f"Verification test for daily task: {task.title}",
            module=task.module,
            topic=task.topic,
            quiz_type="DAILY_TASK_VERIFICATION",
            status="PENDING",
            question_count=len(valid_questions),
            estimated_minutes=10,
            metadata_json={
                "daily_task_id": str(task.id),
                "provider": provider,
                "chunk_ids": chunk_ids,
            },
            created_at=datetime.now(timezone.utc),
        )
        db.add(quiz)
        await db.flush()

        for q_item in valid_questions:
            q_row = QuizQuestion(
                quiz_id=quiz.id,
                question_order=q_item["question_order"],
                question_type=q_item["question_type"],
                question_text=q_item["question_text"],
                options_json=q_item["options"],
                correct_answer=q_item["correct_answer"],
                explanation=q_item["explanation"],
                module=task.module,
                topic=task.topic,
                source_chunk_ids=chunk_ids,
                created_at=datetime.now(timezone.utc),
            )
            db.add(q_row)

        meta["verification_quiz_id"] = str(quiz.id)
        meta["verification_status"] = "VERIFICATION_REQUIRED"
        meta["verification_required"] = True
        meta["passing_threshold"] = self.settings.DAILY_TASK_PASSING_THRESHOLD
        task.metadata_json = meta
        if task.subject_id is not None and self._is_question_bank_capture_enabled():
            try:
                from app.services.concepts import is_usable_topic, resolve_concept
                from app.services.question_bank import capture_draft

                resolved_concept_id = None
                if task.topic and is_usable_topic(task.topic):
                    try:
                        async with db.begin_nested():
                            c_row = await resolve_concept(
                                subject_id=task.subject_id,
                                module=task.module,
                                topic=task.topic,
                                db=db,
                            )
                            if c_row is not None:
                                resolved_concept_id = c_row.id
                    except Exception:
                        resolved_concept_id = None

                cit = {
                    "document_id": str(task.document_id) if task.document_id else None,
                    "chunk_ids": chunk_ids,
                }
                for q_item in valid_questions:
                    await capture_draft(
                        db,
                        subject_id=task.subject_id,
                        concept_id=resolved_concept_id,
                        question_dict=q_item,
                        source="LLM_DRAFT",
                        citation=cit,
                        module=task.module,
                    )
            except Exception as cap_exc:
                logger.warning(f"Non-blocking question bank capture failed for task {task.id}: {cap_exc}")

        await db.commit()

        stmt_reload = (
            select(Quiz)
            .options(selectinload(Quiz.questions))
            .where(Quiz.id == quiz.id)
        )
        loaded_quiz = (await db.execute(stmt_reload)).scalar_one()
        return loaded_quiz, "Verification test successfully generated."

    async def submit_verification_quiz(
        self,
        task_id: uuid.UUID,
        answers: List[DailyTaskVerificationAnswer],
        user: User,
        db: AsyncSession,
    ) -> DailyTaskVerificationResult:
        """Evaluate submitted answers for daily task verification test, calculate score, and conditionally mark complete."""
        stmt = (
            select(DailyTask)
            .options(selectinload(DailyTask.subject))
            .where(DailyTask.id == task_id, DailyTask.user_id == user.id)
        )
        task = (await db.execute(stmt)).scalar_one_or_none()
        if not task:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Daily task not found.",
            )

        meta = dict(task.metadata_json or {})
        quiz_id_str = meta.get("verification_quiz_id")
        if not quiz_id_str:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Verification quiz not found for this task. Please generate verification quiz first.",
            )

        quiz_id = uuid.UUID(str(quiz_id_str))
        q_stmt = (
            select(Quiz)
            .options(selectinload(Quiz.questions))
            .where(Quiz.id == quiz_id)
        )
        quiz = (await db.execute(q_stmt)).scalar_one_or_none()
        if not quiz:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Verification quiz not found.",
            )

        question_map: Dict[uuid.UUID, QuizQuestion] = {q.id: q for q in quiz.questions}
        submission_map: Dict[uuid.UUID, str] = {}
        telemetry_map: Dict[uuid.UUID, Dict[str, Optional[int]]] = {}
        for ans_item in answers:
            if ans_item.question_id in question_map:
                submission_map[ans_item.question_id] = ans_item.answer
                telemetry_map[ans_item.question_id] = {
                    "confidence": getattr(ans_item, "confidence", None),
                    "response_ms": getattr(ans_item, "response_ms", None),
                    "hints_used": getattr(ans_item, "hints_used", None),
                }

        eval_results: List[Dict[str, Any]] = []
        eval_by_map: Dict[str, str] = {}
        weak_concepts: List[str] = []
        total_score = 0.0
        correct_count = 0

        for q in sorted(quiz.questions, key=lambda x: x.question_order):
            st_ans = submission_map.get(q.id, "").strip()
            q_type = q.question_type.upper()

            staged_key = (quiz.id, user.id, q.id)
            staged = self.quiz_service._staged_evaluations.pop(staged_key, None)

            if staged and staged.get("staged_answer") == st_ans:
                q_score = staged["score"]
                is_corr = staged["is_correct"]
                feedback = staged["feedback"]
                eval_by = staged["evaluated_by"]
            elif q_type == "MCQ":
                is_match = (st_ans.lower() == q.correct_answer.strip().lower())
                q_score = 1.0 if is_match else 0.0
                is_corr = is_match
                feedback = q.explanation if is_match else f"Incorrect. Expected: {q.correct_answer}. {q.explanation or ''}".strip()
                eval_by = "DETERMINISTIC"

            elif q_type == "TRUE_FALSE":
                st_norm = "true" if "true" in st_ans.lower() else ("false" if "false" in st_ans.lower() else st_ans.lower())
                exp_norm = "true" if "true" in q.correct_answer.lower() else "false"
                is_match = (st_norm == exp_norm)
                q_score = 1.0 if is_match else 0.0
                is_corr = is_match
                feedback = q.explanation if is_match else f"Incorrect. Expected: {q.correct_answer}. {q.explanation or ''}".strip()
                eval_by = "DETERMINISTIC"

            elif q_type == "SHORT_ANSWER":
                short_eval = await self.quiz_service._evaluate_short_answer(q, st_ans, quiz.description)
                q_score = short_eval["score"]
                is_corr = short_eval["is_correct"]
                feedback = short_eval["feedback"]
                eval_by = short_eval["evaluated_by"]

            else:
                q_score = 0.0
                is_corr = False
                feedback = "Unknown question type"
                eval_by = "DETERMINISTIC"

            total_score += q_score
            if is_corr:
                correct_count += 1
            else:
                concept = q.topic or task.topic or "Task Concept"
                if concept not in weak_concepts:
                    weak_concepts.append(concept)

            eval_by_map[str(q.id)] = eval_by
            eval_results.append({
                "question_id": str(q.id),
                "question_order": q.question_order,
                "question_type": q.question_type,
                "question_text": q.question_text,
                "student_answer": st_ans,
                "correct_answer": q.correct_answer,
                "is_correct": is_corr,
                "score": round(q_score, 2),
                "feedback": feedback,
                "explanation": q.explanation,
            })

        total_questions = len(quiz.questions)
        percentage = round((total_score / total_questions) * 100.0, 1) if total_questions > 0 else 0.0
        passing_threshold = float(meta.get("passing_threshold", self.settings.DAILY_TASK_PASSING_THRESHOLD))
        passed = (percentage >= passing_threshold)

        # Record QuizAttempt
        attempt = QuizAttempt(
            quiz_id=quiz.id,
            user_id=user.id,
            score=round(total_score, 2),
            total_questions=total_questions,
            correct_answers=correct_count,
            percentage=percentage,
            started_at=quiz.created_at,
            completed_at=datetime.now(timezone.utc),
            metadata_json={"daily_task_id": str(task.id), "passed": passed, "weak_concepts": weak_concepts},
        )
        db.add(attempt)
        await db.flush()

        for res_item in eval_results:
            q_id_uuid = uuid.UUID(res_item["question_id"])
            ans_row = QuizAnswer(
                attempt_id=attempt.id,
                question_id=q_id_uuid,
                answer_text=res_item["student_answer"],
                is_correct=res_item["is_correct"],
                score=res_item["score"],
                feedback=res_item["feedback"],
                evaluated_by="DETERMINISTIC",
                created_at=datetime.now(timezone.utc),
            )
            db.add(ans_row)

        earned_points = 0
        gamification_res = None

        if passed:
            quiz.status = "COMPLETED"
            quiz.completed_at = datetime.now(timezone.utc)

            task.status = "COMPLETED"
            task.completed_at = datetime.now(timezone.utc)
            meta["verification_status"] = "COMPLETED"
            meta["verification_score"] = percentage
            task.metadata_json = meta

            # Gamification points (+15)
            try:
                from app.services.gamification import get_gamification_service
                gam_svc = get_gamification_service()
                gam_res = await gam_svc.handle_daily_task_completion(
                    user=user,
                    task=task,
                    db=db,
                )
                earned_points = gam_res.earned_points
                gamification_res = gam_res.model_dump(mode="json")
            except Exception as g_err:
                logger.warning(f"Failed to award daily task gamification: {g_err}")

            # Record LearningActivity
            try:
                await self.learning_service.record_activity(
                    user_id=user.id,
                    activity_type="TASK_COMPLETED",
                    subject_id=task.subject_id,
                    document_id=task.document_id,
                    topic=task.topic,
                    module=task.module,
                    source="DAILY_TASK",
                    query=f"Verified & Completed Daily Task: {task.title}",
                    duration_seconds=task.estimated_minutes * 60,
                    metadata_json={
                        "task_id": str(task.id),
                        "verification_score": percentage,
                        "passed": True,
                    },
                    db=db,
                )
                await self.learning_service.record_activity(
                    user_id=user.id,
                    activity_type="QUIZ_COMPLETED",
                    subject_id=task.subject_id,
                    document_id=task.document_id,
                    topic=task.topic,
                    module=task.module,
                    source="DAILY_TASK_VERIFICATION",
                    query=f"Completed Daily Task Verification: {task.title}",
                    metadata_json={
                        "quiz_id": str(quiz.id),
                        "task_id": str(task.id),
                        "score": round(total_score, 2),
                        "percentage": percentage,
                    },
                    db=db,
                )
            except Exception as act_err:
                logger.warning(f"Failed to record learning activities: {act_err}")

            msg = f"Task completed successfully! Score: {percentage}% (Required: {int(passing_threshold)}%)."
        else:
            meta["verification_status"] = "NEEDS_REVIEW"
            meta["verification_score"] = percentage
            task.metadata_json = meta
            msg = f"Verification test score {percentage}% is below the required {int(passing_threshold)}%. Review the topic and retry."

        # Granular AnswerEvent logging (savepoint-isolated, non-blocking)
        try:
            from app.services import answer_events

            await db.flush()
            event_subject_id = quiz.subject_id or task.subject_id
            async with db.begin_nested():
                from app.services.question_bank import extract_bank_item_id

                for res_item in eval_results:
                    q_id_str = res_item["question_id"]
                    q_uuid = uuid.UUID(q_id_str)
                    q_obj = question_map.get(q_uuid)
                    t_meta = telemetry_map.get(q_uuid, {})
                    raw_hints = t_meta.get("hints_used")
                    evt = await answer_events.record_answer_event(
                        user_id=user.id,
                        subject_id=event_subject_id,
                        question_id=q_uuid,
                        bank_item_id=extract_bank_item_id(q_obj),
                        quiz_attempt_id=attempt.id,
                        source="DAILY_TASK",
                        score=res_item["score"],
                        is_correct=res_item["is_correct"],
                        response_ms=t_meta.get("response_ms"),
                        hints_used=int(raw_hints) if raw_hints is not None else 0,
                        confidence=t_meta.get("confidence"),
                        grader=answer_events.map_evaluated_by_to_grader(
                            eval_by_map.get(q_id_str, "DETERMINISTIC")
                        ),
                        module=(q_obj.module if q_obj else None) or quiz.module or task.module,
                        topic=(q_obj.topic if q_obj else None) or quiz.topic or task.topic,
                        db=db,
                    )
                    if evt is not None and self.settings.ENABLE_MASTERY_GAMIFICATION:
                        from app.services import mastery_gamification

                        await mastery_gamification.on_answer_logged(
                            db, user.id, evt, settings=self.settings
                        )
        except Exception as evt_exc:
            logger.warning(f"Failed to record answer events for daily task {task.id}: {evt_exc}")

        await db.commit()
        await db.refresh(task)
        try:
            from app.services.progress import get_progress_service
            get_progress_service().invalidate_student_cache(user.id)
        except Exception:
            pass

        return DailyTaskVerificationResult(
            task=self.to_response(task),
            passed=passed,
            score=round(total_score, 2),
            total_questions=total_questions,
            percentage=percentage,
            passing_threshold=passing_threshold,
            results=eval_results,
            weak_concepts=weak_concepts,
            earned_points=earned_points,
            message=msg,
            gamification=gamification_res,
        )

    async def skip_task(
        self,
        task_id: uuid.UUID,
        user_id: uuid.UUID,
        db: AsyncSession,
    ) -> DailyTask:
        """Mark daily task as SKIPPED without awarding completion progress."""
        stmt = (
            select(DailyTask)
            .options(selectinload(DailyTask.subject))
            .where(DailyTask.id == task_id, DailyTask.user_id == user_id)
        )
        task = (await db.execute(stmt)).scalar_one_or_none()

        if not task:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Daily task not found.",
            )

        task.status = "SKIPPED"
        await db.commit()
        await db.refresh(task)
        logger.info(f"Skipped daily task {task_id} for user {user_id}")

        return task


_daily_task_service: Optional[DailyTaskService] = None


def get_daily_task_service() -> DailyTaskService:
    """Retrieve singleton DailyTaskService instance."""
    global _daily_task_service
    if _daily_task_service is None:
        _daily_task_service = DailyTaskService()
    return _daily_task_service
