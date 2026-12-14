"""Comprehensive tests for Part B: reviewed question bank, lifecycle, freeze immutability, capture hooks, migration, and item stats."""

import ast
import csv
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings, get_settings
from app.core.security import hash_password
from app.db.models.academic_document import AcademicDocument
from app.db.models.answer_event import AnswerEvent
from app.db.models.concept import Concept
from app.db.models.document_chunk import DocumentChunk
from app.db.models.pyq_item import PyqItem
from app.db.models.question_bank_item import QuestionBankItem
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.learner.items import ItemOutcome, compute_item_stats, empirical_bayes_rate, wilson_interval
from app.services.llm.mock import MockLLMProvider
from app.services.llm.service import LLMService
from app.services.question_bank import (
    DuplicateItemError,
    FrozenItemError,
    apply_review_decision,
    capture_draft,
    freeze_heldout_set,
    freeze_item,
    hash_reviewer_id,
    list_candidates,
    normalise_and_hash,
    select_items,
    unfreeze_item,
    update_bank_item,
)
from app.services.quiz import QuizService
from scripts.bank_export_drafts import export_drafts_to_csv
from scripts.bank_freeze_heldout import run_freeze_heldout
from scripts.bank_from_pyq import import_bank_from_pyq
from scripts.bank_import_reviews import import_reviews_from_csv
from scripts.bank_item_stats import format_item_stats_table, load_and_compute_item_stats


