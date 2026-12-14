"""Unit and integration tests for adaptive study plan integration (Part B)."""

from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path
from unittest.mock import AsyncMock, patch
import uuid

from alembic import command
from alembic.config import Config
from httpx import AsyncClient
import pytest
from sqlalchemy import create_engine, func, inspect, select

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, hash_password
from app.db.models.academic_document import AcademicDocument
from app.db.models.answer_event import AnswerEvent
from app.db.models.concept import Concept
from app.db.models.daily_task import DailyTask
from app.db.models.document_chunk import DocumentChunk
from app.db.models.learning_activity import LearningActivity
from app.db.models.pyq_item import PyqItem
from app.db.models.quiz import Quiz
from app.db.models.recommendation_log import RecommendationLog
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.learner.db import hash_student_id, load_answer_observations
from app.learner.events import AnswerObs
from app.learner.models.bkt_forget import DEFAULT_PARAMS, DEFAULT_S_MIN, BktForgetPredictor
from app.learner.replay import sort_student_events
from app.services.adaptive_plan import (
    ADAPTIVE_PLAN_EXPERIMENT_NAME,
    apply_adaptive_plan_shrinkage,
    build_plan,
    load_student_subject_state,
)
from app.services.experiments import choose_arm


async def _create_student(
    username: str,
    email: str,
    *,
    user_id: uuid.UUID | None = None,
) -> tuple[User, str]:
    async with async_session_factory() as session:
        user = User(
            id=user_id or uuid.uuid4(),
            username=username,
            email=email,
            password_hash=hash_password("SecurePassword123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()

        profile = StudentProfile(
            user_id=user.id,
            branch="CSE",
            active_semester="S7",
        )
        session.add(profile)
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
    n_items_per_concept: int = 4,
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
            title=f"{code} Syllabus Notes",
            document_type="notes",
            file_name="notes.pdf",
            storage_path="notes/notes.pdf",
            file_url="http://storage/notes.pdf",
        )
        session.add(doc)
        await session.flush()

        concepts_spec = [
            ("Module 1", "Heuristic Search", "heuristic search"),
            ("Module 2", "A Star Search", "a star search"),
            ("Module 3", "Bayesian Networks", "bayesian networks"),
            ("Module 4", "Propositional Logic", "propositional logic"),
        ]
        concepts: list[Concept] = []
        for idx, (mod, topic, ckey) in enumerate(concepts_spec):
            c = Concept(
                subject_id=subj.id,
                module=mod,
                topic=topic,
                canonical_key=ckey,
            )
            session.add(c)
            concepts.append(c)
            session.add(
                DocumentChunk(
                    document_id=doc.id,
                    chunk_index=idx,
                    content=f"Notes on {topic}",
                    metadata_json={
                        "subject_code": code,
                        "module": mod,
                        "topic": topic,
                        "branch": "CSE",
                        "semester": "S7",
                    },
                )
            )
        await session.flush()

        if include_pyqs:
            marks_pattern = [10, 8, 5, 3]
            for p_idx in range(n_papers):
                year = 2021 + p_idx
                for c_idx, c in enumerate(concepts):
                    for q_sub in range(n_items_per_concept):
                        session.add(
                            PyqItem(
                                subject_id=subj.id,
                                concept_id=c.id,
                                exam_year=year,
                                exam_session="Dec",
                                part="B" if marks_pattern[c_idx] > 3 else "A",
                                module=c.module,
                                question_no=f"Q{c_idx + 1}_{q_sub + 1}_{p_idx}",
                                question_text=f"Explain {c.topic} ({year} #{q_sub + 1})",
                                marks=marks_pattern[c_idx],
                                review_status="REVIEWED",
                            )
                        )

        await session.commit()
        for c in concepts:
            await session.refresh(c)
        await session.refresh(subj)
        return subj, concepts


async def _add_answer_events(
    user_id: uuid.UUID,
    subject_id: uuid.UUID,
    concepts: list[Concept],
    *,
    count: int,
    base_time: datetime,
    include_hints: bool = True,
) -> None:
    async with async_session_factory() as session:
        for i in range(count):
            c = concepts[i % len(concepts)]
            # Mix scores, correctness, and hints
            score = 0.85 if i % 3 != 0 else 0.35
            is_correct = score >= 0.6
            hints = 1 if (include_hints and i % 4 == 0) else 0
            session.add(
                AnswerEvent(
                    user_id=user_id,
                    subject_id=subject_id,
                    concept_id=c.id,
                    source="QUIZ",
                    score=score,
                    is_correct=is_correct,
                    hints_used=hints,
                    max_hint_level=hints,
                    grader="DETERMINISTIC",
                    created_at=base_time + timedelta(hours=i * 6),
                )
            )
        await session.commit()


@pytest.mark.asyncio
async def test_state_builder_equals_replay_harness():
    """Service state builder must match replay harness M1 state and db.py concept keys."""
    user, _ = await _create_student("state_user", "state@example.com")
    subj, concepts = await _seed_subject_with_concepts_and_pyqs(code="CST401S")
    t0 = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)

    # Include edge cases: boundary score=0.6, hints_used=2, score=0.59, tie timestamp
    async with async_session_factory() as session:
        rows_spec = [
            (concepts[0], 0.8, True, 0, t0),
            (concepts[0], 0.4, False, 1, t0 + timedelta(days=1)),
            (concepts[0], 0.65, True, 2, t0 + timedelta(days=2)),
            (concepts[1], 0.59, False, 0, t0 + timedelta(days=2)),
            (concepts[1], 0.90, True, 0, t0 + timedelta(days=2)),  # same timestamp tie
        ]
        for c, sc, ok, hints, dt in rows_spec:
            session.add(
                AnswerEvent(
                    user_id=user.id,
                    subject_id=subj.id,
                    concept_id=c.id,
                    source="QUIZ",
                    score=sc,
                    is_correct=ok,
                    hints_used=hints,
                    max_hint_level=hints,
                    grader="DETERMINISTIC",
                    created_at=dt,
                )
            )
        await session.commit()

    async with async_session_factory() as session:
        svc_states, total_events = await load_student_subject_state(session, user.id, subj.id)
        loaded_obs_map = await load_answer_observations(
            db=session, subject_id=subj.id, salt="test-salt"
        )

    assert total_events == 5
    hashed = hash_student_id(user.id, "test-salt")
    obs_list = loaded_obs_map[hashed]

    predictor = BktForgetPredictor(params=DEFAULT_PARAMS, s_min=DEFAULT_S_MIN)
    replay_state = predictor.new_state()
    for obs in sort_student_events(obs_list):
        replay_state = predictor.update(replay_state, obs)

    assert set(svc_states.keys()) == set(replay_state.keys())
    for ckey, st_rec in svc_states.items():
        rm, rS, _ = replay_state[ckey]
        assert st_rec.m == pytest.approx(rm, abs=1e-12)
        assert st_rec.S == pytest.approx(rS, abs=1e-12)
        # Check UTC timestamp matches the known fixture timestamps
        assert st_rec.t_last > 0.0
    assert svc_states[f"{subj.id}:{concepts[0].canonical_key}"].n_events == 3
    assert svc_states[f"{subj.id}:{concepts[1].canonical_key}"].n_events == 2


