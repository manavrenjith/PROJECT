"""Tests for Part B: LLM draft generation, pure/LLM auto-triage, spot-check gate, and held-out guard."""

import csv
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
import uuid

import pytest
from sqlalchemy import func, select

from app.core.security import hash_password
from app.db.models.academic_document import AcademicDocument
from app.db.models.concept import Concept
from app.db.models.document_chunk import DocumentChunk
from app.db.models.question_bank_item import QuestionBankItem
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.learner.triage import (
    check_item_structure,
    compare_short_key_points,
    find_near_duplicate,
    select_spot_check_indices,
    token_jaccard_similarity,
)
from app.services.bank_triage import load_triage_records, triage_draft_items
from app.services.question_bank import (
    AUTO_TRIAGE_REVIEWER_NAME,
    AutoReviewedHeldOutError,
    apply_review_decision,
    capture_draft,
    freeze_heldout_set,
    freeze_item,
    get_auto_triage_reviewer_hash,
)
from app.services.retrieval_validator import ValidationResult
from scripts.bank_bulk_approve_auto import BulkApproveGateError, bulk_approve_auto_pass
from scripts.bank_export_drafts import export_drafts_to_csv
from scripts.bank_freeze_heldout import run_freeze_heldout
from scripts.bank_generate_drafts import generate_drafts_for_subject
from scripts.bank_spot_check_report import compute_spot_check_report_from_csv, main as spot_check_report_main


class FakeConceptRetrieval:
    def __init__(self, *, abstain_topic: Optional[str] = None):
        self.abstain_topic = abstain_topic
        self.queries: List[str] = []

    async def search(
        self,
        query: str,
        subject_code: Optional[str] = None,
        module: Optional[str] = None,
        branch: Optional[str] = None,
        semester: Optional[str] = None,
        top_k: int = 5,
        db_session: Any = None,
    ) -> List[Dict[str, Any]]:
        self.queries.append(query)
        if self.abstain_topic and self.abstain_topic.lower() in query.lower():
            return []
        return [
            {
                "chunk_id": str(uuid.uuid4()),
                "content": (
                    "Alpha-beta pruning reduces the number of nodes evaluated by minimax search "
                    "in adversarial game trees without changing the final decision."
                ),
                "metadata": {
                    "subject_code": subject_code or "CST401",
                    "branch": branch or "CSE",
                    "semester": semester or "S7",
                    "module": module or "Module 2",
                    "document_id": str(uuid.uuid4()),
                    "page": 12,
                },
                "score": 0.90,
            }
        ]


class FakeValidator:
    def validate(self, retrieved_chunks: List[Dict[str, Any]], **_kwargs) -> ValidationResult:
        if not retrieved_chunks:
            return ValidationResult(
                is_valid=False,
                accepted_chunks=[],
                retrieved_count=0,
                accepted_count=0,
                top_score=0.0,
                rejection_reason="No matching chunks",
            )
        return ValidationResult(
            is_valid=True,
            accepted_chunks=retrieved_chunks,
            retrieved_count=len(retrieved_chunks),
            accepted_count=len(retrieved_chunks),
            top_score=0.9,
            rejection_reason=None,
        )


class FakeDraftGenLLM:
    def __init__(self):
        self.calls = 0

    async def generate(self, messages: List[Dict[str, str]], **_kwargs):
        self.calls += 1
        items = [
            {
                "question_type": "MCQ",
                "question_text": f"What optimization cuts off unpromising minimax game-tree branches (#{self.calls}-{i})?",
                "options": [
                    f"Alpha-beta pruning strategy {i}",
                    "Breadth-first traversal only",
                    "Depth-limited random walk",
                    "Exhaustive frontier cloning",
                ],
                "correct_answer": f"Alpha-beta pruning strategy {i}",
            }
            for i in range(2)
        ] + [
            {
                "question_type": "SHORT",
                "question_text": f"Explain why minimax cutoff preserves optimality in adversarial trees (#{self.calls})?",
                "correct_answer": "Alpha-beta pruning prunes branches where beta <= alpha without altering root minimax values.",
                "key_points": [
                    "Maintains alpha and beta bounds",
                    "Stops evaluating dominated subtrees without changing optimal value",
                ],
            }
        ]
        return json.dumps({"questions": items}), "fake-gen"


