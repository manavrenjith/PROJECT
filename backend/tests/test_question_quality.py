import pytest
import uuid
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

from app.services.question_quality import QuestionQualityGate, REJECTION_PATTERNS


class TestQuestionQualityGate:
    """Comprehensive test suite verifying that QuestionQualityGate correctly rejects

    metadata/syllabus cataloguing questions and accepts genuine exam-oriented concept questions.
    """

    # 1. Subject code rejection
    @pytest.mark.parametrize(
        "q_text",
        [
            "What is the subject code for Web Programming?",
            "Which subject code corresponds to Artificial Intelligence?",
            "What does CST463 stand for?",
            "What is CST463?",
            "Which subject code is this course?",
        ],
    )
    def test_rejects_subject_code_questions(self, q_text: str):
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text=q_text,
            question_type="MCQ",
            options=["CST463", "CST401", "CET415", "MCN401"],
            correct_answer="CST463",
            subject_code="CST463",
        )
        assert is_valid is False
        assert reason is not None
        assert any(kw in reason.lower() for kw in ["subject", "code", "options"])

    # 2. Subject name rejection
    @pytest.mark.parametrize(
        "q_text",
        [
            "What is the main subject title for CST463?",
            "What is the subject name of this course?",
            "Which subject is this document discussing?",
            "What is the course title for CST401?",
        ],
    )
    def test_rejects_subject_name_questions(self, q_text: str):
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text=q_text,
            question_type="MCQ",
            options=["Web Programming", "Compiler Design", "Machine Learning", "Operating Systems"],
            correct_answer="Web Programming",
            subject_code="CST463",
            subject_name="Web Programming",
        )
        assert is_valid is False
        assert reason is not None
        assert any(kw in reason.lower() for kw in ["subject", "title", "name", "course"])

    # 3. Module number rejection
    @pytest.mark.parametrize(
        "q_text",
        [
            "What is the module number for WebSockets?",
            "Which module is this topic taught under?",
            "What is the module title of Module 1?",
        ],
    )
    def test_rejects_module_number_questions(self, q_text: str):
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text=q_text,
            question_type="MCQ",
            options=["Module 1", "Module 2", "Module 3", "Module 4"],
            correct_answer="Module 1",
            subject_code="CST463",
        )
        assert is_valid is False
        assert reason is not None
        assert "module" in reason.lower()

    # 4. "What is covered in module" rejection
    @pytest.mark.parametrize(
        "q_text",
        [
            "What is covered in Module 1?",
            "Which topics are covered in module 2 of AI?",
            "Which module covers WebSockets in the syllabus?",
            "What topics are included in module 3?",
            "Which of the following is listed in the module topics?",
        ],
    )
    def test_rejects_module_coverage_questions(self, q_text: str):
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text=q_text,
            question_type="MCQ",
            options=["HTML5 and CSS", "PHP and SQL", "WebSockets and HTTP", "React and Node"],
            correct_answer="HTML5 and CSS",
            subject_code="CST463",
        )
        assert is_valid is False
        assert reason is not None
        assert any(kw in reason.lower() for kw in ["module", "covered", "listed", "topic", "syllabus", "presence"])

    # 5. Filename / document metadata rejection
    @pytest.mark.parametrize(
        "q_text",
        [
            "According to the slide, what is the definition of AI?",
            "According to the excerpt, which protocol is discussed?",
            "What is the file name of the lecture notes?",
            "Which document contains the safety guidelines?",
            "On slide 14, what architecture is presented?",
        ],
    )
    def test_rejects_document_metadata_questions(self, q_text: str):
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text=q_text,
            question_type="MCQ",
            options=["Option 1", "Option 2", "Option 3", "Option 4"],
            correct_answer="Option 1",
            subject_code="CST401",
        )
        assert is_valid is False
        assert reason is not None
        assert any(kw in reason.lower() for kw in ["slide", "excerpt", "document", "metadata", "file"])

    # 6. Semester / branch rejection
    @pytest.mark.parametrize(
        "q_text",
        [
            "Which academic semester is this subject taught in?",
            "Which academic branch offers Industrial Safety Engineering?",
            "How many credits are allocated to this course?",
            "How many hours are allotted for Module 1 in the curriculum?",
        ],
    )
    def test_rejects_semester_branch_questions(self, q_text: str):
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text=q_text,
            question_type="MCQ",
            options=["S5", "S6", "S7", "S8"],
            correct_answer="S7",
            subject_code="MCN401",
        )
        assert is_valid is False
        assert reason is not None
        assert any(kw in reason.lower() for kw in ["semester", "branch", "credits", "hours"])

    # 7. True/False syllabus coverage assertions rejection
    def test_rejects_true_false_syllabus_assertions(self):
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text="Module 1 covers the Introduction to the Internet and WWW. True or False?",
            question_type="TRUE_FALSE",
            options=["True", "False"],
            correct_answer="True",
            subject_code="CST463",
        )
        assert is_valid is False
        assert "syllabus coverage" in reason.lower() or "module" in reason.lower()

    # 8. Short answer syllabus listing rejection
    def test_rejects_short_answer_syllabus_listing(self):
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text="Name two HTML5 form-related elements mentioned in the Module 1 syllabus.",
            question_type="SHORT_ANSWER",
            options=None,
            correct_answer="<input type='date'> and <datalist>",
            subject_code="CST463",
        )
        assert is_valid is False
        assert "syllabus" in reason.lower() or "module" in reason.lower()

    # 9. Placeholder options rejection
    def test_rejects_placeholder_options(self):
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text="Explain the primary difference between TCP and UDP protocols.",
            question_type="MCQ",
            options=["Option A", "Option B", "Option C", "Option D"],
            correct_answer="Option A",
            subject_code="CST463",
        )
        assert is_valid is False
        assert "placeholder" in reason.lower()

    # 10. Accept genuine concept-based questions across all 4 subjects
    def test_accepts_cst463_web_programming_concept_questions(self):
        # MCQ
        is_valid_mcq, reason_mcq = QuestionQualityGate.validate_question(
            question_text="Which header is sent by a client to initiate an HTTP WebSocket handshake upgrade?",
            question_type="MCQ",
            options=[
                "Upgrade: websocket",
                "Connection: keep-alive",
                "Content-Type: application/websocket",
                "Transfer-Encoding: chunked",
            ],
            correct_answer="Upgrade: websocket",
            subject_code="CST463",
            subject_name="Web Programming",
            retrieved_text="The WebSocket handshake begins with an HTTP request containing Upgrade: websocket and Connection: Upgrade headers.",
        )
        assert is_valid_mcq is True
        assert reason_mcq is None

        # True/False
        is_valid_tf, reason_tf = QuestionQualityGate.validate_question(
            question_text="WebSocket provides full-duplex, bidirectional communication over a single persistent TCP connection.",
            question_type="TRUE_FALSE",
            options=["True", "False"],
            correct_answer="True",
            subject_code="CST463",
            subject_name="Web Programming",
            retrieved_text="WebSocket protocol enables full-duplex bidirectional communication channels over a single TCP connection.",
        )
        assert is_valid_tf is True
        assert reason_tf is None

        # Short Answer
        is_valid_sa, reason_sa = QuestionQualityGate.validate_question(
            question_text="Differentiate between HTTP long polling and persistent WebSocket communication.",
            question_type="SHORT_ANSWER",
            options=None,
            correct_answer="HTTP long polling repeatedly re-establishes TCP connections with high overhead, whereas WebSocket uses a single persistent TCP connection with low frame headers.",
            subject_code="CST463",
            subject_name="Web Programming",
            retrieved_text="HTTP polling incurs repeated TCP connection overhead, whereas WebSockets maintain a persistent low-overhead channel.",
        )
        assert is_valid_sa is True
        assert reason_sa is None

    def test_accepts_mcn401_industrial_safety_concept_questions(self):
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text="According to Heinrich's Domino Theory of accident causation, what does the middle domino represent?",
            question_type="MCQ",
            options=[
                "Unsafe act or mechanical hazard",
                "Social environment and ancestry",
                "Fault of person",
                "Injury and financial loss",
            ],
            correct_answer="Unsafe act or mechanical hazard",
            subject_code="MCN401",
            subject_name="Industrial Safety Engineering",
            retrieved_text="Heinrich proposed the domino sequence where an unsafe act or mechanical hazard directly precipitates the accident.",
        )
        assert is_valid is True
        assert reason is None

    def test_accepts_cst401_ai_concept_questions(self):
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text="What condition must a heuristic function h(n) satisfy to guarantee that A* tree search is optimal?",
            question_type="MCQ",
            options=[
                "Admissibility: h(n) never overestimates the true cost to reach the goal",
                "Monotonicity: h(n) is always greater than or equal to actual cost",
                "Linearity: h(n) scales proportionally with depth",
                "Convexity: the second derivative of h(n) is non-negative",
            ],
            correct_answer="Admissibility: h(n) never overestimates the true cost to reach the goal",
            subject_code="CST401",
            subject_name="Artificial Intelligence",
            retrieved_text="A heuristic is admissible if for every node n, h(n) <= h*(n), meaning it never overestimates the cost. Admissibility guarantees optimality in A* tree search.",
        )
        assert is_valid is True
        assert reason is None

    def test_accepts_cet415_eia_concept_questions(self):
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text="In the Environmental Impact Assessment notification process, what is the primary objective of the Scoping stage?",
            question_type="MCQ",
            options=[
                "Determining detailed and comprehensive Terms of Reference (TOR) for the EIA study",
                "Deciding whether a project requires environmental clearance based on category",
                "Conducting the mandatory public consultation and hearing in the district",
                "Granting or rejecting the final Environmental Clearance certificate",
            ],
            correct_answer="Determining detailed and comprehensive Terms of Reference (TOR) for the EIA study",
            subject_code="CET415",
            subject_name="Environmental Impact Assessment",
            retrieved_text="Scoping refers to the process by which the Expert Appraisal Committee determines detailed and comprehensive Terms of Reference (TOR) addressing all relevant environmental concerns.",
        )
        assert is_valid is True
        assert reason is None

    # 11. Test filter_questions batch method
    def test_filter_questions_separates_cleanly(self):
        batch = [
            {
                "question_text": "What is the subject code for Web Programming?",
                "question_type": "MCQ",
                "options": ["CST463", "CST401", "CET415", "MCN401"],
                "correct_answer": "CST463",
            },
            {
                "question_text": "Explain how the WebSocket handshake establishes a persistent full-duplex connection.",
                "question_type": "SHORT_ANSWER",
                "options": None,
                "correct_answer": "Client sends an HTTP GET with Upgrade: websocket headers; server responds with 101 Switching Protocols.",
            },
            {
                "question_text": "Module 1 covers the Introduction to Web Basics: True or False?",
                "question_type": "TRUE_FALSE",
                "options": ["True", "False"],
                "correct_answer": "True",
            },
            {
                "question_text": "Which HTTP status code is returned by a server accepting a WebSocket upgrade request?",
                "question_type": "MCQ",
                "options": ["101 Switching Protocols", "200 OK", "301 Moved", "500 Internal Error"],
                "correct_answer": "101 Switching Protocols",
            },
        ]
        context = "WebSocket handshake uses HTTP 101 Switching Protocols to establish a full-duplex persistent connection."

        valid, rejected = QuestionQualityGate.filter_questions(
            questions=batch,
            subject_code="CST463",
            subject_name="Web Programming",
            retrieved_text=context,
        )

        assert len(valid) == 2
        assert len(rejected) == 2
        # Rejected ones: question 0 (subject code) and question 2 (module coverage)
        rejected_texts = [r[0]["question_text"] for r in rejected]
        assert "What is the subject code for Web Programming?" in rejected_texts
        assert "Module 1 covers the Introduction to Web Basics: True or False?" in rejected_texts