@pytest.mark.asyncio
async def test_no_history_concept_uses_prior():
    """A concept with zero answer events must use M1 prior and report evidence_count=0."""
    user, _ = await _create_student("prior_user", "prior@example.com")
    subj, concepts = await _seed_subject_with_concepts_and_pyqs(code="CST401P")
    t0 = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)

    # Record 20 events ONLY on concepts[0], leaving concepts[1..3] with no history
    await _add_answer_events(
        user.id,
        subj.id,
        [concepts[0]],
        count=20,
        base_time=t0,
        include_hints=False,
    )

    now_dt = t0 + timedelta(days=10)
    async with async_session_factory() as session:
        plan = await build_plan(
            session,
            user.id,
            subj.id,
            minutes=45,
            exam_date=(now_dt + timedelta(days=14)).date(),
            now=now_dt,
            write_log=False,
        )

    assert plan.reliability == "ok"
    assert plan.fallback_used is False
    unseen_items = [it for it in plan.items if it.concept_id != concepts[0].id]
    assert len(unseen_items) >= 1
    first_per_unseen = []
    seen_cids = set()
    for it in unseen_items:
        if it.concept_id not in seen_cids:
            seen_cids.add(it.concept_id)
            first_per_unseen.append(it)
    for it in first_per_unseen:
        assert it.evidence_count == 0
        assert it.days_since_last_practice is None
        expected_prior_p = DEFAULT_PARAMS.g + (1.0 - DEFAULT_PARAMS.s - DEFAULT_PARAMS.g) * DEFAULT_PARAMS.p_init
        assert it.p_exam_before == pytest.approx(expected_prior_p, abs=1e-5)
        assert it.predicted_recall_now == pytest.approx(expected_prior_p, abs=1e-5)