class FakeAnswerabilityLLM:
    """Fake second-pass verifier confirming it never sees keys and allowing forced disagreement."""

    def __init__(self, *, mcq_answer: str, short_answer: str):
        self.mcq_answer = mcq_answer
        self.short_answer = short_answer
        self.prompts: List[str] = []

    async def generate(self, messages: List[Dict[str, str]], **_kwargs):
        prompt = messages[0]["content"]
        self.prompts.append(prompt)
        if "Question (MCQ):" in prompt:
            return json.dumps({"answer": self.mcq_answer}), "fake-triage"
        return json.dumps({"answer": self.short_answer}), "fake-triage"


async def _seed_subject_and_passage() -> tuple[Subject, List[Concept], DocumentChunk]:
    async with async_session_factory() as session:
        subj = Subject(code="CST401", name="Artificial Intelligence", branch="CSE", semester="S7", description="AI")
        session.add(subj)
        await session.flush()

        c1 = Concept(subject_id=subj.id, module="Module 2", topic="Alpha Beta Pruning", canonical_key="alpha beta pruning")
        c2 = Concept(subject_id=subj.id, module="Module 3", topic="Unindexed Obscure Topic", canonical_key="unindexed obscure")
        c3 = Concept(subject_id=subj.id, module="Module 1", topic="A Star Search", canonical_key="a star search")
        session.add_all([c1, c2, c3])
        await session.flush()

        doc = AcademicDocument(
            subject_id=subj.id,
            title="CST401 Module 2 Notes",
            file_name="mod2.pdf",
            document_type="notes",
            storage_path="notes/mod2.pdf",
            file_url="http://storage/mod2.pdf",
        )
        session.add(doc)
        await session.flush()

        chunk = DocumentChunk(
            document_id=doc.id,
            chunk_index=0,
            content=(
                "Alpha-beta pruning maintains lower bound alpha for MAX and upper bound beta for MIN, "
                "halting exploration whenever beta <= alpha while preserving the exact minimax value."
            ),
            metadata_json={"module": "Module 2", "page": 14},
        )
        session.add(chunk)
        await session.commit()
        return subj, [c1, c2, c3], chunk


def test_pure_structural_checks_and_near_duplicate_rules():
    # Good MCQ
    assert (
        check_item_structure(
            question_type="MCQ",
            stem="Which bound tracks MAX node guaranteed score in adversarial search?",
            options=["Alpha bound", "Beta bound", "Gamma bound", "Delta bound"],
            correct_answer="Alpha bound",
            key_points=None,
        )
        == []
    )
    # Wrong option count, duplicate options, ambiguous / unmatched answer, short stem, leakage
    r_bad_mcq = check_item_structure(
        question_type="MCQ",
        stem="Alpha bound?",  # too short AND leaks answer
        options=["Alpha bound", "alpha bound", ""],  # wrong count + duplicate + empty
        correct_answer="Alpha bound",  # matches 2 options
        key_points=None,
    )
    assert any("too short" in r for r in r_bad_mcq)
    assert any("exactly 4 options" in r for r in r_bad_mcq)
    assert any("empty option" in r for r in r_bad_mcq)
    assert any("not distinct" in r for r in r_bad_mcq)
    assert any("ambiguous" in r for r in r_bad_mcq)
    assert any("verbatim in stem" in r for r in r_bad_mcq)

    # Good SHORT vs bad SHORT (<2 key points + verbatim leak)
    assert (
        check_item_structure(
            question_type="SHORT",
            stem="State the pruning cutoff condition and its effect on minimax tree values.",
            options=None,
            correct_answer="Cutoff occurs when beta <= alpha without altering the minimax value.",
            key_points=["Stops when beta <= alpha", "Preserves minimax decision"],
        )
        == []
    )
    r_bad_short = check_item_structure(
        question_type="SHORT",
        stem="Explain why pruning preserves exact minimax outcome along dominated branches.",
        options=None,
        correct_answer="pruning preserves exact minimax outcome",
        key_points=["Only one key point"],
    )
    assert any("at least 2 distinct key points" in r for r in r_bad_short)
    assert any("verbatim in stem" in r for r in r_bad_short)

    # Near duplicate Jaccard >= 0.80
    sim = token_jaccard_similarity(
        "Which pruning condition stops exploring adversarial game trees in minimax?",
        "Which pruning condition stops exploring adversarial game trees using minimax?",
    )
    assert sim >= 0.80
    ex_dup, near_dup, max_s, _ = find_near_duplicate(
        stem="Which pruning condition stops exploring adversarial game trees using minimax?",
        candidate_hash="h_new",
        existing_items=[("h_old", "Which pruning condition stops exploring adversarial game trees in minimax?")],
    )
    assert ex_dup is False
    assert near_dup is True
    assert max_s >= 0.80


