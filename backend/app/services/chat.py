import json
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple
from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.academic_document import AcademicDocument
from app.db.models.chat_message import ChatMessage
from app.db.models.chat_session import ChatSession
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.schemas.chat import ChatRequest, ChatSource
from app.services.learning_activity import (
    LearningActivityService,
    get_learning_activity_service,
)
from app.services.llm import LLMService, get_llm_service
from app.services.prompt_builder import (
    GROUNDED_UNAVAILABLE_RESPONSE,
    build_chat_prompt_messages,
    clean_academic_response,
    resolve_retrieval_query,
)
from app.services.rag_evaluation import (
    RAGEvaluationService,
    get_rag_evaluation_service,
)
from app.services.retrieval import HybridRetrievalService, get_retrieval_service
from app.services.retrieval_validator import (
    RetrievalValidationService,
    get_retrieval_validator,
)

logger = logging.getLogger("app.chat")

# User-scoped in-memory cache: user_id -> (timestamp, List[ChatSession])
_user_sessions_cache: Dict[str, Tuple[float, List[ChatSession]]] = {}


def invalidate_user_sessions_cache(user_id: uuid.UUID) -> None:
    """Clear cached chat sessions for a specific user."""
    _user_sessions_cache.pop(str(user_id), None)


class ChatService:
    """Orchestrates RAG chat conversations, history management, and LLM generation."""

    def __init__(
        self,
        retrieval_service: Optional[HybridRetrievalService] = None,
        llm_service: Optional[LLMService] = None,
        validator_service: Optional[RetrievalValidationService] = None,
        learning_service: Optional[LearningActivityService] = None,
        rag_evaluation_service: Optional[RAGEvaluationService] = None,
    ):
        self.retrieval = retrieval_service or get_retrieval_service()
        self.llm = llm_service or get_llm_service()
        self.validator = validator_service or get_retrieval_validator()
        self.learning_service = learning_service or get_learning_activity_service()
        self.rag_eval = rag_evaluation_service or get_rag_evaluation_service()

    async def get_or_create_session(
        self,
        session_id_str: Optional[str],
        user: User,
        db: AsyncSession,
        title_seed: Optional[str] = None,
    ) -> ChatSession:
        """Fetch existing session ensuring user isolation, or create a new session."""
        if session_id_str and session_id_str.strip():
            try:
                session_uuid = uuid.UUID(session_id_str.strip())
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid session_id format; must be a valid UUID.",
                )

            query = (
                select(ChatSession)
                .where(ChatSession.id == session_uuid)
                .options(selectinload(ChatSession.messages))
            )
            res = await db.execute(query)
            session = res.scalar_one_or_none()

            if not session:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Chat session not found.",
                )
            if session.user_id != user.id:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Chat session not found.",
                )
            return session

        # Generate new session
        title = (title_seed or "New Chat").strip()
        if len(title) > 50:
            title = title[:47] + "..."

        new_session = ChatSession(
            user_id=user.id,
            title=title,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        new_session.messages = []
        db.add(new_session)
        await db.commit()
        invalidate_user_sessions_cache(user.id)
        return new_session

    async def get_user_sessions(
        self,
        user_id: uuid.UUID,
        db: AsyncSession,
        limit: int = 50,
    ) -> List[ChatSession]:
        """Retrieve previous chat sessions belonging to a specific student with fast cache."""
        user_key = str(user_id)
        now = time.time()
        if user_key in _user_sessions_cache:
            cache_ts, cached_sessions = _user_sessions_cache[user_key]
            if (now - cache_ts) < 60.0:
                return cached_sessions

        query = (
            select(ChatSession)
            .where(ChatSession.user_id == user_id)
            .order_by(ChatSession.updated_at.desc())
            .limit(limit)
        )
        res = await db.execute(query)
        sessions = list(res.scalars().all())
        _user_sessions_cache[user_key] = (now, sessions)
        return sessions

    async def get_session_detail(
        self,
        session_id: uuid.UUID,
        user_id: uuid.UUID,
        db: AsyncSession,
    ) -> ChatSession:
        """Fetch full conversation history for a session ensuring user isolation."""
        query = (
            select(ChatSession)
            .where(ChatSession.id == session_id)
            .options(selectinload(ChatSession.messages))
        )
        res = await db.execute(query)
        session = res.scalar_one_or_none()

        if not session or session.user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chat session not found.",
            )
        return session

    async def delete_session(
        self,
        session_id: uuid.UUID,
        user_id: uuid.UUID,
        db: AsyncSession,
    ) -> None:
        """Delete a chat session and all its messages, enforcing user ownership."""
        query = select(ChatSession).where(
            ChatSession.id == session_id,
            ChatSession.user_id == user_id,
        )
        res = await db.execute(query)
        session = res.scalar_one_or_none()

        if not session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chat session not found.",
            )

        await db.delete(session)
        await db.commit()
        invalidate_user_sessions_cache(user_id)
        logger.info(f"Deleted chat session {session_id} for user {user_id}")

    def _extract_sources(self, retrieved_chunks: List[Dict[str, Any]]) -> List[ChatSource]:
        """Convert retrieved academic chunks into client-friendly source references."""
        sources: List[ChatSource] = []
        for item in retrieved_chunks:
            meta = item.get("metadata", {})
            title = meta.get("subject_code") or meta.get("subject") or meta.get("title") or "KTU Academic Material"
            mod = meta.get("module")
            topic = meta.get("topic")
            page = meta.get("page_number")
            slide = meta.get("slide_number")
            source_type = meta.get("source_type")
            score = item.get("score")
            sources.append(
                ChatSource(
                    title=str(title),
                    module=str(mod) if mod else None,
                    topic=str(topic) if topic else None,
                    page=int(page) if page is not None else None,
                    slide=int(slide) if slide is not None else None,
                    source_type=str(source_type) if source_type else None,
                    score=float(score) if score is not None else None,
                )
            )
        return sources

    async def _resolve_chunk_academic_context(
        self,
        accepted_chunks: List[Dict[str, Any]],
        db: AsyncSession,
    ) -> Tuple[Optional[uuid.UUID], Optional[uuid.UUID], Optional[str], Optional[str], Optional[str]]:
        """Extract subject_id, document_id, topic, module, and subject_code from accepted chunks.

        Follows preference hierarchy:
        retrieved chunk metadata -> subject_code / subject -> module -> document_id -> topic.
        Never guesses subject from user question.
        """
        if not accepted_chunks:
            return None, None, None, None, None

        top_chunk = accepted_chunks[0]
        meta = top_chunk.get("metadata", {})

        doc_id_val: Optional[uuid.UUID] = None
        raw_doc_id = meta.get("document_id")
        if raw_doc_id:
            try:
                doc_id_val = uuid.UUID(str(raw_doc_id))
            except (ValueError, TypeError):
                doc_id_val = None

        subject_code = meta.get("subject_code")
        raw_subj = meta.get("subject")
        if not subject_code and raw_subj:
            subject_code = str(raw_subj).split(" ")[0].strip()

        subject_id_val: Optional[uuid.UUID] = None
        # 1. Resolve subject_id via document foreign key
        if doc_id_val:
            doc_stmt = select(AcademicDocument.subject_id).where(AcademicDocument.id == doc_id_val)
            doc_res = await db.execute(doc_stmt)
            subject_id_val = doc_res.scalar_one_or_none()

        # 2. Resolve subject_id via subject_code lookup
        if not subject_id_val and subject_code:
            clean_code = str(subject_code).strip().upper()
            subj_stmt = select(Subject.id).where(
                func.upper(Subject.code) == clean_code
            )
            subj_res = await db.execute(subj_stmt)
            subject_id_val = subj_res.scalar_one_or_none()

        module = meta.get("module")
        topic = meta.get("topic")
        if not topic:
            topic = meta.get("title")

        return (
            subject_id_val,
            doc_id_val,
            str(topic).strip() if topic and str(topic).strip() else None,
            str(module).strip() if module and str(module).strip() else None,
            str(subject_code).strip() if subject_code and str(subject_code).strip() else None,
        )

    async def answer_chat(
        self,
        request: ChatRequest,
        user: User,
        db: AsyncSession,
    ) -> Tuple[ChatSession, str, List[ChatSource]]:
        """Process chat query: retrieve academic context, run LLM, and persist conversation."""
        # 1. Resolve session
        session = await self.get_or_create_session(
            session_id_str=request.session_id,
            user=user,
            db=db,
            title_seed=request.message,
        )

        # 2. Persist student user message
        user_msg = ChatMessage(
            session_id=session.id,
            role="user",
            content=request.message,
            created_at=datetime.now(timezone.utc),
        )
        db.add(user_msg)
        await db.commit()

        # 3. Retrieve relevant KTU academic context via Hybrid Retrieval
        branch = None
        semester = None
        if user.profile:
            branch = user.profile.branch
            semester = user.profile.active_semester

        search_query = resolve_retrieval_query(
            current_message=request.message,
            conversation_history=session.messages,
        )

        subject_code = (
            request.subject_code.strip().upper()
            if getattr(request, "subject_code", None) and request.subject_code.strip()
            else None
        )

        from app.core.config import get_settings

        excluded_doc_types = get_settings().excluded_grounding_document_types
        t0 = time.perf_counter()
        retrieved_chunks = await self.retrieval.search(
            query=search_query,
            branch=branch,
            semester=semester,
            subject_code=subject_code,
            exclude_document_types=excluded_doc_types,
            top_k=4,
            db_session=db,
        )
        t_retrieval_done = time.perf_counter()
        retrieval_latency_ms = (t_retrieval_done - t0) * 1000

        retrieved_doc_ids: List[str] = []
        retrieved_chunk_ids: List[str] = []
        retrieved_subjects: List[str] = []
        for c in retrieved_chunks:
            cid = c.get("id")
            if cid:
                retrieved_chunk_ids.append(str(cid))
            meta = c.get("metadata", {})
            did = meta.get("document_id")
            if did and str(did) not in retrieved_doc_ids:
                retrieved_doc_ids.append(str(did))
            scode = meta.get("subject_code") or meta.get("subject")
            if scode and str(scode) not in retrieved_subjects:
                retrieved_subjects.append(str(scode))
        avg_score = (sum(float(c.get("score") or 0.0) for c in retrieved_chunks) / len(retrieved_chunks)) if retrieved_chunks else 0.0

        # 4. Relevance Validation Layer (Phase 5.2 Strict Grounding)
        validation = self.validator.validate(
            retrieved_chunks=retrieved_chunks,
            query=search_query,
            student_branch=branch,
            student_semester=semester,
        )

        llm_latency_ms: Optional[float] = None
        subj_id: Optional[uuid.UUID] = None
        doc_id: Optional[uuid.UUID] = None
        topic: Optional[str] = None
        module: Optional[str] = None
        subj_code: Optional[str] = None

        # If retrieved content does not meet relevance bar, DO NOT CALL LLM
        if not validation.is_valid:
            answer_text = GROUNDED_UNAVAILABLE_RESPONSE
            sources = []
            total_latency_ms = (time.perf_counter() - t0) * 1000
            grounding_status = "REJECTED" if any(kw in (validation.rejection_reason or "").lower() for kw in ("mismatch", "unsupported", "blockchain")) else "INSUFFICIENT_CONTEXT"

            logger.info(
                f"Retrieval insufficient for session {session.id}. LLM call prevented. "
                f"Reason: {validation.rejection_reason}"
            )
            # Record insufficient retrieval activity (no topic/subject inferred)
            try:
                await self.learning_service.record_activity(
                    user_id=user.id,
                    activity_type="CHAT",
                    subject_id=None,
                    document_id=None,
                    topic=None,
                    module=None,
                    source="ASSISTANT",
                    query=request.message,
                    metadata_json={
                        "grounded": False,
                        "retrieval_sufficient": False,
                        "rejection_reason": validation.rejection_reason,
                    },
                    db=db,
                )
            except Exception as act_exc:
                logger.warning(f"Failed to record learning activity for session {session.id}: {act_exc}")
        else:
            # 5. Build prompt with only validated relevant context
            system_prompt, messages_for_llm = build_chat_prompt_messages(
                user_message=request.message,
                retrieved_chunks=validation.accepted_chunks,
                conversation_history=session.messages,
                student_branch=branch,
                student_semester=semester,
            )

            # 6. LLM Generation with automatic provider failover
            t_llm_start = time.perf_counter()
            raw_answer, provider_used = await self.llm.generate(
                messages=messages_for_llm,
                system_prompt=system_prompt,
            )
            t_llm_done = time.perf_counter()
            llm_latency_ms = (t_llm_done - t_llm_start) * 1000
            total_latency_ms = (t_llm_done - t0) * 1000
            grounding_status = "GROUNDED"

            answer_text = clean_academic_response(raw_answer)
            sources = self._extract_sources(validation.accepted_chunks)
            logger.info(
                f"Completed chat answer for session {session.id} using provider '{provider_used}' ({len(sources)} sources)"
            )

            # Record successful grounded learning activity (Phase 6A)
            try:
                subj_id, doc_id, topic, module, subj_code = await self._resolve_chunk_academic_context(
                    validation.accepted_chunks, db
                )
                await self.learning_service.record_activity(
                    user_id=user.id,
                    activity_type="CHAT",
                    subject_id=subj_id,
                    document_id=doc_id,
                    topic=topic,
                    module=module,
                    source="ASSISTANT",
                    query=request.message,
                    metadata_json={
                        "grounded": True,
                        "retrieval_sufficient": True,
                        "sources_count": len(sources),
                        "top_score": validation.top_score,
                        "subject_code": subj_code,
                    },
                    db=db,
                )
            except Exception as act_exc:
                logger.warning(f"Failed to record learning activity for session {session.id}: {act_exc}")

        # 7. Persist assistant response
        assistant_msg = ChatMessage(
            session_id=session.id,
            role="assistant",
            content=answer_text,
            created_at=datetime.now(timezone.utc),
        )
        db.add(assistant_msg)

        # Update session title if default
        if session.title == "New Chat":
            clean_seed = request.message.strip().replace("\n", " ")
            session.title = clean_seed[:45] + ("..." if len(clean_seed) > 45 else "")
        session.updated_at = datetime.now(timezone.utc)

        await db.commit()
        await db.refresh(session)
        await db.refresh(assistant_msg)

        # 8. Record RAG Evaluation Log (Phase 7B)
        try:
            await self.rag_eval.record_evaluation(
                query=request.message,
                user_id=user.id,
                subject_id=subj_id,
                session_id=session.id,
                chat_message_id=assistant_msg.id,
                retrieval_sufficient=validation.is_valid,
                retrieved_chunk_count=len(retrieved_chunks),
                top_score=validation.top_score,
                average_retrieval_score=avg_score,
                retrieved_document_ids=retrieved_doc_ids,
                retrieved_chunk_ids=retrieved_chunk_ids,
                retrieved_subjects=retrieved_subjects,
                retrieval_latency_ms=retrieval_latency_ms,
                llm_latency_ms=llm_latency_ms,
                total_latency_ms=total_latency_ms,
                answer_generated=validation.is_valid,
                grounding_status=grounding_status,
                citation_count=len(sources),
                metadata_json={
                    "rejection_reason": validation.rejection_reason,
                    "module": module,
                    "topic": topic,
                    "subject_code": subj_code,
                },
                db=db,
            )
        except Exception as eval_exc:
            logger.warning(f"Failed to persist RAG evaluation for session {session.id}: {eval_exc}")

        return session, answer_text, sources

    async def stream_chat(
        self,
        request: ChatRequest,
        user: User,
    ) -> AsyncGenerator[str, None]:
        """Stream chat tokens via Server-Sent Events (SSE) and persist history upon completion."""
        # Flush initial SSE keepalive comment immediately so Starlette/FastAPI sends HTTP 200 headers instantly
        yield ": keep-alive\n\n"

        # Run setup in an initial DB session
        session_id: uuid.UUID
        system_prompt: str
        messages_for_llm: List[Dict[str, str]]
        retrieved_chunks: List[Dict[str, Any]]

        async with async_session_factory() as db:
            session = await self.get_or_create_session(
                session_id_str=request.session_id,
                user=user,
                db=db,
                title_seed=request.message,
            )
            session_id = session.id

            user_msg = ChatMessage(
                session_id=session_id,
                role="user",
                content=request.message,
                created_at=datetime.now(timezone.utc),
            )
            db.add(user_msg)
            await db.commit()

            branch = user.profile.branch if user.profile else None
            semester = user.profile.active_semester if user.profile else None

            search_query = resolve_retrieval_query(
                current_message=request.message,
                conversation_history=session.messages,
            )

            subject_code = (
                request.subject_code.strip().upper()
                if getattr(request, "subject_code", None) and request.subject_code.strip()
                else None
            )

            from app.core.config import get_settings

            excluded_doc_types = get_settings().excluded_grounding_document_types
            t0 = time.perf_counter()
            retrieved_chunks = await self.retrieval.search(
                query=search_query,
                branch=branch,
                semester=semester,
                subject_code=subject_code,
                exclude_document_types=excluded_doc_types,
                top_k=4,
                db_session=db,
            )
            t_retrieval_done = time.perf_counter()
            retrieval_latency_ms = (t_retrieval_done - t0) * 1000

            retrieved_doc_ids: List[str] = []
            retrieved_chunk_ids: List[str] = []
            retrieved_subjects: List[str] = []
            for c in retrieved_chunks:
                cid = c.get("id")
                if cid:
                    retrieved_chunk_ids.append(str(cid))
                meta = c.get("metadata", {})
                did = meta.get("document_id")
                if did and str(did) not in retrieved_doc_ids:
                    retrieved_doc_ids.append(str(did))
                scode = meta.get("subject_code") or meta.get("subject")
                if scode and str(scode) not in retrieved_subjects:
                    retrieved_subjects.append(str(scode))
            avg_score = (sum(float(c.get("score") or 0.0) for c in retrieved_chunks) / len(retrieved_chunks)) if retrieved_chunks else 0.0

            # Relevance Validation Layer (Phase 5.2 Strict Grounding)
            validation = self.validator.validate(
                retrieved_chunks=retrieved_chunks,
                query=search_query,
                student_branch=branch,
                student_semester=semester,
            )

            is_valid = validation.is_valid
            accepted_chunks = validation.accepted_chunks

            if is_valid:
                system_prompt, messages_for_llm = build_chat_prompt_messages(
                    user_message=request.message,
                    retrieved_chunks=accepted_chunks,
                    conversation_history=session.messages,
                    student_branch=branch,
                    student_semester=semester,
                )
            else:
                system_prompt, messages_for_llm = "", []

        # If retrieved content does not meet relevance requirements, DO NOT CALL LLM
        if not is_valid:
            total_latency_ms = (time.perf_counter() - t0) * 1000
            grounding_status = "REJECTED" if any(kw in (validation.rejection_reason or "").lower() for kw in ("mismatch", "unsupported", "blockchain")) else "INSUFFICIENT_CONTEXT"

            logger.info(
                f"Retrieval insufficient for session {session_id} during streaming. LLM call prevented. "
                f"Reason: {validation.rejection_reason}"
            )
            unavailable_text = GROUNDED_UNAVAILABLE_RESPONSE
            token_event = {
                "token": unavailable_text,
                "session_id": str(session_id),
            }
            yield f"data: {json.dumps(token_event)}\n\n"

            # Persist assistant response and learning activity in DB
            async with async_session_factory() as db:
                query = select(ChatSession).where(ChatSession.id == session_id)
                res = await db.execute(query)
                active_session = res.scalar_one_or_none()

                if active_session:
                    asst_msg = ChatMessage(
                        session_id=session_id,
                        role="assistant",
                        content=unavailable_text,
                        created_at=datetime.now(timezone.utc),
                    )
                    db.add(asst_msg)

                    if active_session.title == "New Chat":
                        clean_seed = request.message.strip().replace("\n", " ")
                        active_session.title = clean_seed[:45] + ("..." if len(clean_seed) > 45 else "")
                    active_session.updated_at = datetime.now(timezone.utc)

                    try:
                        await self.learning_service.record_activity(
                            user_id=user.id,
                            activity_type="CHAT",
                            subject_id=None,
                            document_id=None,
                            topic=None,
                            module=None,
                            source="ASSISTANT",
                            query=request.message,
                            metadata_json={
                                "grounded": False,
                                "retrieval_sufficient": False,
                                "rejection_reason": validation.rejection_reason,
                            },
                            db=db,
                        )
                    except Exception as act_exc:
                        logger.warning(f"Failed to record stream learning activity for session {session_id}: {act_exc}")

                    await db.commit()
                    await db.refresh(asst_msg)

                    # Record RAG Evaluation Log
                    try:
                        await self.rag_eval.record_evaluation(
                            query=request.message,
                            user_id=user.id,
                            subject_id=None,
                            session_id=session_id,
                            chat_message_id=asst_msg.id,
                            retrieval_sufficient=False,
                            retrieved_chunk_count=len(retrieved_chunks),
                            top_score=validation.top_score,
                            average_retrieval_score=avg_score,
                            retrieved_document_ids=retrieved_doc_ids,
                            retrieved_chunk_ids=retrieved_chunk_ids,
                            retrieved_subjects=retrieved_subjects,
                            retrieval_latency_ms=retrieval_latency_ms,
                            llm_latency_ms=None,
                            total_latency_ms=total_latency_ms,
                            answer_generated=False,
                            grounding_status=grounding_status,
                            citation_count=0,
                            metadata_json={"rejection_reason": validation.rejection_reason},
                            db=db,
                        )
                    except Exception as eval_exc:
                        logger.warning(f"Failed to persist stream RAG evaluation for session {session_id}: {eval_exc}")

            # Emit completion event with empty sources
            done_event = {
                "done": True,
                "session_id": str(session_id),
                "sources": [],
            }
            yield f"data: {json.dumps(done_event)}\n\n"
            return

        # Stream tokens from LLM
        accumulated_tokens: List[str] = []
        t_llm_start = time.perf_counter()
        try:
            async for token in self.llm.stream(
                messages=messages_for_llm,
                system_prompt=system_prompt,
            ):
                accumulated_tokens.append(token)
                event_data = {
                    "token": token,
                    "session_id": str(session_id),
                }
                yield f"data: {json.dumps(event_data)}\n\n"
        except Exception as exc:
            logger.error(f"Error during LLM streaming: {exc}")
            err_data = {"error": str(exc), "session_id": str(session_id)}
            yield f"data: {json.dumps(err_data)}\n\n"
            return

        t_llm_done = time.perf_counter()
        llm_latency_ms = (t_llm_done - t_llm_start) * 1000
        total_latency_ms = (t_llm_done - t0) * 1000

        full_answer = clean_academic_response("".join(accumulated_tokens))
        sources = self._extract_sources(accepted_chunks)
        sources_dicts = [s.model_dump() for s in sources]

        # Finalize and persist assistant response and learning activity in DB
        async with async_session_factory() as db:
            query = select(ChatSession).where(ChatSession.id == session_id)
            res = await db.execute(query)
            active_session = res.scalar_one_or_none()

            if active_session:
                asst_msg = ChatMessage(
                    session_id=session_id,
                    role="assistant",
                    content=full_answer,
                    created_at=datetime.now(timezone.utc),
                )
                db.add(asst_msg)

                if active_session.title == "New Chat":
                    clean_seed = request.message.strip().replace("\n", " ")
                    active_session.title = clean_seed[:45] + ("..." if len(clean_seed) > 45 else "")
                active_session.updated_at = datetime.now(timezone.utc)

                subj_id = None
                doc_id = None
                topic = None
                module = None
                subj_code = None
                try:
                    subj_id, doc_id, topic, module, subj_code = await self._resolve_chunk_academic_context(
                        accepted_chunks, db
                    )
                    await self.learning_service.record_activity(
                        user_id=user.id,
                        activity_type="CHAT",
                        subject_id=subj_id,
                        document_id=doc_id,
                        topic=topic,
                        module=module,
                        source="ASSISTANT",
                        query=request.message,
                        metadata_json={
                            "grounded": True,
                            "retrieval_sufficient": True,
                            "sources_count": len(sources),
                            "top_score": validation.top_score,
                            "subject_code": subj_code,
                        },
                        db=db,
                    )
                except Exception as act_exc:
                    logger.warning(f"Failed to record stream learning activity for session {session_id}: {act_exc}")

                await db.commit()
                await db.refresh(asst_msg)

                # Record RAG evaluation log for grounded stream
                try:
                    await self.rag_eval.record_evaluation(
                        query=request.message,
                        user_id=user.id,
                        subject_id=subj_id,
                        session_id=session_id,
                        chat_message_id=asst_msg.id,
                        retrieval_sufficient=True,
                        retrieved_chunk_count=len(retrieved_chunks),
                        top_score=validation.top_score,
                        average_retrieval_score=avg_score,
                        retrieved_document_ids=retrieved_doc_ids,
                        retrieved_chunk_ids=retrieved_chunk_ids,
                        retrieved_subjects=retrieved_subjects,
                        retrieval_latency_ms=retrieval_latency_ms,
                        llm_latency_ms=llm_latency_ms,
                        total_latency_ms=total_latency_ms,
                        answer_generated=True,
                        grounding_status="GROUNDED",
                        citation_count=len(sources),
                        metadata_json={
                            "module": module,
                            "topic": topic,
                            "subject_code": subj_code,
                        },
                        db=db,
                    )
                except Exception as eval_exc:
                    logger.warning(f"Failed to persist stream RAG evaluation for session {session_id}: {eval_exc}")

        # Emit completion SSE event
        done_event = {
            "done": True,
            "session_id": str(session_id),
            "sources": sources_dicts,
        }
        yield f"data: {json.dumps(done_event)}\n\n"


_chat_service: Optional[ChatService] = None


def get_chat_service() -> ChatService:
    """Retrieve singleton ChatService instance."""
    global _chat_service
    if _chat_service is None:
        _chat_service = ChatService()
    return _chat_service