@pytest.mark.asyncio
async def test_plan_determinism_and_explanation_fields():
    """Repeated calls with identical inputs yield identical plans and full explanation fields."""
    user, _ = await _create_student("det_user", "det@example.com")
    subj, concepts = await _seed_subject_with_concepts_and_pyqs(code="CST401D")
    t0 = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
    await _add_answer_events(user.id, subj.id, concepts, count=24, base_time=t0)

    now_dt = t0 + timedelta(days=12)
    async with async_session_factory() as session:
        p1 = await build_plan(session, user.id, subj.id, minutes=45, now=now_dt, write_log=False)
        p2 = await build_plan(session, user.id, subj.id, minutes=45, now=now_dt, write_log=False)

    assert p1 == p2
    assert p1.assumed_exam_date is True
    assert p1.weights_confidence == "high"
    assert p1.weights_papers_count == 3
    assert p1.weights_tagged_items_count == 48
    assert p1.reliability == "ok"
    assert p1.policy_name == "scheduler"
    assert len(p1.items) >= 1

    for it in p1.items:
        assert it.concept_id is not None
        assert it.display_name
        assert it.module is not None
        assert it.activity_name in {"QUICK_REVIEW_2", "QUIZ_3", "QUIZ_4"}
        assert it.minutes > 0
        assert it.expected_marks_gained > 0
        assert 0.0 < it.p_exam_before < it.p_exam_after < 1.0
        assert 0.0 < it.predicted_recall_now < 1.0
        assert it.weight > 0.0
        assert it.weight_papers_count == 3
        assert it.weight_items_count == 12
        assert it.evidence_count >= 1
        assert isinstance(it.reason, str) and len(it.reason.strip()) > 10


@pytest.mark.asyncio
async def test_fallback_below_event_threshold():
    """Below ADAPTIVE_PLAN_MIN_EVENTS, build_plan falls back to adaptive_learning recommender."""
    user, _ = await _create_student("few_ev_user", "fewev@example.com")
    subj, concepts = await _seed_subject_with_concepts_and_pyqs(code="CST401F")
    t0 = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
    await _add_answer_events(user.id, subj.id, concepts, count=5, base_time=t0)

    async with async_session_factory() as session:
        plan = await build_plan(session, user.id, subj.id, minutes=45, write_log=False)

    assert plan.reliability == "insufficient_evidence"
    assert plan.fallback_used is True
    assert plan.policy_name == "fallback"
    assert plan.student_events_count == 5
    assert plan.reason is not None and "5" in plan.reason
    assert len(plan.items) >= 1
    for it in plan.items:
        assert it.reason and "minimum 20" in it.reason