@pytest.mark.asyncio
async def test_generate_drafts_idempotent_cost_cap_and_abstention():
    subj, concepts, _chunk = await _seed_subject_and_passage()
    fake_ret = FakeConceptRetrieval(abstain_topic="Unindexed Obscure Topic")
    fake_llm = FakeDraftGenLLM()

    async with async_session_factory() as session:
        # Cap at 1 LLM call: hits 1 eligible concept, skips Unindexed Obscure (abstain) or stops at cap
        res1 = await generate_drafts_for_subject(
            session,
            subject=subj.code,
            target_per_concept=3,
            max_llm_calls=1,
            seed=10,
            retrieval_service=fake_ret,
            validator_service=FakeValidator(),
            llm_service=fake_llm,
        )
        await session.commit()
        assert res1["llm_calls"] == 1
        assert res1["total_captured"] == 3

        # Re-run without changing anything (target=3): resumes on remaining concept(s), skips abstainer, no duplicates
        fake_ret2 = FakeConceptRetrieval(abstain_topic="Unindexed Obscure Topic")
        res2 = await generate_drafts_for_subject(
            session,
            subject=subj.code,
            target_per_concept=3,
            max_llm_calls=5,
            seed=10,
            retrieval_service=fake_ret2,
            validator_service=FakeValidator(),
            llm_service=fake_llm,
        )
        await session.commit()
        assert any(s["reason"].startswith("validator_abstained") for s in res2["skipped_concepts"])

        # Third run on already-filled concepts captures 0 extra duplicates
        before_cnt = (
            await session.execute(select(func.count(QuestionBankItem.id)))
        ).scalar_one()
        await generate_drafts_for_subject(
            session,
            subject=subj.code,
            target_per_concept=3,
            max_llm_calls=5,
            seed=10,
            retrieval_service=fake_ret2,
            validator_service=FakeValidator(),
            llm_service=fake_llm,
        )
        after_cnt = (
            await session.execute(select(func.count(QuestionBankItem.id)))
        ).scalar_one()
        assert after_cnt == before_cnt


