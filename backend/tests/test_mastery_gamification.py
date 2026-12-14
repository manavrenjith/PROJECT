"""Unit and integration tests for mastery-based gamification (Part B)."""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
import uuid

from httpx import AsyncClient
import pytest
from sqlalchemy import func, select

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, hash_password
from app.db.models.academic_document import AcademicDocument
from app.db.models.answer_event import AnswerEvent
from app.db.models.badge import StudentBadge
from app.db.models.concept import Concept
from app.db.models.daily_task import DailyTask
from app.db.models.point_transaction import PointTransaction
from app.db.models.pyq_item import PyqItem
from app.db.models.quiz import Quiz, QuizQuestion
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.learner.events import AnswerObs
from app.learner.models.bkt_forget import (
    DEFAULT_PARAMS,
    SECONDS_PER_DAY,
    m1_predict_entry,
    m1_step_entry,
)
from app.learner.rewards import (
    BADGE_CALIBRATED,
    BADGE_COMEBACK,
    BADGE_CONCEPT_MASTERED,
    BADGE_MODULE_READY,
    DEFAULT_THRESHOLDS,
    ModuleScoreBreakdown,
    RatedAnswer,
    RewardThresholds,
    apply_daily_xp_cap,
    calibration,
    compute_review_streak,
    compute_review_streak_from_events,
    evaluate_mastery_badges,
    has_comeback,
    has_module_ready,
    is_calibrated,
    is_concept_mastered,
    mastery_xp,
    projected_score,
    review_day,
    simulate_anti_farming,
)
from app.learner.scheduler import ConceptInfo, p_exam
from app.services import mastery_gamification