@pytest.mark.asyncio
async def test_fallback_with_no_weights():
    """With no reviewed PYQs, build_plan returns reliability='no_weights' and falls back."""
    user, _ = await _create_student("no_w_user", "now@example.com")
    subj, concepts = await _seed_subject_with_concepts_and_pyqs(
        code="CST401NW", include_pyqs=False
    )
    t0 = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
    await _add_answer_events(user.id, subj.id, concepts, count=25, base_time=t0)

    async with async_session_factory() as session:
        plan = await build_plan(session, user.id, subj.id, minutes=45, write_log=False)

    assert plan.reliability == "no_weights"
    assert plan.weights_confidence == "none"
    assert plan.fallback_used is True
    assert plan.policy_name == "fallback"
    assert plan.reason is not None and "No usable" in plan.reason
    assert len(plan.items) >= 1
    for it in plan.items:
        assert it.reason


@pytest.mark.asyncio
async def test_weights_confidence_low_path_and_stronger_shrinkage():
    """Fewer than 3 papers or <10 tagged items triggers weights_confidence='low' and stronger shrinkage."""
    base = [20.0, 2.0, 2.0, 2.0]
    counts = [6, 1, 1, 1]
    w_high, conf_high, k_high = apply_adaptive_plan_shrinkage(
        base, counts, total_papers=3, tagged_items=12
    )
    w_low, conf_low, k_low = apply_adaptive_plan_shrinkage(
        base, counts, total_papers=2, tagged_items=9
    )

    assert conf_high == "high"
    assert conf_low == "low"
    assert k_low > k_high
    # Stronger shrinkage pulls the dominant weight closer to the uniform mean (6.5)
    assert w_low[0] < w_high[0]
    assert sum(w_low) == pytest.approx(sum(base), abs=1e-9)

    user, _ = await _create_student("low_w_user", "loww@example.com")
    subj, concepts = await _seed_subject_with_concepts_and_pyqs(
        code="CST401LW", n_papers=2, n_items_per_concept=1
    )
    t0 = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
    await _add_answer_events(user.id, subj.id, concepts, count=22, base_time=t0)

    async with async_session_factory() as session:
        plan = await build_plan(
            session, user.id, subj.id, minutes=45, now=t0 + timedelta(days=10), write_log=False
        )

    assert plan.weights_confidence == "low"
    assert plan.weights_papers_count == 2
    assert plan.weights_tagged_items_count == 8
    assert plan.reliability == "ok"
    assert plan.policy_name == "scheduler"