async def _seed_user_subject_doc(suffix: str) -> tuple[User, Subject, AcademicDocument, Concept]:
    async with async_session_factory() as session:
        user = User(
            username=f"qb_user_{suffix}",
            email=f"qb_{suffix}@ktu.edu.in",
            password_hash=hash_password("SecurePass123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()

        session.add(StudentProfile(user_id=user.id, branch="CSE", active_semester="S7"))

        subj = Subject(
            code=f"QB{suffix.upper()}"[:20],
            name=f"Subject {suffix}",
            branch="CSE",
            semester="S7",
            description="Test subject",
        )
        session.add(subj)
        await session.flush()

        doc = AcademicDocument(
            subject_id=subj.id,
            title=f"Notes {suffix}",
            document_type="notes",
            file_name="notes.pdf",
            storage_path=f"notes/{suffix}.pdf",
            file_url="http://storage/notes.pdf",
        )
        session.add(doc)
        await session.flush()

        chunk = DocumentChunk(
            document_id=doc.id,
            chunk_index=0,
            content=(
                "Breadth First Search (BFS) explores graph vertices level by level using a FIFO queue. "
                "Depth First Search (DFS) uses a stack or recursion to traverse deep paths first."
            ),
            metadata_json={
                "subject_code": subj.code,
                "module": "Module 1",
                "topic": "Graph Traversal",
                "branch": "CSE",
                "semester": "S7",
            },
        )
        session.add(chunk)

        concept = Concept(
            subject_id=subj.id,
            module="Module 1",
            topic="Graph Traversal",
            canonical_key="graph traversal",
        )
        session.add(concept)

        await session.commit()
        await session.refresh(user)
        await session.refresh(subj)
        await session.refresh(doc)
        await session.refresh(concept)
        return user, subj, doc, concept


def test_items_module_is_pure_stdlib():
    """app/learner/items.py must use standard library only (no SQLAlchemy/FastAPI/numpy)."""
    fpath = Path(__file__).resolve().parent.parent / "app" / "learner" / "items.py"
    forbidden = ("fastapi", "sqlalchemy", "numpy", "scipy", "pandas", "app.services", "app.db")
    tree = ast.parse(fpath.read_text(encoding="utf-8"), filename=str(fpath))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith(forbidden), f"items.py imports {alias.name}"
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith(forbidden), f"items.py imports {node.module}"


def test_wilson_interval_known_values_and_item_stats():
    """Verify Wilson 95% interval against analytical values, EB shrinkage, and low-N flagging."""
    # Analytical check for k=80, n=100, z=1.96:
    # center = (0.8 + 3.8416/200) / 1.038416 = 0.788902...
    # half = 1.96 * sqrt((0.16 + 0.009604)/100) / 1.038416 = 0.077770...
    lo, hi = wilson_interval(80, 100, z=1.96)
    assert lo == pytest.approx(0.711132, abs=1e-4)
    assert hi == pytest.approx(0.866672, abs=1e-4)

    # Zero attempts edge case
    assert wilson_interval(0, 0) == (0.0, 0.0)

    # Known empirical-Bayes calculation
    eb = empirical_bayes_rate(successes=2, attempts=2, prior_mean=0.5, prior_strength=10.0)
    assert eb == pytest.approx((2.0 + 5.0) / 12.0, abs=1e-12)

    outcomes = (
        [ItemOutcome(item_id="q_big", concept_id="c1", correct=True, concept_label="BFS")] * 16
        + [ItemOutcome(item_id="q_big", concept_id="c1", correct=False, concept_label="BFS")] * 4
        + [ItemOutcome(item_id="q_small", concept_id="c1", correct=False, concept_label="BFS")] * 2
    )
    stats = compute_item_stats(outcomes, min_attempts=10, prior_strength=10.0)
    by_id = {s.item_id: s for s in stats}

    # Concept mean = 16 / 22
    expected_c_mean = 16.0 / 22.0
    assert by_id["q_big"].attempts == 20
    assert by_id["q_big"].correct_rate == pytest.approx(0.8, abs=1e-12)
    assert by_id["q_big"].low_sample is False
    assert by_id["q_big"].concept_mean == pytest.approx(expected_c_mean, abs=1e-12)

    assert by_id["q_small"].attempts == 2
    assert by_id["q_small"].correct_rate == pytest.approx(0.0, abs=1e-12)
    assert by_id["q_small"].low_sample is True
    # Shrunk rate moves from 0 toward concept mean
    assert 0.0 < by_id["q_small"].eb_shrunk_rate < expected_c_mean


def test_normalise_and_hash_stability_and_near_duplicates():
    """Whitespace, casing, and trivial punctuation spacing differences map to the same content_hash."""
    h1 = normalise_and_hash(
        "What does BFS use to explore vertices?",
        ["Queue", "Stack", "Heap", "Tree"],
        "MCQ",
    )
    h2 = normalise_and_hash(
        "  what   does   bfs use\n to explore vertices ?  ",
        ["  queue ", "STACK", " heap", "tree  "],
        "mcq",
    )
    assert h1 == h2

    # Different substantive wording or option changes hash
    h_diff_stem = normalise_and_hash(
        "What does DFS use to explore vertices?",
        ["Queue", "Stack", "Heap", "Tree"],
        "MCQ",
    )
    h_diff_type = normalise_and_hash(
        "What does BFS use to explore vertices?",
        None,
        "SHORT",
    )
    assert h_diff_stem != h1
    assert h_diff_type != h1


def test_alembic_question_bank_upgrade_downgrade(tmp_path: Path):
    """Verify revision f5b7d1e4c605 cleanly upgrades from e4f6c0d3a504, downgrades, and re-upgrades on SQLite."""
    db_file = tmp_path / "alembic_qb.db"
    sync_url = f"sqlite:///{db_file.as_posix()}"
    async_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"

    backend_dir = Path(__file__).resolve().parent.parent
    alembic_ini = backend_dir / "alembic.ini"

    prev_db_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = async_url
    get_settings.cache_clear()

    try:
        cfg = Config(str(alembic_ini))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))

        # Upgrade to pre-question-bank head e4f6c0d3a504
        command.upgrade(cfg, "e4f6c0d3a504")
        eng = create_engine(sync_url)
        try:
            insp = inspect(eng)
            assert "question_bank_items" not in insp.get_table_names()
            ae_cols_before = {c["name"] for c in insp.get_columns("answer_events")}
            assert "bank_item_id" not in ae_cols_before
            assert {"response_ms", "confidence", "hints_used"}.issubset(ae_cols_before)
        finally:
            eng.dispose()

        # Upgrade to f5b7d1e4c605 (head)
        command.upgrade(cfg, "f5b7d1e4c605")
        eng = create_engine(sync_url)
        try:
            insp = inspect(eng)
            assert "question_bank_items" in insp.get_table_names()
            ae_cols_after = {c["name"] for c in insp.get_columns("answer_events")}
            assert "bank_item_id" in ae_cols_after
        finally:
            eng.dispose()

        # Downgrade back to e4f6c0d3a504 — drops ONLY what was added
        command.downgrade(cfg, "e4f6c0d3a504")
        eng = create_engine(sync_url)
        try:
            insp = inspect(eng)
            assert "question_bank_items" not in insp.get_table_names()
            assert "pyq_items" in insp.get_table_names()
            assert "answer_events" in insp.get_table_names()
            ae_cols_down = {c["name"] for c in insp.get_columns("answer_events")}
            assert "bank_item_id" not in ae_cols_down
        finally:
            eng.dispose()

        # Re-upgrade cleanly
        command.upgrade(cfg, "head")
        eng = create_engine(sync_url)
        try:
            insp = inspect(eng)
            assert "question_bank_items" in insp.get_table_names()
            assert "bank_item_id" in {c["name"] for c in insp.get_columns("answer_events")}
        finally:
            eng.dispose()
    finally:
        if prev_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev_db_url
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_capture_idempotency_and_never_raises():
    """capture_draft is idempotent across near-duplicates and swallows invalid/DB errors safely."""
    _, subj, _, concept = await _seed_user_subject_doc("cap1")

    q_payload = {
        "question_type": "MCQ",
        "stem": "Which data structure drives BFS?",
        "options": ["Queue", "Stack", "PriorityQueue", "Trie"],
        "correct_answer": "Queue",
    }
    q_near_dup = {
        "question_type": "mcq",
        "stem": "  which   data structure drives bfs ? ",
        "options": ["queue ", " stack", "priorityqueue", "trie"],
        "correct_answer": "Queue",
    }

    async with async_session_factory() as session:
        id1 = await capture_draft(session, subj.id, concept.id, q_payload, source="LLM_DRAFT")
        id2 = await capture_draft(session, subj.id, concept.id, q_near_dup, source="LLM_DRAFT")
        assert id1 is not None
        assert id1 == id2

        # Invalid MCQ missing options or invalid source must swallow and return None, never raise
        bad_id = await capture_draft(
            session,
            subj.id,
            concept.id,
            {"question_type": "MCQ", "stem": "No options", "correct_answer": "X"},
            source="LLM_DRAFT",
        )
        assert bad_id is None
        bad_src = await capture_draft(session, subj.id, concept.id, q_payload, source="INVALID_SRC")
        assert bad_src is None
        await session.commit()

        count_rows = (
            await session.execute(select(QuestionBankItem).where(QuestionBankItem.subject_id == subj.id))
        ).scalars().all()
        assert len(count_rows) == 1
        assert count_rows[0].status == "DRAFT"