@pytest.mark.asyncio
async def test_triage_outcomes_sidecar_answerability_and_export_queues(tmp_path: Path):
    subj, concepts, chunk = await _seed_subject_and_passage()
    c1 = concepts[0]

    async with async_session_factory() as session:
        # 1. Clean MCQ -> AUTO_PASS
        id_pass_mcq = await capture_draft(
            session,
            subj.id,
            c1.id,
            {
                "question_type": "MCQ",
                "stem": "Which relationship triggers alpha-beta cutoff without affecting the minimax root decision?",
                "options": ["beta <= alpha", "alpha == 0", "beta == infinity", "depth == 0"],
                "correct_answer": "beta <= alpha",
            },
            citation={"document_id": str(chunk.document_id), "chunk_ids": [str(chunk.id)]},
        )
        # 2. Clean SHORT -> AUTO_PASS when second-pass LLM covers key points, NEEDS_REVIEW when not
        id_pass_short = await capture_draft(
            session,
            subj.id,
            c1.id,
            {
                "question_type": "SHORT",
                "stem": "Summarize the two bounding variables maintained during minimax branch elimination.",
                "correct_answer": "Alpha tracks MAX lower bound and beta tracks MIN upper bound.",
                "key_points": ["Alpha tracks MAX lower bound", "Beta tracks MIN upper bound"],
            },
            citation={"document_id": str(chunk.document_id), "chunk_ids": [str(chunk.id)]},
        )
        # 3. Quality gate bad item (textbook author trivia) -> AUTO_REJECT
        id_reject_qual = await capture_draft(
            session,
            subj.id,
            c1.id,
            {
                "question_type": "MCQ",
                "stem": "Who is the author of the prescribed textbook for this course?",
                "options": ["Russell", "Knuth", "Cormen", "Tanenbaum"],
                "correct_answer": "Russell",
            },
            citation={"document_id": str(chunk.document_id), "chunk_ids": [str(chunk.id)]},
        )
        # 4. Missing citation passage -> NEEDS_REVIEW (answerability cannot be checked)
        id_missing_cit = await capture_draft(
            session,
            subj.id,
            c1.id,
            {
                "question_type": "MCQ",
                "stem": "Which adversarial tree invariant allows skipping sibling subtrees safely?",
                "options": ["Monotonic bound pruning", "Random rollout", "Zero heuristic", "Unit clause"],
                "correct_answer": "Monotonic bound pruning",
            },
            citation=None,
        )
        await session.commit()

        sidecar = tmp_path / "CST401_triage.jsonl"
        agree_llm = FakeAnswerabilityLLM(
            mcq_answer="beta <= alpha",
            short_answer="Alpha tracks MAX lower bound while beta tracks MIN upper bound.",
        )
        t_res = await triage_draft_items(
            session,
            subject=subj.code,
            llm_service=agree_llm,
            sidecar_path=sidecar,
            max_llm_calls=5,
            seed=7,
        )
        assert sidecar.exists()
        assert t_res["counts"]["AUTO_PASS"] == 2
        assert t_res["counts"]["AUTO_REJECT"] == 1
        assert t_res["counts"]["NEEDS_REVIEW"] == 1

        # Verify second-pass LLM never received correct_answer or key_points hints
        for p in agree_llm.prompts:
            assert "key_points" not in p

        # Re-run triage with disagreeing LLM on SHORT -> flags SHORT as NEEDS_REVIEW
        disagree_llm = FakeAnswerabilityLLM(mcq_answer="beta <= alpha", short_answer="Unrelated guess.")
        t_res2 = await triage_draft_items(
            session,
            subject=subj.code,
            llm_service=disagree_llm,
            sidecar_path=sidecar,
            seed=7,
        )
        assert t_res2["counts"]["NEEDS_REVIEW"] == 2

        # Export needs_review queue merged with triage reasons
        nr_csv = tmp_path / "needs_review.csv"
        nr_cnt = await export_drafts_to_csv(
            output_path=nr_csv,
            subject=subj.code,
            queue="needs_review",
            sidecar_path=sidecar,
            db=session,
        )
        assert nr_cnt == 2
        with nr_csv.open("r", encoding="utf-8") as fh:
            nr_rows = list(csv.DictReader(fh))
        assert all(r["triage_outcome"] == "NEEDS_REVIEW" and r["triage_reasons"] for r in nr_rows)

        records = load_triage_records(sidecar)
        assert len(records) == 4
        assert compare_short_key_points("Alpha tracks MAX lower bound", ["Alpha tracks MAX lower bound", "Beta tracks MIN upper bound"])[1] == pytest.approx(0.5)


def test_spot_check_sampling_is_seeded_and_sized():
    # Small pool N=12 -> min(12, 30) = 12
    assert len(select_spot_check_indices(12, seed=42)) == 12
    # Medium pool N=40 -> max(30, ceil(0.2*40)=8) = 30
    s1 = select_spot_check_indices(40, seed=42)
    s2 = select_spot_check_indices(40, seed=42)
    s3 = select_spot_check_indices(40, seed=99)
    assert len(s1) == 30
    assert s1 == s2
    assert s1 != s3
    # Large pool N=200 -> max(30, ceil(0.2*200)=40) = 40
    assert len(select_spot_check_indices(200, seed=42)) == 40