async def _create_student(username: str, email: str) -> tuple[User, str]:
    async with async_session_factory() as session:
        user = User(
            username=username,
            email=email,
            password_hash=hash_password("SecurePassword123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()

        session.add(
            StudentProfile(
                user_id=user.id,
                branch="CSE",
                active_semester="S7",
                total_points=0,
                current_streak=0,
            )
        )
        await session.commit()
        await session.refresh(user)
        token = create_access_token(
            {"sub": str(user.id), "username": user.username, "role": user.role}
        )
        return user, token


async def _seed_subject_with_concepts_and_pyqs(
    *,
    code: str = "CST401",
    n_papers: int = 3,
    include_pyqs: bool = True,
) -> tuple[Subject, list[Concept]]:
    async with async_session_factory() as session:
        subj = Subject(
            code=code,
            name="Artificial Intelligence",
            branch="CSE",
            semester="S7",
            description="AI syllabus",
        )
        session.add(subj)
        await session.flush()

        doc = AcademicDocument(
            subject_id=subj.id,
            title=f"{code} Syllabus",
            document_type="syllabus",
            file_name="syllabus.pdf",
            storage_path="syllabus.pdf",
            file_url="http://storage/syllabus.pdf",
        )
        session.add(doc)
        await session.flush()

        concepts: list[Concept] = []
        for idx, (mod, topic) in enumerate(
            [
                ("Module 1", "A Star Search"),
                ("Module 1", "Heuristic Admissibility"),
                ("Module 2", "Alpha Beta Pruning"),
                ("Module 2", "Bayesian Networks"),
            ]
        ):
            c = Concept(
                subject_id=subj.id,
                module=mod,
                topic=topic,
                canonical_key=topic.lower(),
            )
            session.add(c)
            concepts.append(c)
        await session.flush()

        if include_pyqs:
            for p_idx in range(n_papers):
                year = 2022 + p_idx
                for c_idx, c in enumerate(concepts):
                    session.add(
                        PyqItem(
                            subject_id=subj.id,
                            source_document_id=doc.id,
                            concept_id=c.id,
                            exam_year=year,
                            exam_session="DEC",
                            part="B",
                            module=c.module,
                            question_no=f"Q{c_idx + 1}",
                            marks=7,
                            question_text=f"Explain {c.topic} ({year}).",
                            review_status="REVIEWED",
                        )
                    )

        await session.commit()
        for c in concepts:
            await session.refresh(c)
        await session.refresh(subj)
        return subj, concepts


def _create_mcq_quiz_sync_fields(
    user_id: uuid.UUID,
    subject_id: uuid.UUID,
    concept_topic: str,
    *,
    quiz_type: str = "KNOWLEDGE_CHECK",
) -> tuple[Quiz, QuizQuestion]:
    quiz = Quiz(
        title=f"{quiz_type} on {concept_topic}",
        description="Test quiz",
        subject_id=subject_id,
        module="Module 1",
        topic=concept_topic,
        quiz_type=quiz_type,
        user_id=user_id,
        status="IN_PROGRESS",
        question_count=1,
        estimated_minutes=5,
        metadata_json={"mode": "SUBJECT_PRACTICE"} if quiz_type == "EXAM_PRACTICE" else None,
    )
    question = QuizQuestion(
        question_order=1,
        question_type="MCQ",
        question_text=f"Which is true about {concept_topic}?",
        options_json=["Option A", "Option B", "Option C", "Option D"],
        correct_answer="Option A",
        explanation="Option A is correct.",
        module="Module 1",
        topic=concept_topic,
    )
    return quiz, question


# ==============================================================================
# Pure Library Tests (app/learner/rewards.py)
# ==============================================================================


def test_rewards_library_has_no_sqlalchemy():
    import ast

    rewards_path = Path(__file__).resolve().parent.parent / "app" / "learner" / "rewards.py"
    tree = ast.parse(rewards_path.read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    assert not any("sqlalchemy" in name.lower() for name in imported)


def test_projected_score_and_module_breakdown():
    t_now = 1700000000.0
    t_exam = t_now + 14 * SECONDS_PER_DAY
    states = {
        "c1": (0.90, 20.0, t_now - 1.0 * SECONDS_PER_DAY),
        "c2": (0.40, 2.0, t_now - 5.0 * SECONDS_PER_DAY),
    }
    weights = [
        ConceptInfo(concept_id="c1", module="Module 1", weight=10.0),
        ConceptInfo(concept_id="c2", module="Module 1", weight=10.0),
        ConceptInfo(concept_id="c3", module="Module 2", weight=20.0),  # unseen
    ]

    total, breakdown = projected_score(states, weights, t_now, t_exam)
    expected_total = (
        10.0 * p_exam(states["c1"], t_now, t_exam)
        + 10.0 * p_exam(states["c2"], t_now, t_exam)
        + 20.0 * p_exam(None, t_now, t_exam)
    )
    assert total == pytest.approx(expected_total, rel=1e-9)
    assert set(breakdown.keys()) == {"Module 1", "Module 2"}
    assert breakdown["Module 1"].available_marks == pytest.approx(20.0)
    assert breakdown["Module 1"].concept_count == 2
    assert breakdown["Module 1"].share == pytest.approx(
        breakdown["Module 1"].projected_marks / 20.0
    )
    assert breakdown["Module 2"].available_marks == pytest.approx(20.0)
    assert breakdown["Module 2"].concept_count == 1


def test_mastery_xp_weight_hints_wrong_and_cap():
    t_now = 1700000000.0
    t_exam = t_now + 14 * SECONDS_PER_DAY
    before = (0.45, 3.0, t_now - 4 * SECONDS_PER_DAY)

    after_clean = m1_step_entry(before, t_now, 1.0, 0)
    after_hint1 = m1_step_entry(before, t_now, 1.0, 1)
    after_hint3 = m1_step_entry(before, t_now, 1.0, 3)
    after_wrong = m1_step_entry(before, t_now, 0.0, 0)

    xp_clean_low_w = mastery_xp(before, after_clean, 4.0, 0, t_now, t_exam, is_correct=True)
    xp_clean_high_w = mastery_xp(before, after_clean, 12.0, 0, t_now, t_exam, is_correct=True)
    xp_hint1 = mastery_xp(before, after_hint1, 12.0, 1, t_now, t_exam, is_correct=True)
    xp_hint3 = mastery_xp(before, after_hint3, 12.0, 3, t_now, t_exam, is_correct=True)
    xp_wrong = mastery_xp(before, after_wrong, 12.0, 0, t_now, t_exam, is_correct=False)
    xp_wrong_inferred = mastery_xp(before, after_wrong, 12.0, 0, t_now, t_exam)
    xp_zero_w = mastery_xp(before, after_clean, 0.0, 0, t_now, t_exam, is_correct=True)

    assert 1 <= xp_clean_low_w <= 20
    assert xp_clean_high_w > xp_clean_low_w
    assert xp_clean_high_w > xp_hint1 > xp_hint3 >= 0
    assert xp_wrong == 0
    assert xp_wrong_inferred == 0
    assert xp_zero_w == 0

    assert apply_daily_xp_cap(30, 0, daily_cap=100) == 30
    assert apply_daily_xp_cap(30, 85, daily_cap=100) == 15
    assert apply_daily_xp_cap(30, 100, daily_cap=100) == 0
    assert apply_daily_xp_cap(-5, 0, daily_cap=100) == 0


def test_review_day_and_streak_freezes():
    t_day = 1700000000.0
    strong_state = {"easy": (0.98, 40.0, t_day - 0.1 * SECONDS_PER_DAY)}
    due_state = {"hard": (0.50, 2.0, t_day - 5.0 * SECONDS_PER_DAY)}

    assert m1_predict_entry(strong_state["easy"], t_day) >= 0.8
    assert m1_predict_entry(due_state["hard"], t_day) < 0.8

    ev_easy = AnswerObs("s", "easy", t_day, 1.0, True, 0, "QUIZ", "DETERMINISTIC")
    ev_hard = AnswerObs("s", "hard", t_day + 60.0, 1.0, True, 0, "QUIZ", "DETERMINISTIC")

    assert review_day([], strong_state) is False
    assert review_day([ev_easy], strong_state) is False
    assert review_day([ev_easy, ev_hard], {**strong_state, **due_state}) is True

    # 7 consecutive review days -> earn 1 freeze; 14 -> earn 2; 21 -> capped at 2
    d0 = date(2026, 11, 1)
    days_7 = [d0 + timedelta(days=i) for i in range(7)]
    st7 = compute_review_streak(days_7, as_of_date=days_7[-1])
    assert st7.current_streak == 7
    assert st7.freezes_earned == 1
    assert st7.freezes_available == 1
    assert st7.freezes_used == 0

    days_21 = [d0 + timedelta(days=i) for i in range(21)]
    st21 = compute_review_streak(days_21, as_of_date=days_21[-1])
    assert st21.current_streak == 21
    assert st21.freezes_earned == 2
    assert st21.freezes_available == 2

    # Missing 1 day after earning 1 freeze preserves streak and consumes freeze
    days_with_skip = days_7 + [d0 + timedelta(days=8)]
    st_skip = compute_review_streak(days_with_skip, as_of_date=days_with_skip[-1])
    assert st_skip.current_streak == 8
    assert st_skip.freezes_used == 1
    assert st_skip.freezes_available == 0

    # Missing 2 days with only 1 freeze resets streak
    days_break = days_7 + [d0 + timedelta(days=9)]
    st_break = compute_review_streak(days_break, as_of_date=days_break[-1])
    assert st_break.current_streak == 1
    assert st_break.freezes_available == 1

    # End-to-end from events across multiple days
    evts = [
        AnswerObs("s", f"c_{i}", float(datetime(2026, 11, 1 + i, 10, tzinfo=timezone.utc).timestamp()), 1.0, True, 0, "QUIZ", "DETERMINISTIC")
        for i in range(7)
    ]
    st_evts = compute_review_streak_from_events(evts, as_of_date=date(2026, 11, 7))
    assert st_evts.current_streak == 7
    assert st_evts.freezes_available == 1


def test_calibration_with_and_without_enough_ratings():
    few = [RatedAnswer(confidence=5, is_correct=True, t=float(i)) for i in range(19)]
    assert calibration(few, n=20) is None

    # First 5 terrible ratings, followed by 20 perfectly calibrated ratings -> only last 20 count
    mixed = [RatedAnswer(confidence=5, is_correct=False, t=float(i)) for i in range(5)] + [
        RatedAnswer(confidence=(5 if i % 2 == 0 else 1), is_correct=(i % 2 == 0), t=float(10 + i))
        for i in range(20)
    ]
    assert calibration(mixed, n=20) == pytest.approx(1.0)

    # All confidence=3 (p=0.5) -> Brier = 0.25 -> score = 0.75
    neutral = [RatedAnswer(confidence=3, is_correct=(i % 2 == 0), t=float(i)) for i in range(20)]
    assert calibration(neutral, n=20) == pytest.approx(0.75)


def test_badge_rules_at_and_just_under_thresholds():
    t_now = 1700000000.0
    th = RewardThresholds()

    # 1. CONCEPT_MASTERED: m >= 0.9, recall >= 0.8, n >= 5
    assert is_concept_mastered(0.90, 0.80, 5, thresholds=th) is True
    assert is_concept_mastered(0.899, 0.80, 5, thresholds=th) is False
    assert is_concept_mastered(0.90, 0.799, 5, thresholds=th) is False
    assert is_concept_mastered(0.90, 0.80, 4, thresholds=th) is False

    # 2. COMEBACK: post-practice recall fell < 0.5 then recovered >= 0.8
    # Unseen prior (0.375 < 0.5) followed by smooth rise must NOT count
    smooth_rise = [
        AnswerObs("s", "c1", t_now + i * 3600.0, 1.0, True, 0, "QUIZ", "DETERMINISTIC")
        for i in range(5)
    ]
    assert has_comeback({"c1": smooth_rise}, t_now=t_now + 6 * 3600.0, thresholds=th) is False

    # Practice -> wrong answers push recall < 0.5 -> recover >= 0.8 -> COMEBACK!
    dip_then_recover = [
        AnswerObs("s", "c1", t_now, 1.0, True, 0, "QUIZ", "DETERMINISTIC"),
        AnswerObs("s", "c1", t_now + 100.0, 0.0, False, 0, "QUIZ", "DETERMINISTIC"),
        AnswerObs("s", "c1", t_now + 200.0, 0.0, False, 0, "QUIZ", "DETERMINISTIC"),
        AnswerObs("s", "c1", t_now + 300.0, 0.0, False, 0, "QUIZ", "DETERMINISTIC"),
        AnswerObs("s", "c1", t_now + 400.0, 1.0, True, 0, "QUIZ", "DETERMINISTIC"),
        AnswerObs("s", "c1", t_now + 500.0, 1.0, True, 0, "QUIZ", "DETERMINISTIC"),
        AnswerObs("s", "c1", t_now + 600.0, 1.0, True, 0, "QUIZ", "DETERMINISTIC"),
        AnswerObs("s", "c1", t_now + 700.0, 1.0, True, 0, "QUIZ", "DETERMINISTIC"),
    ]
    assert has_comeback({"c1": dip_then_recover}, t_now=t_now + 800.0, thresholds=th) is True

    # Just under recovery threshold (stop after 1 correct -> recall < 0.8)
    dip_no_recover = dip_then_recover[:5]
    assert has_comeback({"c1": dip_no_recover}, t_now=t_now + 450.0, thresholds=th) is False

    # 3. CALIBRATED: score >= 0.80 over 20 rated answers
    at_thresh = [(0.80, True)] * 16 + [(0.20, False)] * 4  # Brier = 0.2^2 = 0.04 -> 0.96
    # Exact boundary: 0_to_1 scale with error^2 = 0.20 -> score = 0.80 vs 0.21 -> 0.79
    err_at = [(1.0 - (0.20 ** 0.5), True)] * 20
    err_just_under = [(1.0 - (0.21 ** 0.5), True)] * 20
    assert is_calibrated(err_at, thresholds=th, confidence_scale="0_to_1") is True
    assert is_calibrated(err_just_under, thresholds=th, confidence_scale="0_to_1") is False

    # 4. MODULE_READY: share >= 0.70
    assert has_module_ready(
        {"Module 1": ModuleScoreBreakdown("Module 1", 7.0, 10.0, 0.70, 2)}, thresholds=th
    ) is True
    assert has_module_ready(
        {"Module 1": ModuleScoreBreakdown("Module 1", 6.99, 10.0, 0.699, 2)}, thresholds=th
    ) is False

    # Combined evaluator
    earned = evaluate_mastery_badges(
        states={"c1": (0.95, 20.0, t_now)},
        event_counts={"c1": 5},
        events_by_concept={"c1": dip_then_recover},
        module_breakdown={"Module 1": ModuleScoreBreakdown("Module 1", 8.0, 10.0, 0.80, 1)},
        rated_events=at_thresh,
        t_now=t_now,
        thresholds=th,
        confidence_scale="0_to_1",
    )
    assert set(earned) == {
        BADGE_CONCEPT_MASTERED,
        BADGE_COMEBACK,
        BADGE_CALIBRATED,
        BADGE_MODULE_READY,
    }


def test_anti_farming_simulation_expectations():
    res = simulate_anti_farming()
    assert res["scheduler_due"].xp_uncapped > res["repeat_easy"].xp_uncapped * 5
    assert res["scheduler_due"].xp_uncapped > res["max_hints"].xp_uncapped * 3
    assert res["scheduler_due"].projected_score_gain > res["repeat_easy"].projected_score_gain
    assert res["scheduler_due"].projected_score_gain > res["max_hints"].projected_score_gain


# ==============================================================================
# Service & API Integration Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_mastery_endpoint_returns_404_when_flag_off(async_client: AsyncClient):
    _, token = await _create_student("flag_off_user", "flagoff@example.com")
    subj, _ = await _seed_subject_with_concepts_and_pyqs()

    resp = await async_client.get(
        f"/api/v1/adaptive/mastery?subject_id={subj.id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_on_answer_logged_idempotent_daily_cap_and_flag_off():
    user, _ = await _create_student("idem_mastery", "idem_m@example.com")
    subj, concepts = await _seed_subject_with_concepts_and_pyqs()

    async with async_session_factory() as session:
        ae = AnswerEvent(
            id=uuid.uuid4(),
            user_id=user.id,
            subject_id=subj.id,
            concept_id=concepts[0].id,
            source="QUIZ",
            score=1.0,
            is_correct=True,
            hints_used=0,
            grader="DETERMINISTIC",
            created_at=datetime.now(timezone.utc),
        )
        session.add(ae)
        await session.flush()

        # Flag OFF -> zero side effects
        off_res = await mastery_gamification.on_answer_logged(
            session, user.id, ae, settings=Settings(ENABLE_MASTERY_GAMIFICATION=False)
        )
        assert off_res is None

        # Flag ON -> awards once, retry is idempotent
        cfg_on = Settings(ENABLE_MASTERY_GAMIFICATION=True, MASTERY_DAILY_XP_CAP=100)
        xp1 = await mastery_gamification.on_answer_logged(session, user.id, ae, settings=cfg_on)
        xp2 = await mastery_gamification.on_answer_logged(session, user.id, ae, settings=cfg_on)
        assert xp1 is not None and xp1 > 0
        assert xp2 == 0

        # Daily cap enforcement: set cap = xp1 + 2, log another concept answer
        ae2 = AnswerEvent(
            id=uuid.uuid4(),
            user_id=user.id,
            subject_id=subj.id,
            concept_id=concepts[1].id,
            source="QUIZ",
            score=1.0,
            is_correct=True,
            hints_used=0,
            grader="DETERMINISTIC",
            created_at=datetime.now(timezone.utc) + timedelta(seconds=10),
        )
        session.add(ae2)
        await session.flush()

        cfg_capped = Settings(ENABLE_MASTERY_GAMIFICATION=True, MASTERY_DAILY_XP_CAP=xp1 + 2)
        xp3 = await mastery_gamification.on_answer_logged(session, user.id, ae2, settings=cfg_capped)
        assert xp3 is not None and xp3 <= 2

        await session.commit()

        tx_count = (
            await session.execute(
                select(func.count(PointTransaction.id)).where(
                    PointTransaction.user_id == user.id,
                    PointTransaction.category == "MASTERY",
                    PointTransaction.reference_id == ae.id,
                )
            )
        ).scalar_one()
        assert tx_count == 1


@pytest.mark.asyncio
async def test_hook_failure_does_not_break_submission(async_client: AsyncClient, monkeypatch):
    user, token = await _create_student("hook_fail_user", "hookfail@example.com")
    subj, concepts = await _seed_subject_with_concepts_and_pyqs()

    async with async_session_factory() as session:
        quiz, q = _create_mcq_quiz_sync_fields(user.id, subj.id, concepts[0].topic)
        quiz.questions.append(q)
        session.add(quiz)
        await session.commit()
        quiz_id = quiz.id
        q_id = q.id

    monkeypatch.setenv("ENABLE_MASTERY_GAMIFICATION", "true")
    get_settings.cache_clear()
    try:
        from app.services.quiz import get_quiz_service
        get_quiz_service().settings = get_settings()

        with patch(
            "app.services.mastery_gamification.on_answer_logged",
            side_effect=RuntimeError("simulated mastery failure"),
        ):
            resp = await async_client.post(
                f"/api/v1/quizzes/{quiz_id}/submit",
                headers={"Authorization": f"Bearer {token}"},
                json={"answers": [{"question_id": str(q_id), "answer": "Option A"}]},
            )
        assert resp.status_code == 200
        assert resp.json()["correct_answers"] == 1
    finally:
        monkeypatch.delenv("ENABLE_MASTERY_GAMIFICATION", raising=False)
        get_settings.cache_clear()
        from app.services.quiz import get_quiz_service
        get_quiz_service().settings = get_settings()


@pytest.mark.asyncio
async def test_old_and_new_submit_shapes_and_byte_identical_responses(
    async_client: AsyncClient, monkeypatch
):
    subj, concepts = await _seed_subject_with_concepts_and_pyqs()

    async def _run_quiz_submit(username: str, email: str, flag_on: bool, with_telemetry: bool) -> tuple[bytes, uuid.UUID, uuid.UUID]:
        user, token = await _create_student(username, email)
        fixed_q_id = uuid.UUID("11111111-1111-1111-1111-111111111111") if not flag_on else uuid.UUID("22222222-2222-2222-2222-222222222222")
        async with async_session_factory() as session:
            quiz, q = _create_mcq_quiz_sync_fields(user.id, subj.id, concepts[0].topic)
            quiz.id = uuid.uuid4()
            q.id = fixed_q_id
            quiz.questions.append(q)
            session.add(quiz)
            await session.commit()
            quiz_id = quiz.id

        monkeypatch.setenv("ENABLE_MASTERY_GAMIFICATION", "true" if flag_on else "false")
        get_settings.cache_clear()
        from app.services.quiz import get_quiz_service
        get_quiz_service().settings = get_settings()

        ans_payload = {"question_id": str(fixed_q_id), "answer": "Option A"}
        if with_telemetry:
            ans_payload.update({"confidence": 4, "response_ms": 3450, "hints_used": 1})

        resp = await async_client.post(
            f"/api/v1/quizzes/{quiz_id}/submit",
            headers={"Authorization": f"Bearer {token}"},
            json={"answers": [ans_payload]},
        )
        assert resp.status_code == 200
        return resp.content, user.id, fixed_q_id

    try:
        # 1. Byte-identical quiz response with flag off vs flag on
        raw_off, u_off, q_off_id = await _run_quiz_submit("byte_off", "byte_off@example.com", False, False)
        raw_on, u_on, q_on_id = await _run_quiz_submit("byte_on", "byte_on@example.com", True, True)
        import json
        d_off = json.loads(raw_off)
        d_on = json.loads(raw_on)
        assert set(d_off.keys()) == set(d_on.keys())
        # Normalize only per-run random UUIDs & unlocked_at timestamps inside legacy badges
        for d in (d_off, d_on):
            d["attempt_id"] = "ATTEMPT_UUID"
            d["quiz_id"] = "QUIZ_UUID"
            for r in d["results"]:
                r["question_id"] = "QUESTION_UUID"
            for b in d.get("newly_unlocked_badges", []):
                if isinstance(b, dict) and "unlocked_at" in b:
                    b["unlocked_at"] = "TS"
        assert json.dumps(d_off, sort_keys=True) == json.dumps(d_on, sort_keys=True)

        # Flag off produced zero MASTERY transactions
        async with async_session_factory() as session:
            off_mastery_cnt = (
                await session.execute(
                    select(func.count(PointTransaction.id)).where(
                        PointTransaction.user_id == u_off,
                        PointTransaction.category == "MASTERY",
                    )
                )
            ).scalar_one()
            assert off_mastery_cnt == 0

            # New shape stored confidence, response_ms, hints_used into answer_events
            ae_on = (
                await session.execute(
                    select(AnswerEvent).where(AnswerEvent.user_id == u_on)
                )
            ).scalar_one()
            assert ae_on.confidence == 4
            assert ae_on.response_ms == 3450
            assert ae_on.hints_used == 1

            # Old shape defaulted cleanly
            ae_off = (
                await session.execute(
                    select(AnswerEvent).where(AnswerEvent.user_id == u_off)
                )
            ).scalar_one()
            assert ae_off.confidence is None
            assert ae_off.response_ms is None
            assert ae_off.hints_used == 0

        # 2. Exam practice submit (new shape + flag on vs off)
        u_ep, t_ep = await _create_student("ep_shape", "ep_shape@example.com")
        async with async_session_factory() as session:
            ep_quiz, ep_q = _create_mcq_quiz_sync_fields(
                u_ep.id, subj.id, concepts[1].topic, quiz_type="EXAM_PRACTICE"
            )
            ep_quiz.questions.append(ep_q)
            session.add(ep_quiz)
            await session.commit()
            ep_id, ep_qid = ep_quiz.id, ep_q.id

        ep_resp = await async_client.post(
            f"/api/v1/exam-practice/{ep_id}/submit",
            headers={"Authorization": f"Bearer {t_ep}"},
            json={
                "answers": [
                    {
                        "question_id": str(ep_qid),
                        "answer": "Option A",
                        "confidence": 5,
                        "response_ms": 2100,
                        "hints_used": 0,
                    }
                ]
            },
        )
        assert ep_resp.status_code == 200
        async with async_session_factory() as session:
            ep_ae = (
                await session.execute(
                    select(AnswerEvent).where(AnswerEvent.user_id == u_ep.id)
                )
            ).scalar_one()
            assert ep_ae.confidence == 5
            assert ep_ae.response_ms == 2100
            assert ep_ae.hints_used == 0

        # 3. Daily task verification submit (new shape)
        u_dt, t_dt = await _create_student("dt_shape", "dt_shape@example.com")
        async with async_session_factory() as session:
            dt_quiz, dt_q = _create_mcq_quiz_sync_fields(
                u_dt.id, subj.id, concepts[2].topic, quiz_type="DAILY_TASK_VERIFICATION"
            )
            dt_quiz.questions.append(dt_q)
            session.add(dt_quiz)
            await session.flush()

            task = DailyTask(
                user_id=u_dt.id,
                subject_id=subj.id,
                title="Verify Alpha Beta Pruning",
                description="Complete verification test for Alpha Beta Pruning.",
                task_type="QUIZ",
                module="Module 2",
                topic=concepts[2].topic,
                status="PENDING",
                estimated_minutes=10,
                metadata_json={"verification_quiz_id": str(dt_quiz.id)},
            )
            session.add(task)
            await session.commit()
            task_id, dt_qid = task.id, dt_q.id

        from app.services.daily_task import get_daily_task_service
        get_daily_task_service().settings = get_settings()
        dt_resp = await async_client.post(
            f"/api/v1/daily-tasks/{task_id}/verification/submit",
            headers={"Authorization": f"Bearer {t_dt}"},
            json={
                "answers": [
                    {
                        "question_id": str(dt_qid),
                        "answer": "Option A",
                        "confidence": 3,
                        "response_ms": 4800,
                        "hints_used": 2,
                    }
                ]
            },
        )
        assert dt_resp.status_code == 200
        async with async_session_factory() as session:
            dt_ae = (
                await session.execute(
                    select(AnswerEvent).where(AnswerEvent.user_id == u_dt.id)
                )
            ).scalar_one()
            assert dt_ae.confidence == 3
            assert dt_ae.response_ms == 4800
            assert dt_ae.hints_used == 2
    finally:
        monkeypatch.delenv("ENABLE_MASTERY_GAMIFICATION", raising=False)
        get_settings.cache_clear()
        from app.services.quiz import get_quiz_service
        from app.services.daily_task import get_daily_task_service
        get_quiz_service().settings = get_settings()
        get_daily_task_service().settings = get_settings()


@pytest.mark.asyncio
async def test_mastery_summary_endpoint_reliability_and_populated(
    async_client: AsyncClient, monkeypatch
):
    user, token = await _create_student("summary_user", "summary@example.com")
    subj_weighted, concepts_w = await _seed_subject_with_concepts_and_pyqs(code="CST401", include_pyqs=True)
    subj_unweighted, _ = await _seed_subject_with_concepts_and_pyqs(code="CST402", include_pyqs=False)

    monkeypatch.setenv("ENABLE_MASTERY_GAMIFICATION", "true")
    get_settings.cache_clear()
    try:
        # 1. No PYQ weights -> reliability == "no_weights", projected_score is None
        r_no_w = await async_client.get(
            f"/api/v1/adaptive/mastery?subject_id={subj_unweighted.id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_no_w.status_code == 200
        d_no_w = r_no_w.json()
        assert d_no_w["reliability"] == "no_weights"
        assert d_no_w["projected_score"] is None
        assert d_no_w["per_module"] == []

        # 2. Thin evidence (< 20 events) -> reliability == "insufficient_evidence", projected_score is None
        async with async_session_factory() as session:
            now = datetime.now(timezone.utc)
            for i in range(5):
                session.add(
                    AnswerEvent(
                        user_id=user.id,
                        subject_id=subj_weighted.id,
                        concept_id=concepts_w[i % len(concepts_w)].id,
                        source="QUIZ",
                        score=1.0,
                        is_correct=True,
                        confidence=4,
                        grader="DETERMINISTIC",
                        created_at=now - timedelta(days=5 - i),
                    )
                )
            await session.commit()

        r_thin = await async_client.get(
            f"/api/v1/adaptive/mastery?subject_id={subj_weighted.id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_thin.status_code == 200
        d_thin = r_thin.json()
        assert d_thin["reliability"] == "insufficient_evidence"
        assert d_thin["projected_score"] is None
        assert d_thin["per_module"] == []
        assert d_thin["calibration"] is None
        assert d_thin["rated_answers_count"] == 5

        # 3. Sufficient evidence (>= 20 events & >= 20 rated answers) -> reliability == "ok"
        async with async_session_factory() as session:
            now = datetime.now(timezone.utc)
            for i in range(18):
                ae = AnswerEvent(
                    id=uuid.uuid4(),
                    user_id=user.id,
                    subject_id=subj_weighted.id,
                    concept_id=concepts_w[i % len(concepts_w)].id,
                    source="QUIZ",
                    score=1.0,
                    is_correct=True,
                    confidence=5,
                    grader="DETERMINISTIC",
                    created_at=now - timedelta(hours=20 - i),
                )
                session.add(ae)
                await session.flush()
                await mastery_gamification.on_answer_logged(
                    session, user.id, ae, settings=get_settings()
                )
            await session.commit()

        r_ok = await async_client.get(
            f"/api/v1/adaptive/mastery?subject_id={subj_weighted.id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_ok.status_code == 200
        d_ok = r_ok.json()
        assert d_ok["reliability"] == "ok"
        assert d_ok["projected_score"] is not None
        assert d_ok["available_marks"] > 0
        assert len(d_ok["per_module"]) == 2
        assert d_ok["streak"]["current_streak"] >= 1
        assert d_ok["calibration"] is not None
        assert d_ok["calibration"]["rated_count"] == 23
        assert d_ok["calibration"]["score"] >= 0.80
        assert d_ok["mastery_xp_total"] > 0
        assert any(b["id"] == "CALIBRATED" for b in d_ok["recent_badges"])
    finally:
        monkeypatch.delenv("ENABLE_MASTERY_GAMIFICATION", raising=False)
        get_settings.cache_clear()