@pytest.mark.asyncio
async def test_quiz_capture_flag_byte_identical_and_failure_tolerant():
    """Quiz questions returned to student are identical with capture ON vs OFF and even if capture fails."""
    user, subj, _, _ = await _seed_user_subject_doc("capflag")

    mock_quiz_json = json.dumps(
        {
            "title": "Knowledge Check: Graph Traversal",
            "description": "Practice questions on BFS and DFS.",
            "questions": [
                {
                    "question_order": 1,
                    "question_type": "MCQ",
                    "question_text": "Which structure is used by BFS traversal?",
                    "options": ["FIFO Queue", "LIFO Stack", "Min Heap", "Hash Table"],
                    "correct_answer": "FIFO Queue",
                    "explanation": "BFS traverses nodes level by level using a FIFO queue.",
                },
                {
                    "question_order": 2,
                    "question_type": "TRUE_FALSE",
                    "question_text": "DFS explores deeper paths before backtracking.",
                    "options": ["True", "False"],
                    "correct_answer": "True",
                    "explanation": "DFS uses recursion or a stack to go deep first.",
                },
                {
                    "question_order": 3,
                    "question_type": "SHORT_ANSWER",
                    "question_text": "Explain how BFS visits graph levels.",
                    "options": None,
                    "correct_answer": "BFS enqueues neighbors and visits nodes level by level.",
                    "explanation": "Each level completes before advancing deeper.",
                },
            ],
        }
    )

    class FixedMockLLM(LLMService):
        def __init__(self) -> None:
            self.settings = get_settings()

        async def generate(self, messages, system_prompt=None, temperature=None, max_tokens=None):
            return mock_quiz_json, "mock"

    async def _run_once(enable_capture: bool):
        cfg = Settings(
            ENABLE_QUESTION_BANK_CAPTURE=enable_capture,
            QUIZ_DEFAULT_QUESTION_COUNT=3,
        )
        svc = QuizService(llm_service=FixedMockLLM(), settings=cfg)

        async def fake_today(*args, **kwargs):
            return None

        async def fake_context(*args, **kwargs):
            return {
                "subject_id": subj.id,
                "document_id": None,
                "subject_code": subj.code,
                "topic": "Graph Traversal",
                "module": "Module 1",
                "reason": "Test context",
            }

        async def fake_search(*args, **kwargs):
            return [
                {
                    "chunk_id": "c1",
                    "document_id": str(uuid.uuid4()),
                    "content": "Breadth First Search BFS uses a FIFO queue to explore graph levels.",
                    "score": 0.92,
                    "hybrid_score": 0.92,
                    "subject_code": subj.code,
                    "module": "Module 1",
                    "topic": "Graph Traversal",
                    "metadata": {
                        "subject_code": subj.code,
                        "module": "Module 1",
                        "topic": "Graph Traversal",
                        "branch": "CSE",
                        "semester": "S7",
                    },
                }
            ]

        svc.get_today_quiz = fake_today  # type: ignore[method-assign]
        svc._select_learning_context = fake_context  # type: ignore[method-assign]
        QuizService._retrieval_cache.clear()
        with patch.object(svc.retrieval, "search", side_effect=fake_search):
            async with async_session_factory() as session:
                # Reload user with profile relationship cleanly inside session
                u_row = (
                    await session.execute(select(User).where(User.id == user.id))
                ).scalar_one()
                quiz, _, _ = await svc.generate_quiz(user=u_row, db=session)
                assert quiz is not None
                return [
                    {
                        "question_order": q.question_order,
                        "question_type": q.question_type,
                        "question_text": q.question_text,
                        "options_json": q.options_json,
                        "correct_answer": q.correct_answer,
                        "explanation": q.explanation,
                    }
                    for q in quiz.questions
                ]

    # 1. Flag OFF (default)
    assert get_settings().ENABLE_QUESTION_BANK_CAPTURE is False
    out_off = await _run_once(False)
    async with async_session_factory() as session:
        rows_off = (
            await session.execute(select(QuestionBankItem).where(QuestionBankItem.subject_id == subj.id))
        ).scalars().all()
        assert len(rows_off) == 0

    # 2. Flag ON -> captures drafts AND output is byte-identical
    out_on = await _run_once(True)
    assert json.dumps(out_on, sort_keys=True) == json.dumps(out_off, sort_keys=True)
    async with async_session_factory() as session:
        rows_on = (
            await session.execute(select(QuestionBankItem).where(QuestionBankItem.subject_id == subj.id))
        ).scalars().all()
        assert len(rows_on) == 3
        assert all(r.status == "DRAFT" and r.source == "LLM_DRAFT" for r in rows_on)

    # 3. Forced capture exception with flag ON -> quiz still returns byte-identical result
    with patch("app.services.question_bank.capture_draft", side_effect=RuntimeError("db down")):
        out_err = await _run_once(True)
    assert json.dumps(out_err, sort_keys=True) == json.dumps(out_off, sort_keys=True)