class TestQuestionRegenerationAndEvaluation:
    """Tests verifying regeneration loops, infinite loop protection, and short-answer evaluation."""

    @pytest.mark.asyncio
    async def test_short_answer_evaluation_scoring(self):
        """Verify that _evaluate_short_answer returns correct score and feedback structure."""
        from app.services.quiz import QuizService
        from app.db.models.quiz import QuizQuestion

        mock_llm = MagicMock()
        mock_llm.generate = AsyncMock(
            return_value=(
                '{"score": 1.0, "is_correct": true, "feedback": "Accurate explanation of persistent TCP connection.", "missing_points": []}',
                "gemini",
            )
        )

        service = QuizService(
            llm_service=mock_llm,
            retrieval_service=MagicMock(),
            validator_service=MagicMock(),
            learning_service=MagicMock(),
        )

        question = QuizQuestion(
            id=uuid.uuid4(),
            question_order=1,
            question_type="SHORT_ANSWER",
            question_text="How do WebSockets differ from HTTP polling?",
            correct_answer="WebSockets maintain a single persistent full-duplex TCP connection, whereas HTTP polling repeatedly opens and closes connections.",
            explanation="WebSockets eliminate repeated HTTP header overhead by maintaining an open socket.",
        )

        result = await service._evaluate_short_answer(
            question=question,
            student_answer="WebSockets keep a persistent open TCP connection while polling sends repeated HTTP requests.",
        )

        assert result["score"] == 1.0
        assert result["is_correct"] is True
        assert "feedback" in result
        assert result.get("evaluated_by") == "DETERMINISTIC"
        mock_llm.generate.assert_not_called()

    @pytest.mark.asyncio
    async def test_short_answer_evaluation_empty_answer(self):
        """Verify that empty short answer returns 0 without calling LLM."""
        from app.services.quiz import QuizService
        from app.db.models.quiz import QuizQuestion

        mock_llm = MagicMock()
        service = QuizService(
            llm_service=mock_llm,
            retrieval_service=MagicMock(),
            validator_service=MagicMock(),
            learning_service=MagicMock(),
        )

        question = QuizQuestion(
            id=uuid.uuid4(),
            question_order=1,
            question_type="SHORT_ANSWER",
            question_text="Explain the WebSocket handshake.",
            correct_answer="HTTP GET with Upgrade: websocket.",
        )

        result = await service._evaluate_short_answer(question=question, student_answer="")
        assert result["score"] == 0.0
        assert result["is_correct"] is False
        assert result["evaluated_by"] == "DETERMINISTIC"
        mock_llm.generate.assert_not_called()

    @pytest.mark.asyncio
    async def test_regeneration_replaces_rejected_questions(self):
        """Verify that when the quality gate rejects questions during exam practice generation,
        targeted regeneration is invoked and bad questions are replaced.
        """
        import json
        from fastapi import HTTPException
        from app.db.models.subject import Subject
        from app.db.models.user import User
        from app.db.session import async_session_factory
        from app.schemas.exam_practice import ExamPracticeGenerateRequest
        from app.services.exam_practice import ExamPracticeService

        # Initial LLM response contains 1 bad question ("What is the subject code?") and 4 valid questions
        initial_response = json.dumps({
            "title": "Practice Test",
            "description": "KTU practice",
            "questions": [
                {
                    "question_order": 1,
                    "question_type": "MCQ",
                    "question_text": "What is the subject code for Web Programming?",
                    "options": ["CST463", "CST401", "CET415", "MCN401"],
                    "correct_answer": "CST463",
                    "explanation": "Subject code is CST463.",
                },
                {
                    "question_order": 2,
                    "question_type": "MCQ",
                    "question_text": "Which HTTP header is sent by a client to request a WebSocket connection upgrade?",
                    "options": ["Upgrade: websocket", "Connection: keep-alive", "Host: localhost", "Accept: text/html"],
                    "correct_answer": "Upgrade: websocket",
                    "explanation": "The client sends Upgrade: websocket.",
                },
                {
                    "question_order": 3,
                    "question_type": "TRUE_FALSE",
                    "question_text": "WebSockets maintain full-duplex communication over a single TCP connection.",
                    "options": ["True", "False"],
                    "correct_answer": "True",
                    "explanation": "WebSockets are full duplex.",
                },
                {
                    "question_order": 4,
                    "question_type": "SHORT_ANSWER",
                    "question_text": "Explain the role of the 101 Switching Protocols response in the WebSocket handshake.",
                    "correct_answer": "It informs the client that the server is switching to the WebSocket protocol.",
                    "explanation": "101 confirms protocol switch.",
                },
                {
                    "question_order": 5,
                    "question_type": "MCQ",
                    "question_text": "Which property of WebSockets eliminates the overhead of repeated HTTP headers?",
                    "options": ["Persistent TCP connection", "Stateless request cycles", "Short polling intervals", "XML payloads"],
                    "correct_answer": "Persistent TCP connection",
                    "explanation": "Persistent connection removes repeated header overhead.",
                },
            ]
        })

        # Regeneration response provides a valid replacement question
        regen_response = json.dumps({
            "questions": [
                {
                    "question_order": 1,
                    "question_type": "TRUE_FALSE",
                    "question_text": "The WebSocket protocol enables bidirectional communication over a single TCP connection.",
                    "options": ["True", "False"],
                    "correct_answer": "True",
                    "explanation": "WebSocket protocol maintains bidirectional communication.",
                }
            ]
        })

        mock_llm = MagicMock()
        mock_llm.generate = AsyncMock(side_effect=[
            (initial_response, "gemini"),
            (regen_response, "gemini"),
        ])

        mock_retrieval = MagicMock()
        mock_retrieval.search = AsyncMock(return_value=[
            {
                "chunk_id": str(uuid.uuid4()),
                "content": "WebSocket protocol enables bidirectional full-duplex communication over a single TCP connection using Upgrade: websocket header.",
                "score": 0.85,
                "metadata": {"document_title": "Web Programming Notes", "module": "Module 1"},
            }
        ])

        mock_validator = MagicMock()
        mock_val_res = MagicMock()
        mock_val_res.is_valid = True
        mock_val_res.accepted_chunks = [
            {
                "chunk_id": str(uuid.uuid4()),
                "content": "WebSocket protocol enables bidirectional full-duplex communication over a single TCP connection using Upgrade: websocket header.",
                "score": 0.85,
                "metadata": {"document_title": "Web Programming Notes", "module": "Module 1"},
            }
        ]
        mock_validator.validate.return_value = mock_val_res

        service = ExamPracticeService(
            llm_service=mock_llm,
            retrieval_service=mock_retrieval,
            validator_service=mock_validator,
            quiz_service=MagicMock(),
        )

        async with async_session_factory() as session:
            test_subject = Subject(code=f"CST_{uuid.uuid4().hex[:4].upper()}", name="Web Programming", semester="S7", branch="CSE")
            session.add(test_subject)
            test_user = User(username=f"student_{uuid.uuid4().hex[:6]}", email=f"stud_{uuid.uuid4().hex[:6]}@ktu.edu.in", password_hash="fakehash123", role="STUDENT", is_active=True, is_verified=True)
            session.add(test_user)
            await session.commit()
            await session.refresh(test_subject)
            await session.refresh(test_user)

            req = ExamPracticeGenerateRequest(
                subject_id=test_subject.id,
                mode="MODULE_PRACTICE",
                module="Module 1",
                question_count=5,
            )

            practice_response = await service.generate_exam_practice(request=req, user=test_user, db=session)

            # Verify regeneration was triggered (mock_llm called twice)
            assert mock_llm.generate.await_count == 2

            # Verify that all returned questions in the response are valid concept questions (no metadata question)
            for q in practice_response.questions:
                assert "subject code" not in q.question_text.lower()
                assert q.question_type in ("MCQ", "TRUE_FALSE", "SHORT_ANSWER")

    @pytest.mark.asyncio
    async def test_no_infinite_loop_on_persistent_generation_failure(self):
        """Verify that when LLM repeatedly returns bad questions, the regeneration loop
        terminates after max retries (2) and raises HTTPException instead of looping indefinitely.
        """
        import json
        from fastapi import HTTPException
        from app.db.models.subject import Subject
        from app.db.models.user import User
        from app.db.session import async_session_factory
        from app.schemas.exam_practice import ExamPracticeGenerateRequest
        from app.services.exam_practice import ExamPracticeService

        bad_response = json.dumps({
            "title": "Bad Practice",
            "description": "Bad",
            "questions": [
                {
                    "question_order": i,
                    "question_type": "MCQ",
                    "question_text": f"What is the subject code for Web Programming part {i}?",
                    "options": ["CST463", "CST401", "CET415", "MCN401"],
                    "correct_answer": "CST463",
                    "explanation": "Subject code is CST463.",
                }
                for i in range(1, 6)
            ]
        })

        mock_llm = MagicMock()
        mock_llm.generate = AsyncMock(return_value=(bad_response, "gemini"))

        mock_retrieval = MagicMock()
        mock_retrieval.search = AsyncMock(return_value=[
            {
                "chunk_id": str(uuid.uuid4()),
                "content": "KTU Web Programming course notes.",
                "score": 0.85,
                "metadata": {"document_title": "Notes", "module": "Module 1"},
            }
        ])

        mock_validator = MagicMock()
        mock_val_res = MagicMock()
        mock_val_res.is_valid = True
        mock_val_res.accepted_chunks = [
            {
                "chunk_id": str(uuid.uuid4()),
                "content": "KTU Web Programming course notes.",
                "score": 0.85,
                "metadata": {"document_title": "Notes", "module": "Module 1"},
            }
        ]
        mock_validator.validate.return_value = mock_val_res

        service = ExamPracticeService(
            llm_service=mock_llm,
            retrieval_service=mock_retrieval,
            validator_service=mock_validator,
            quiz_service=MagicMock(),
        )

        async with async_session_factory() as session:
            test_subject = Subject(code=f"FAIL_{uuid.uuid4().hex[:4].upper()}", name="Web Programming", semester="S7", branch="CSE")
            session.add(test_subject)
            test_user = User(username=f"student_{uuid.uuid4().hex[:6]}", email=f"stud_{uuid.uuid4().hex[:6]}@ktu.edu.in", password_hash="fakehash123", role="STUDENT", is_active=True, is_verified=True)
            session.add(test_user)
            await session.commit()
            await session.refresh(test_subject)
            await session.refresh(test_user)

            req = ExamPracticeGenerateRequest(
                subject_id=test_subject.id,
                mode="MODULE_PRACTICE",
                module="Module 1",
                question_count=5,
            )

            # Must raise HTTPException and LLM must be called at most 1 (initial) + 2 (retries) = 3 times
            with pytest.raises(HTTPException) as exc_info:
                await service.generate_exam_practice(request=req, user=test_user, db=session)

            assert exc_info.value.status_code == 422
            assert mock_llm.generate.await_count <= 3

    @pytest.mark.asyncio
    async def test_quality_gate_rejection_returns_502_on_mock_fallback(self):
        """Verify that when all generated questions fail the quality gate AND the LLM
        service fell back to the 'mock' provider, the endpoint returns 502 (not 422/500).
        """
        import json
        from fastapi import HTTPException
        from app.db.models.subject import Subject
        from app.db.models.user import User
        from app.db.session import async_session_factory
        from app.schemas.exam_practice import ExamPracticeGenerateRequest
        from app.services.exam_practice import ExamPracticeService

        bad_response = json.dumps({
            "title": "Bad Practice",
            "description": "Bad",
            "questions": [
                {
                    "question_order": 1,
                    "question_type": "MCQ",
                    "question_text": "What is the subject code for Web Programming?",
                    "options": ["CST463", "CST401", "CET415", "MCN401"],
                    "correct_answer": "CST463",
                    "explanation": "Subject code is CST463.",
                }
            ],
        })

        mock_llm = MagicMock()
        mock_llm.generate = AsyncMock(return_value=(bad_response, "mock"))

        mock_retrieval = MagicMock()
        mock_retrieval.search = AsyncMock(return_value=[
            {
                "chunk_id": str(uuid.uuid4()),
                "content": "KTU Web Programming course notes.",
                "score": 0.85,
                "metadata": {"document_title": "Notes", "module": "Module 1"},
            }
        ])

        mock_validator = MagicMock()
        mock_val_res = MagicMock()
        mock_val_res.is_valid = True
        mock_val_res.accepted_chunks = [
            {
                "chunk_id": str(uuid.uuid4()),
                "content": "KTU Web Programming course notes.",
                "score": 0.85,
                "metadata": {"document_title": "Notes", "module": "Module 1"},
            }
        ]
        mock_validator.validate.return_value = mock_val_res

        service = ExamPracticeService(
            llm_service=mock_llm,
            retrieval_service=mock_retrieval,
            validator_service=mock_validator,
            quiz_service=MagicMock(),
        )

        async with async_session_factory() as session:
            test_subject = Subject(code=f"MOCK_{uuid.uuid4().hex[:4].upper()}", name="Web Programming", semester="S7", branch="CSE")
            session.add(test_subject)
            test_user = User(username=f"student_{uuid.uuid4().hex[:6]}", email=f"stud_{uuid.uuid4().hex[:6]}@ktu.edu.in", password_hash="fakehash123", role="STUDENT", is_active=True, is_verified=True)
            session.add(test_user)
            await session.commit()
            await session.refresh(test_subject)
            await session.refresh(test_user)

            req = ExamPracticeGenerateRequest(
                subject_id=test_subject.id,
                mode="MODULE_PRACTICE",
                module="Module 1",
                question_count=5,
            )

            with pytest.raises(HTTPException) as exc_info:
                await service.generate_exam_practice(request=req, user=test_user, db=session)

            assert exc_info.value.status_code == 502
            assert "KTU academic quality standards" in exc_info.value.detail

    @pytest.mark.asyncio
    async def test_quality_gate_rejection_returns_502_on_regen_provider_error(self):
        """Verify that if initial real-provider questions fail the quality gate and
        regeneration fails with an LLM provider error, the endpoint returns 502.
        """
        import json
        from fastapi import HTTPException
        from app.db.models.subject import Subject
        from app.db.models.user import User
        from app.db.session import async_session_factory
        from app.schemas.exam_practice import ExamPracticeGenerateRequest
        from app.services.exam_practice import ExamPracticeService

        bad_response = json.dumps({
            "title": "Bad Practice",
            "description": "Bad",
            "questions": [
                {
                    "question_order": 1,
                    "question_type": "MCQ",
                    "question_text": "What is the subject code for Web Programming?",
                    "options": ["CST463", "CST401", "CET415", "MCN401"],
                    "correct_answer": "CST463",
                    "explanation": "Subject code is CST463.",
                }
            ],
        })

        mock_llm = MagicMock()
        mock_llm.generate = AsyncMock(side_effect=[
            (bad_response, "groq"),
            RuntimeError("Groq 429 rate limit"),
        ])

        mock_retrieval = MagicMock()
        mock_retrieval.search = AsyncMock(return_value=[
            {
                "chunk_id": str(uuid.uuid4()),
                "content": "KTU Web Programming course notes.",
                "score": 0.85,
                "metadata": {"document_title": "Notes", "module": "Module 1"},
            }
        ])

        mock_validator = MagicMock()
        mock_val_res = MagicMock()
        mock_val_res.is_valid = True
        mock_val_res.accepted_chunks = [
            {
                "chunk_id": str(uuid.uuid4()),
                "content": "KTU Web Programming course notes.",
                "score": 0.85,
                "metadata": {"document_title": "Notes", "module": "Module 1"},
            }
        ]
        mock_validator.validate.return_value = mock_val_res

        service = ExamPracticeService(
            llm_service=mock_llm,
            retrieval_service=mock_retrieval,
            validator_service=mock_validator,
            quiz_service=MagicMock(),
        )

        async with async_session_factory() as session:
            test_subject = Subject(code=f"ERR_{uuid.uuid4().hex[:4].upper()}", name="Web Programming", semester="S7", branch="CSE")
            session.add(test_subject)
            test_user = User(username=f"student_{uuid.uuid4().hex[:6]}", email=f"stud_{uuid.uuid4().hex[:6]}@ktu.edu.in", password_hash="fakehash123", role="STUDENT", is_active=True, is_verified=True)
            session.add(test_user)
            await session.commit()
            await session.refresh(test_subject)
            await session.refresh(test_user)

            req = ExamPracticeGenerateRequest(
                subject_id=test_subject.id,
                mode="MODULE_PRACTICE",
                module="Module 1",
                question_count=5,
            )

            with pytest.raises(HTTPException) as exc_info:
                await service.generate_exam_practice(request=req, user=test_user, db=session)

            assert exc_info.value.status_code == 502