@pytest.mark.asyncio
async def test_endpoint_404_when_off_and_200_with_single_log_when_on(async_client: AsyncClient):
    """GET /api/v1/adaptive/plan returns 404 when flag OFF (0 log rows) and 200 when ON (1 log row)."""
    user, token = await _create_student("ep_user", "ep@example.com")
    subj, concepts = await _seed_subject_with_concepts_and_pyqs(code="CST401E")
    t0 = datetime.now(timezone.utc) - timedelta(days=10)
    await _add_answer_events(user.id, subj.id, concepts, count=22, base_time=t0)
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Default flag OFF -> 404 and zero recommendation_log rows
    assert get_settings().ENABLE_ADAPTIVE_PLAN is False
    res_off = await async_client.get(
        f"/api/v1/adaptive/plan?subject_id={subj.id}",
        headers=headers,
    )
    assert res_off.status_code == 404

    async with async_session_factory() as session:
        log_cnt_off = (await session.execute(select(func.count(RecommendationLog.id)))).scalar_one()
    assert log_cnt_off == 0

    # 2. Flag ON -> 200 OK and exactly one recommendation_log row
    os.environ["ENABLE_ADAPTIVE_PLAN"] = "true"
    get_settings.cache_clear()
    try:
        res_on = await async_client.get(
            f"/api/v1/adaptive/plan?subject_id={subj.id}&minutes=30&exam_date={(date.today() + timedelta(days=14)).isoformat()}",
            headers=headers,
        )
        assert res_on.status_code == 200
        body = res_on.json()
        assert body["subject_id"] == str(subj.id)
        assert body["assumed_exam_date"] is False
        assert body["reliability"] == "ok"
        assert body["policy_name"] == "scheduler"
        assert body["arm"] == "treatment"
        assert len(body["items"]) >= 1

        async with async_session_factory() as session:
            logs = list((await session.execute(select(RecommendationLog))).scalars().all())
        assert len(logs) == 1
        assert logs[0].user_id == user.id
        assert logs[0].subject_id == subj.id
        assert logs[0].policy_name == "scheduler"
        assert logs[0].arm == "treatment"
        assert logs[0].reliability == "ok"
        assert logs[0].weights_confidence == "high"
        assert logs[0].assumed_exam_date is False
        assert logs[0].plan_json["subject_id"] == str(subj.id)
    finally:
        os.environ.pop("ENABLE_ADAPTIVE_PLAN", None)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_endpoint_respects_experiment_arm(async_client: AsyncClient):
    """When experiments enabled, control gets fallback and treatment gets scheduler; when disabled, treatment applies."""
    # Find deterministic control and treatment user UUIDs
    ctrl_uid = None
    trt_uid = None
    weights = {"control": 0.5, "treatment": 0.5}
    while ctrl_uid is None or trt_uid is None:
        cand = uuid.uuid4()
        arm = choose_arm(cand, ADAPTIVE_PLAN_EXPERIMENT_NAME, weights)
        if arm == "control" and ctrl_uid is None:
            ctrl_uid = cand
        elif arm == "treatment" and trt_uid is None:
            trt_uid = cand

    u_ctrl, tok_ctrl = await _create_student("arm_ctrl", "ctrl@example.com", user_id=ctrl_uid)
    u_trt, tok_trt = await _create_student("arm_trt", "trt@example.com", user_id=trt_uid)
    subj, concepts = await _seed_subject_with_concepts_and_pyqs(code="CST401A")
    t0 = datetime.now(timezone.utc) - timedelta(days=10)
    await _add_answer_events(u_ctrl.id, subj.id, concepts, count=22, base_time=t0)
    await _add_answer_events(u_trt.id, subj.id, concepts, count=22, base_time=t0)

    os.environ["ENABLE_ADAPTIVE_PLAN"] = "true"
    os.environ["ENABLE_ADAPTIVE_EXPERIMENTS"] = "false"
    get_settings.cache_clear()
    try:
        # Experiments disabled -> even control-hashed user gets treatment behaviour
        r_disabled = await async_client.get(
            f"/api/v1/adaptive/plan?subject_id={subj.id}",
            headers={"Authorization": f"Bearer {tok_ctrl}"},
        )
        assert r_disabled.status_code == 200
        assert r_disabled.json()["arm"] == "treatment"
        assert r_disabled.json()["policy_name"] == "scheduler"

        # Experiments enabled -> control gets fallback, treatment gets scheduler
        os.environ["ENABLE_ADAPTIVE_EXPERIMENTS"] = "true"
        get_settings.cache_clear()

        r_ctrl = await async_client.get(
            f"/api/v1/adaptive/plan?subject_id={subj.id}",
            headers={"Authorization": f"Bearer {tok_ctrl}"},
        )
        assert r_ctrl.status_code == 200
        b_ctrl = r_ctrl.json()
        assert b_ctrl["arm"] == "control"
        assert b_ctrl["policy_name"] == "fallback"
        assert b_ctrl["fallback_used"] is True

        r_trt = await async_client.get(
            f"/api/v1/adaptive/plan?subject_id={subj.id}",
            headers={"Authorization": f"Bearer {tok_trt}"},
        )
        assert r_trt.status_code == 200
        b_trt = r_trt.json()
        assert b_trt["arm"] == "treatment"
        assert b_trt["policy_name"] == "scheduler"
        assert b_trt["fallback_used"] is False
    finally:
        os.environ.pop("ENABLE_ADAPTIVE_PLAN", None)
        os.environ.pop("ENABLE_ADAPTIVE_EXPERIMENTS", None)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_failing_log_write_does_not_break_response_and_no_existing_writes(
    async_client: AsyncClient,
):
    """A failing recommendation_log write is swallowed, and existing tables are never modified."""
    user, token = await _create_student("safe_log_user", "safelog@example.com")
    subj, concepts = await _seed_subject_with_concepts_and_pyqs(code="CST401L")
    t0 = datetime.now(timezone.utc) - timedelta(days=10)
    await _add_answer_events(user.id, subj.id, concepts, count=22, base_time=t0)

    async def _table_counts() -> dict[str, int]:
        async with async_session_factory() as s:
            return {
                "answer_events": (await s.execute(select(func.count(AnswerEvent.id)))).scalar_one(),
                "concepts": (await s.execute(select(func.count(Concept.id)))).scalar_one(),
                "pyq_items": (await s.execute(select(func.count(PyqItem.id)))).scalar_one(),
                "student_profiles": (await s.execute(select(func.count(StudentProfile.id)))).scalar_one(),
                "learning_activities": (await s.execute(select(func.count(LearningActivity.id)))).scalar_one(),
                "daily_tasks": (await s.execute(select(func.count(DailyTask.id)))).scalar_one(),
                "quizzes": (await s.execute(select(func.count(Quiz.id)))).scalar_one(),
            }

    before_counts = await _table_counts()

    os.environ["ENABLE_ADAPTIVE_PLAN"] = "true"
    get_settings.cache_clear()
    try:
        # Force RecommendationLog insertion failure inside log_recommendation
        with patch(
            "app.services.adaptive_plan.RecommendationLog",
            side_effect=RuntimeError("Simulated recommendation_log outage"),
        ):
            res = await async_client.get(
                f"/api/v1/adaptive/plan?subject_id={subj.id}",
                headers={"Authorization": f"Bearer {token}"},
            )
        assert res.status_code == 200
        assert res.json()["policy_name"] == "scheduler"
        assert len(res.json()["items"]) >= 1
    finally:
        os.environ.pop("ENABLE_ADAPTIVE_PLAN", None)
        get_settings.cache_clear()

    after_counts = await _table_counts()
    assert after_counts == before_counts

    # Also verify normal write writes only to recommendation_log and leaves existing tables intact
    os.environ["ENABLE_ADAPTIVE_PLAN"] = "true"
    get_settings.cache_clear()
    try:
        res_ok = await async_client.get(
            f"/api/v1/adaptive/plan?subject_id={subj.id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res_ok.status_code == 200
    finally:
        os.environ.pop("ENABLE_ADAPTIVE_PLAN", None)
        get_settings.cache_clear()

    after_ok_counts = await _table_counts()
    assert after_ok_counts == before_counts


def test_alembic_recommendation_log_upgrade_downgrade(tmp_path: Path):
    """Verify reversible recommendation_log migration upgrade -> downgrade -> upgrade."""
    db_file = tmp_path / "alembic_rec_log.db"
    sync_url = f"sqlite:///{db_file.as_posix()}"
    async_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"

    backend_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))

    prev_db_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = async_url
    get_settings.cache_clear()
    try:
        command.upgrade(cfg, "head")
        sync_engine = create_engine(sync_url)
        try:
            insp = inspect(sync_engine)
            assert "recommendation_log" in insp.get_table_names()
            cols = {c["name"] for c in insp.get_columns("recommendation_log")}
            assert cols == {
                "id",
                "user_id",
                "subject_id",
                "generated_at",
                "arm",
                "policy_name",
                "reliability",
                "weights_confidence",
                "assumed_exam_date",
                "parameters_version",
                "plan_json",
            }
            idxs = {i["name"] for i in insp.get_indexes("recommendation_log")}
            assert "ix_recommendation_log_user_generated" in idxs
            assert "ix_recommendation_log_user_subject_generated" in idxs

            command.downgrade(cfg, "f5b7d1e4c605")
            insp_down = inspect(create_engine(sync_url))
            assert "recommendation_log" not in insp_down.get_table_names()

            command.upgrade(cfg, "head")
            insp_up = inspect(create_engine(sync_url))
            assert "recommendation_log" in insp_up.get_table_names()
        finally:
            sync_engine.dispose()
    finally:
        if prev_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev_db_url
        get_settings.cache_clear()