@pytest.mark.asyncio
async def test_select_items_filters_recently_seen_and_determinism():
    """select_items enforces reviewed-only & held-out exclusion, prefers unseen items, and is seed-deterministic."""
    user, subj, _, concept = await _seed_user_subject_doc("sel1")

    async with async_session_factory() as session:
        # 1 DRAFT item
        id_draft = await capture_draft(
            session, subj.id, concept.id,
            {"question_type": "SHORT", "stem": "Draft question", "correct_answer": "A"},
        )
        # 1 RETIRED item
        id_retired = await capture_draft(
            session, subj.id, concept.id,
            {"question_type": "SHORT", "stem": "Retired question", "correct_answer": "B"},
        )
        # 3 REVIEWED non-held-out items
        id_r1 = await capture_draft(
            session, subj.id, concept.id,
            {"question_type": "SHORT", "stem": "Reviewed item 1", "correct_answer": "C"},
        )
        id_r2 = await capture_draft(
            session, subj.id, concept.id,
            {"question_type": "SHORT", "stem": "Reviewed item 2", "correct_answer": "D"},
        )
        id_r3 = await capture_draft(
            session, subj.id, concept.id,
            {"question_type": "SHORT", "stem": "Reviewed item 3", "correct_answer": "E"},
        )
        # 1 REVIEWED & held_out item
        id_held = await capture_draft(
            session, subj.id, concept.id,
            {"question_type": "SHORT", "stem": "Heldout item", "correct_answer": "F"},
        )
        assert all(x is not None for x in (id_draft, id_retired, id_r1, id_r2, id_r3, id_held))

        await apply_review_decision(session, id_retired, decision="reject", reviewer_name="rev1")
        for rid in (id_r1, id_r2, id_r3, id_held):
            await apply_review_decision(session, rid, decision="approve", reviewer_name="rev1")
        await freeze_item(session, id_held)

        # Log recent AnswerEvent on id_r1 so select_items prefers id_r2 & id_r3
        session.add(
            AnswerEvent(
                user_id=user.id,
                subject_id=subj.id,
                concept_id=concept.id,
                bank_item_id=id_r1,
                source="QUIZ",
                score=1.0,
                is_correct=True,
                grader="DETERMINISTIC",
                created_at=datetime.now(timezone.utc) - timedelta(days=1),
            )
        )
        await session.commit()

        # Candidate list excludes draft, retired, and held-out
        cands = await list_candidates(session, subj.id, concept.id)
        cand_ids = {c.id for c in cands}
        assert cand_ids == {id_r1, id_r2, id_r3}
        assert id_held not in cand_ids
        assert id_draft not in cand_ids
        assert id_retired not in cand_ids

        # Request n=2 -> never returns recently seen id_r1 while 2 unseen items exist
        picked_a = await select_items(session, subj.id, concept.id, n=2, user_id=user.id, seed=123)
        picked_b = await select_items(session, subj.id, concept.id, n=2, user_id=user.id, seed=123)
        assert [p.id for p in picked_a] == [p.id for p in picked_b]
        assert {p.id for p in picked_a} == {id_r2, id_r3}
        assert id_r1 not in {p.id for p in picked_a}