class TestQuestionGroundingAndAnswerSupport:
    """Tests verifying that QuestionQualityGate enforces answer-level claim support

    and rejects boilerplate phrases ('as per standard academic guidelines', etc.).
    """

    @pytest.mark.parametrize(
        "boilerplate_q",
        [
            "State the definition of Environmental Impact Assessment (EIA) as per standard academic guidelines.",
            "According to the material, what is an Agent?",
            "As stated in the notes, explain the WebSocket handshake mechanism.",
            "According to the textbook, define packet switching.",
        ],
    )
    def test_rejects_boilerplate_hedging_questions(self, boilerplate_q: str):
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text=boilerplate_q,
            question_type="SHORT_ANSWER",
            options=None,
            correct_answer="Valid technical definition",
            subject_code="CET415",
            retrieved_text="Environmental Impact Assessment is a systematic planning tool used to predict and evaluate environmental consequences.",
        )
        assert is_valid is False
        assert reason is not None
        assert "boilerplate" in reason.lower() or "material" in reason.lower()

    def test_rejects_unsupported_answer_claims(self):
        """Verify that when an answer introduces ungrounded external claims absent from context,
        the quality gate rejects the question.
        """
        context = (
            "PHP uses implicit superglobal associative arrays $_GET and $_POST for form processing. "
            "The $_POST array retrieves form values sent by HTTP post requests without exposing parameters in the URL."
        )
        # Question is related to PHP form, but the answer makes a completely fabricated/external claim
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text="How does PHP handle secure web form data processing?",
            question_type="SHORT_ANSWER",
            options=None,
            correct_answer="By invoking AWS Lambda serverless microservices via an Amazon API Gateway webhook endpoint.",
            explanation="External serverless cloud microservices process the payload.",
            subject_code="CST463",
            retrieved_text=context,
        )
        assert is_valid is False
        assert reason is not None
        assert "supported by the authoritative source context" in reason.lower()

    def test_accepts_grounded_answer_claim(self):
        """Verify that when answer claim is directly grounded in authoritative context, it is accepted."""
        context = (
            "PHP uses implicit superglobal associative arrays $_GET and $_POST for form processing. "
            "The $_POST array retrieves form values sent by HTTP post requests without exposing parameters in the URL."
        )
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text="Which PHP superglobal associative array captures form data submitted via the HTTP POST method?",
            question_type="MCQ",
            options=["$_POST", "$_GET", "$_SERVER", "$_SESSION"],
            correct_answer="$_POST",
            explanation="The $_POST superglobal associative array retrieves data submitted via HTTP POST.",
            subject_code="CST463",
            retrieved_text=context,
        )
        assert is_valid is True
        assert reason is None

    @pytest.mark.parametrize(
        "bad_q, expected_category",
        [
            ("Who are the authors of the prescribed textbook 'Artificial Intelligence: A Modern Approach'?", "TEXTBOOK_METADATA"),
            ("Which publisher published the prescribed textbook for this course?", "TEXTBOOK_METADATA"),
            ("Which edition number of the recommended textbook is prescribed in the syllabus?", "TEXTBOOK_METADATA"),
            ("Which organization defines the abstract POs referenced in the curriculum mapping context?", "COURSE_METADATA"),
            ("In the structural breakdown of the course materials, what typically follows immediately after the Course Outcomes?", "DOCUMENT_METADATA"),
            ("Which section of the document outlines the course evaluation marks distribution?", "SYLLABUS_STRUCTURE"),
            ("Who prescribed the syllabus guidelines for this engineering curriculum?", "NON_TECHNICAL_FACT"),
        ],
    )
    def test_rejects_unacceptable_practice_questions(self, bad_q: str, expected_category: str):
        """Verify that quality gate strictly rejects bad practice questions matching real issues."""
        is_valid, reason = QuestionQualityGate.validate_question(
            question_text=bad_q,
            question_type="MCQ",
            options=["Option 1", "Option 2", "Option 3", "Option 4"],
            correct_answer="Option 1",
            subject_code="CST401",
            subject_name="Artificial Intelligence",
        )
        assert is_valid is False
        assert reason is not None
        assert expected_category in reason or any(
            cat in reason
            for cat in ["TEXTBOOK_METADATA", "COURSE_METADATA", "DOCUMENT_METADATA", "SYLLABUS_STRUCTURE", "NON_TECHNICAL_FACT", "ADMINISTRATIVE_CONTENT"]
        )

    def test_rejects_options_with_publishers_or_copo_labels(self):
        """Verify that MCQ options testing publishers or CO/PO labels are rejected."""
        # Publishers in options
        is_valid1, reason1 = QuestionQualityGate.validate_question(
            question_text="Which entity is responsible for producing the course materials?",
            question_type="MCQ",
            options=["Pearson", "McGraw-Hill", "Wiley", "Springer"],
            correct_answer="Pearson",
            subject_code="CST401",
        )
        assert is_valid1 is False
        assert "TEXTBOOK_METADATA" in reason1 or "publisher" in reason1.lower()

        # CO/PO labels in options
        is_valid2, reason2 = QuestionQualityGate.validate_question(
            question_text="Which curricular outcome statement applies to algorithmic complexity?",
            question_type="MCQ",
            options=["CO1", "CO2", "CO3", "CO4"],
            correct_answer="CO1",
            subject_code="CST401",
        )
        assert is_valid2 is False
        assert "COURSE_METADATA" in reason2 or "outcome" in reason2.lower()