@pytest.mark.asyncio
async def test_bulk_approve_gate_and_hard_heldout_refusal(tmp_path: Path):
    subj, concepts, _chunk = await _seed_subject_and_passage()
    c1 = concepts[0]

    async with async_session_factory() as session:
        # Seed 35 AUTO_PASS drafts + sidecar
        sidecar = tmp_path / "CST401_triage.jsonl"
        sidecar_lines = []
        created_ids: List[uuid.UUID] = []
        for i in range(35):
            bid = await capture_draft(
                session,
                subj.id,
                c1.id,
                {
                    "question_type": "MCQ",
                    "stem": f"Which game-tree cutoff condition evaluates bound threshold #{i} cleanly?",
                    "options": ["beta <= alpha", "alpha == 1", "beta == 0", "depth == 2"],
                    "correct_answer": "beta <= alpha",
                },
            )
            assert bid is not None
            created_ids.append(bid)
            item = (await session.execute(select(QuestionBankItem).where(QuestionBankItem.id == bid))).scalar_one()
            sidecar_lines.append(json.dumps({"content_hash": item.content_hash, "outcome": "AUTO_PASS", "reasons": []}))
        sidecar.write_text("\n".join(sidecar_lines) + "\n", encoding="utf-8")
        await session.commit()

        # Export spot_check -> max(30, ceil(0.2*35)=7) = 30 items
        sc_csv = tmp_path / "spot_check.csv"
        cnt = await export_drafts_to_csv(
            output_path=sc_csv,
            subject=subj.code,
            queue="spot_check",
            sidecar_path=sidecar,
            seed=42,
            db=session,
        )
        assert cnt == 30

        # Case 1: Below sample count (<30) -> refused
        small_csv = tmp_path / "small.csv"
        with small_csv.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["item_id", "decision"])
            w.writeheader()
            for idx in range(20):
                w.writerow({"item_id": str(created_ids[idx]), "decision": "approve"})
        assert compute_spot_check_report_from_csv(small_csv).n_reviewed == 20
        with pytest.raises(BulkApproveGateError, match="minimum required is 30"):
            await bulk_approve_auto_pass(subject=subj.code, spot_check_csv=small_csv, sidecar_path=sidecar, db=session)

        # Case 2: 27/30 (90.0% raw rate, 3 edits count as NOT approved) -> Wilson 95% lower bound (~0.744) < 0.80 -> refused
        csv_27_30 = tmp_path / "spot_27_30.csv"
        with sc_csv.open("r", encoding="utf-8") as fh:
            sc_rows = list(csv.DictReader(fh))
        for idx, r in enumerate(sc_rows):
            r["decision"] = "approve" if idx < 27 else "edit"
            r["reviewer_name"] = "human_rev"
        with csv_27_30.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(sc_rows[0].keys()))
            w.writeheader()
            w.writerows(sc_rows)
        rep_27_30 = compute_spot_check_report_from_csv(csv_27_30)
        assert rep_27_30.n_reviewed == 30
        assert rep_27_30.approvals == 27
        assert rep_27_30.edits == 3
        assert rep_27_30.approval_rate == pytest.approx(0.90)
        assert rep_27_30.wilson_low < 0.80
        with pytest.raises(BulkApproveGateError, match="Wilson 95% lower bound"):
            await bulk_approve_auto_pass(subject=subj.code, spot_check_csv=csv_27_30, sidecar_path=sidecar, db=session)

        # Case 3: 58/60 (2 edits count as NOT approved; Wilson 95% lower bound ~0.886 >= 0.80) -> accepted
        csv_58_60 = tmp_path / "spot_58_60.csv"
        with csv_58_60.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["item_id", "decision"])
            w.writeheader()
            for idx in range(60):
                w.writerow(
                    {
                        "item_id": str(created_ids[idx % len(created_ids)]),
                        "decision": "approve" if idx < 58 else "edit",
                    }
                )
        rep_58_60 = compute_spot_check_report_from_csv(csv_58_60)
        assert rep_58_60.n_reviewed == 60
        assert rep_58_60.approvals == 58
        assert rep_58_60.edits == 2
        assert rep_58_60.approval_rate == pytest.approx(58.0 / 60.0)
        assert rep_58_60.wilson_low >= 0.80

        # Configurable threshold check: higher custom min_wilson_low=0.90 refuses 58/60 (~0.886)
        with pytest.raises(BulkApproveGateError, match="Wilson 95% lower bound"):
            await bulk_approve_auto_pass(
                subject=subj.code,
                spot_check_csv=csv_58_60,
                sidecar_path=sidecar,
                min_wilson_low=0.90,
                db=session,
            )

        bulk_res = await bulk_approve_auto_pass(
            subject=subj.code,
            spot_check_csv=csv_58_60,
            sidecar_path=sidecar,
            db=session,
        )
        await session.commit()
        assert bulk_res["approved_count"] == 35
        assert bulk_res["spot_check_wilson_low"] == pytest.approx(rep_58_60.wilson_low)
        assert bulk_res["reviewer_hash"] == get_auto_triage_reviewer_hash()

        # HARD RULE 1: freeze_item refuses auto-approved item
        with pytest.raises(AutoReviewedHeldOutError, match="auto-triage-v1"):
            await freeze_item(session, created_ids[0])

        # HARD RULE 2: bank_freeze_heldout refuses pool with only auto-approved items
        with pytest.raises(AutoReviewedHeldOutError, match="auto-triage-v1"):
            await run_freeze_heldout(subject=subj.code, per_concept_min=1, db=session)

        # Add one human-reviewed item -> freeze_heldout selects ONLY human item and excludes all 35 auto items
        human_id = await capture_draft(
            session,
            subj.id,
            c1.id,
            {
                "question_type": "MCQ",
                "stem": "Human curated adversarial tree question for held-out delayed assessment?",
                "options": ["Beta cutoff", "Random branching", "Heuristic zero", "Leaf sort"],
                "correct_answer": "Beta cutoff",
            },
        )
        assert human_id is not None
        await apply_review_decision(session, human_id, decision="approve", reviewer_name="human_curator")
        _, f_sum = await freeze_heldout_set(session, subj.id, per_concept_min=2)
        assert f_sum["newly_frozen"] == 1
        assert f_sum["excluded_auto_reviewed"] == 35