@pytest.mark.asyncio
async def test_freeze_immutability_and_stratified_freeze_script():
    """Frozen items can never be edited or un-held-out, and freeze_heldout respects concept/module strata."""
    _, subj, _, concept = await _seed_user_subject_doc("frz1")

    async with async_session_factory() as session:
        c2 = Concept(subject_id=subj.id, module="Module 2", topic="Shortest Paths", canonical_key="shortest paths")
        session.add(c2)
        await session.flush()

        item_ids = []
        for idx, (cid, mod) in enumerate(
            [(concept.id, "Module 1"), (concept.id, "Module 1"), (c2.id, "Module 2"), (c2.id, "Module 2")]
        ):
            bid = await capture_draft(
                session, subj.id, cid,
                {"question_type": "SHORT", "stem": f"Freeze stem {idx}", "correct_answer": f"Ans {idx}"},
                module=mod,
            )
            assert bid is not None
            await apply_review_decision(session, bid, decision="approve", reviewer_name="revA")
            item_ids.append(bid)
        await session.commit()

        res = await run_freeze_heldout(subject=subj.code, per_concept_min=1, seed=7, db=session)
        await session.commit()
        assert res["newly_frozen"] == 2

        frozen_rows = (
            await session.execute(
                select(QuestionBankItem).where(
                    QuestionBankItem.subject_id == subj.id,
                    QuestionBankItem.held_out.is_(True),
                )
            )
        ).scalars().all()
        assert len(frozen_rows) == 2
        assert all(r.frozen_at is not None for r in frozen_rows)

        target_frozen = frozen_rows[0]
        with pytest.raises(FrozenItemError):
            await update_bank_item(session, target_frozen.id, stem="Mutated frozen stem")
        with pytest.raises(FrozenItemError):
            await apply_review_decision(session, target_frozen.id, decision="reject", reviewer_name="revB")
        with pytest.raises(FrozenItemError):
            await unfreeze_item(session, target_frozen.id)

        # Held-out items are never returned by select_items
        selectable = await select_items(session, subj.id, n=10)
        assert len(selectable) == 2
        assert target_frozen.id not in {it.id for it in selectable}


@pytest.mark.asyncio
async def test_review_export_import_dry_run_duplicate_refusal_and_pyq_skip(tmp_path: Path):
    """Test CSV export, dry-run vs apply, salted reviewer hashing, duplicate-edit refusal, and PYQ skip report."""
    user, subj, doc, concept = await _seed_user_subject_doc("wf1")

    async with async_session_factory() as session:
        id_approve = await capture_draft(
            session, subj.id, concept.id,
            {"question_type": "SHORT", "stem": "Original approve stem", "correct_answer": "Ans 1"},
        )
        id_edit = await capture_draft(
            session, subj.id, concept.id,
            {"question_type": "SHORT", "stem": "Original edit stem", "correct_answer": "Ans 2"},
        )
        id_dup = await capture_draft(
            session, subj.id, concept.id,
            {"question_type": "SHORT", "stem": "Duplicate target stem", "correct_answer": "Ans 3"},
        )
        assert id_approve and id_edit and id_dup

        # Seed two PYQ items (one missing answer -> skipped; one with answers CSV -> drafted)
        pyq_no_ans = PyqItem(
            subject_id=subj.id,
            concept_id=concept.id,
            source_document_id=doc.id,
            exam_year=2024,
            part="A",
            module="Module 1",
            question_no="1",
            marks=3,
            question_text="Define BFS traversal.",
        )
        pyq_with_ans = PyqItem(
            subject_id=subj.id,
            concept_id=concept.id,
            source_document_id=doc.id,
            exam_year=2024,
            part="A",
            module="Module 1",
            question_no="2",
            marks=3,
            question_text="Compare BFS and DFS complexity.",
        )
        session.add_all([pyq_no_ans, pyq_with_ans])
        await session.commit()

        # Test bank_from_pyq skip reporting
        ans_csv = tmp_path / "pyq_answers.csv"
        with ans_csv.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["pyq_item_id", "correct_answer", "key_points"])
            w.writeheader()
            w.writerow({
                "pyq_item_id": str(pyq_with_ans.id),
                "correct_answer": "Both run in O(V+E).",
                "key_points": "O(V+E); queue vs stack",
            })

        pyq_sum = await import_bank_from_pyq(subject=subj.code, answers_csv=ans_csv, db=session)
        await session.commit()
        assert pyq_sum.created_drafts == 1
        assert pyq_sum.skipped == 1
        assert pyq_sum.skip_reasons == {"missing_answer_and_key_points": 1}

        # Export DRAFTs
        export_csv = tmp_path / "drafts.csv"
        exported_count = await export_drafts_to_csv(output_path=export_csv, subject=subj.code, db=session)
        assert exported_count == 4

        with export_csv.open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))

        review_csv = tmp_path / "reviews.csv"
        for row in rows:
            if row["item_id"] == str(id_approve):
                row["decision"] = "approve"
                row["reviewer_name"] = "Dr. Alice"
            elif row["item_id"] == str(id_edit):
                row["decision"] = "edit"
                row["edited_stem"] = "Edited clear stem"
                row["edited_answer"] = "Updated answer"
                row["reviewer_name"] = "Dr. Alice"
            elif row["item_id"] == str(id_dup):
                # Attempt edit whose stem collides with id_approve ("Original approve stem")
                row["decision"] = "edit"
                row["edited_stem"] = "  original approve stem "
                row["reviewer_name"] = "Dr. Alice"

        with review_csv.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)

        # Dry-run leaves DB untouched while detecting collision
        dry_summary = await import_reviews_from_csv(csv_path=review_csv, dry_run=True, db=session)
        assert dry_summary.dry_run is True
        assert dry_summary.approved == 1
        assert dry_summary.edited == 1
        assert dry_summary.refused_duplicate == 1

        row_check = (await session.execute(select(QuestionBankItem).where(QuestionBankItem.id == id_approve))).scalar_one()
        assert row_check.status == "DRAFT"

        # Apply reviews
        apply_summary = await import_reviews_from_csv(csv_path=review_csv, dry_run=False, db=session)
        await session.commit()
        assert apply_summary.approved == 1
        assert apply_summary.edited == 1
        assert apply_summary.refused_duplicate == 1

        item_app = (await session.execute(select(QuestionBankItem).where(QuestionBankItem.id == id_approve))).scalar_one()
        item_ed = (await session.execute(select(QuestionBankItem).where(QuestionBankItem.id == id_edit))).scalar_one()
        item_dup = (await session.execute(select(QuestionBankItem).where(QuestionBankItem.id == id_dup))).scalar_one()

        assert item_app.status == "REVIEWED"
        assert item_app.reviewed_by == hash_reviewer_id("Dr. Alice")
        assert "alice" not in (item_app.reviewed_by or "").lower()

        assert item_ed.status == "REVIEWED"
        assert item_ed.stem == "Edited clear stem"
        assert item_ed.content_hash == normalise_and_hash("Edited clear stem", None, "SHORT")

        # Duplicate-colliding edit was refused
        assert item_dup.status == "DRAFT"
        assert item_dup.stem == "Duplicate target stem"

        # Stats script works with zero AnswerEvent data and prints cleanly
        zero_stats = await load_and_compute_item_stats(subject=subj.code, db=session)
        assert zero_stats == []
        assert "0 observations" in format_item_stats_table(zero_stats)

        # With an AnswerEvent linked to item_app, stats script computes stats cleanly
        session.add(
            AnswerEvent(
                user_id=user.id,
                subject_id=subj.id,
                concept_id=concept.id,
                bank_item_id=item_app.id,
                source="QUIZ",
                score=1.0,
                is_correct=True,
                grader="DETERMINISTIC",
            )
        )
        await session.commit()
        pop_stats = await load_and_compute_item_stats(subject=subj.code, db=session)
        assert len(pop_stats) == 1
        assert pop_stats[0].item_id == str(item_app.id)
        assert pop_stats[0].attempts == 1