@pytest.mark.asyncio
async def test_spot_check_report_prints_wilson_lower_bound_and_edits_count_as_unapproved(tmp_path: Path, capsys, monkeypatch):
    # 27 approvals + 3 edits = 27/30 -> edits do NOT count as approved
    csv_27_30 = tmp_path / "sc_27_30.csv"
    with csv_27_30.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["item_id", "decision"])
        w.writeheader()
        for idx in range(30):
            w.writerow({"item_id": f"id-{idx}", "decision": "approve" if idx < 27 else "edit"})

    monkeypatch.setattr("sys.argv", ["bank_spot_check_report", "--input", str(csv_27_30)])
    assert spot_check_report_main() == 0
    out = capsys.readouterr().out
    assert "approvals=27, edits=3, rejects=0" in out
    assert "approval_rate=0.9000" in out
    assert "wilson_95_lower_bound=" in out

    # 30 edits + 0 approvals -> 0.0000 rate & lower bound -> refused
    csv_all_edit = tmp_path / "sc_all_edit.csv"
    with csv_all_edit.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["item_id", "decision"])
        w.writeheader()
        for idx in range(30):
            w.writerow({"item_id": f"id-{idx}", "decision": "edit"})
    with pytest.raises(BulkApproveGateError, match="Wilson 95% lower bound 0.0000"):
        await bulk_approve_auto_pass(subject="CST401", spot_check_csv=csv_all_edit)