@pytest.mark.asyncio
async def test_submit_quiz_records_bank_item_id_when_present_and_null_otherwise():
    """submit_quiz logs AnswerEvent.bank_item_id when metadata_json carries one, leaving it NULL otherwise."""
    from app.db.models.quiz import Quiz, QuizQuestion
    from app.schemas.quiz import QuizSubmitAnswerItem

    user, subj, _, concept = await _seed_user_subject_doc("subbank")

    async with async_session_factory() as session:
        bank_id = await capture_draft(
            session, subj.id, concept.id,
            {
                "question_type": "MCQ",
                "stem": "Bank linked MCQ",
                "options": ["A", "B", "C", "D"],
                "correct_answer": "A",
            },
        )
        assert bank_id is not None

        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            title="Bank Link Test Quiz",
            description="Test",
            module="Module 1",
            topic="Graph Traversal",
            status="PENDING",
            question_count=2,
            estimated_minutes=5,
        )
        session.add(quiz)
        await session.flush()

        q_with_bank = QuizQuestion(
            quiz_id=quiz.id,
            question_order=1,
            question_type="MCQ",
            question_text="Bank linked MCQ",
            options_json=["A", "B", "C", "D"],
            correct_answer="A",
            module="Module 1",
            topic="Graph Traversal",
            metadata_json={"bank_item_id": str(bank_id)},
        )
        q_without_bank = QuizQuestion(
            quiz_id=quiz.id,
            question_order=2,
            question_type="MCQ",
            question_text="Legacy unlinked MCQ",
            options_json=["X", "Y", "Z", "W"],
            correct_answer="X",
            module="Module 1",
            topic="Graph Traversal",
            metadata_json={"possible_points": 4},
        )
        session.add_all([q_with_bank, q_without_bank])
        await session.commit()

        svc = QuizService()
        attempt, _, _ = await svc.submit_quiz(
            quiz_id=quiz.id,
            answers=[
                QuizSubmitAnswerItem(question_id=q_with_bank.id, answer="A"),
                QuizSubmitAnswerItem(question_id=q_without_bank.id, answer="X"),
            ],
            user=user,
            db=session,
        )

        ev_with = (
            await session.execute(
                select(AnswerEvent).where(
                    AnswerEvent.quiz_attempt_id == attempt.id,
                    AnswerEvent.question_id == q_with_bank.id,
                )
            )
        ).scalar_one()
        ev_without = (
            await session.execute(
                select(AnswerEvent).where(
                    AnswerEvent.quiz_attempt_id == attempt.id,
                    AnswerEvent.question_id == q_without_bank.id,
                )
            )
        ).scalar_one()

        assert ev_with.bank_item_id == bank_id
        assert ev_without.bank_item_id is None
