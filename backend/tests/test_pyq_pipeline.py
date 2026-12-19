"""Tests for PYQ extract parsing (single & batch*.txt), clustering, and concept suggestions."""

import csv
from pathlib import Path
from typing import List

import pytest
from sqlalchemy import select

from app.db.models.concept import Concept
from app.db.models.pyq_item import PyqItem
from app.db.models.subject import Subject
from app.db.session import async_session_factory
from scripts.cluster_recurring_questions import cluster_questions
from scripts.import_pyq_extracts import import_pyq_extracts
from scripts.parse_pyq_extracts import run_parse_pyq
from scripts.prepare_pyq_concept_review import prepare_review_sheet
from scripts.suggest_pyq_module_concepts import generate_module_concept_suggestions


def _make_ktu_paper_text(
    *,
    month_year: str = "December 2020",
    scheme: str = "2019 Scheme",
    q1_topic: str = "Define asymptotic notation Big O and Theta with examples.",
    inherit_13b: bool = False,
    bad_q20_marks: int = 4,
    notes: str = "None.",
    extra_row: str = "",
) -> str:
    lines: List[str] = [
        f"CST201 | DATA STRUCTURES | {month_year} | {scheme} | 100 | 3 Hours | 2",
        "PART | QUESTION NO | SUBPART | MARKS | QUESTION TEXT",
        f"A | 1 | | 3 | {q1_topic}",
        "A | 2 | | 3 | Derive Big O notation for f(n)=3n^3+2n+7.",
        "A | 3 | | 3 | Write any three applications of Stack.",
        "A | 4 | | 3 | Explain circular queue representation using arrays. [FIGURE]",
        "A | 5 | | 3 | What is dynamic memory allocation?",
        "A | 6 | | 3 | Write algorithm to count nodes in singly linked list.",
        "A | 7 | | 3 | Write inorder traversal of the following tree. [FIGURE]",
        "A | 8 | | 3 | Differentiate between complete binary tree and full binary tree.",
        "A | 9 | | 3 | Explain Max Heap with an example.",
        "A | 10 | | 3 | What is hashing? List two applications.",
        "B | 11 | a | 10 | Explain System Life Cycle in detail.",
        "B | 11 | b | 4 | Differentiate recursive and iterative algorithms.",
        "B | 12 | a | 10 | Explain best, worst, and average case analysis.",
        "B | 12 | b | 4 | Differentiate algorithm and pseudocode.",
        "B | 13 | a | 7 | Write algorithm to convert infix to postfix using stack.",
        f"B | 13 | b | {'INHERIT' if inherit_13b else '7'} | Evaluate postfix expression 5 3 + 8 2 - *.",
        "B | 14 | a | 10 | Convert P*(Q+R)/S to postfix notation.",
        "B | 14 | b | 4 | Write binary search algorithm and complexity.",
        "B | 15 | a | 10 | Insert node in doubly linked list.",
        "B | 15 | b | 4 | Explain first-fit and best-fit memory allocation.",
        "B | 16 | a | 10 | Represent polynomial using linked list.",
        "B | 16 | b | 4 | Delete a node in singly linked list.",
        "B | 17 | a | 10 | Insert element into binary search tree.",
        "B | 17 | b | 4 | Explain two graph representation methods.",
        "B | 18 | a | 10 | Write DFS algorithm on a graph.",
        "B | 18 | b | 4 | Construct BST for 2, 5, 1, 7, 10.",
        "B | 19 | a | 10 | Explain Quick sort algorithm with example.",
        "B | 19 | b | 4 | What is collision in hashing?",
        "B | 20 | a | 10 | Explain four hashing functions with examples.",
        f"B | 20 | b | {bad_q20_marks} | Compare selection sort and insertion sort.",
    ]
    if extra_row:
        lines.append(extra_row)
    lines.append(f"NOTES: {notes}")
    lines.append("CHECK:")
    return "\n".join(lines) + "\n"


def _read_csv(path: Path):
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_batch_two_papers_inherit_notes_warning_and_part_b_validation(tmp_path: Path):
    content_dir = tmp_path / "content"
    extracts_dir = content_dir / "CST201" / "pyq" / "extracts"
    parsed_dir = content_dir / "_parsed"
    extracts_dir.mkdir(parents=True)

    p1 = _make_ktu_paper_text(
        month_year="December 2020",
        inherit_13b=True,
        notes='* Question 19: sub-part letter "a" is not printed next to the first question, inferred from "b".',
    )
    p2 = _make_ktu_paper_text(
        month_year="June 2024 / December 2023",
        notes='* Header exam month/year is partially obscured by library stamp.',
    )
    p3_bad = _make_ktu_paper_text(
        month_year="December 2021",
        bad_q20_marks=6,  # Q20 sums to 16 != 14 -> fails Part B either/or validation
    )
    p4_non2019 = _make_ktu_paper_text(
        month_year="December 2018",
        scheme="2015 Scheme",
    )

    batch_text = (
        "===== PAPER 1: CST201_DATA_STRUCTURES_December_2020.pdf =====\n"
        + p1
        + "\n===== PAPER 2: CST201_DATA_STRUCTURES_December_2023_Supplementary_2.pdf =====\n"
        + p2
        + "\n===== PAPER 3: CST201_DATA_STRUCTURES_December_2021.pdf =====\n"
        + p3_bad
        + "\n===== PAPER 4: CST201_DATA_STRUCTURES_December_2018.pdf =====\n"
        + p4_non2019
    )
    (extracts_dir / "batch1.txt").write_text(batch_text, encoding="utf-8")

    res = run_parse_pyq(content_dir, parsed_dir, expected_course_code="CST201")
    assert res["papers_parsed"] == 4
    assert res["papers_passed"] == 2
    assert res["papers_warned"] == 2
    assert res["papers_failed"] == 2
    assert res["draft_items"] == 60  # 30 + 30 from the 2 passing papers

    drafts = _read_csv(parsed_dir / "pyq_items_draft.csv")
    # Paper 2 label comes from PDF filename ("December 2023 Supplementary"), not printed header
    p2_rows = [r for r in drafts if r["paper_label"] == "December 2023 Supplementary"]
    assert len(p2_rows) == 30
    assert "June 2024 / December 2023" in p2_rows[0]["header_printed"]

    # INHERIT marks resolved on Paper 1 Q13b and module rule applied
    q13b = [r for r in drafts if r["paper_label"] == "December 2020" and r["question_no"] == "13" and r["subpart"] == "b"][0]
    assert q13b["marks_raw"] == "INHERIT"
    assert q13b["marks_resolved"] == "7"
    assert q13b["module"] == "Module 2"

    manual = _read_csv(parsed_dir / "needs_manual.csv")
    by_label = {m["paper_label"]: m["reason"] for m in manual}
    assert "PART_B_QUESTION_MARKS_NOT_14" in by_label["December 2021"]
    assert "NON_2019_SCHEME" in by_label["December 2018"]

    reviews = _read_csv(parsed_dir / "pyq_review.csv")
    assert all(r["status"] == "WARNING" for r in reviews if r["paper_label"] in {"December 2020", "December 2023 Supplementary"})


def test_cluster_recurring_questions_and_override_persistence(tmp_path: Path):
    content_dir = tmp_path / "content"
    extracts_dir = content_dir / "CST201" / "pyq" / "extracts"
    parsed_dir = content_dir / "_parsed"
    extracts_dir.mkdir(parents=True)

    batch_text = (
        "===== PAPER 1: CST201_December_2020.pdf =====\n"
        + _make_ktu_paper_text(month_year="December 2020", q1_topic="Define asymptotic notation Big O and Theta with examples.")
        + "\n===== PAPER 2: CST201_May_2025.pdf =====\n"
        + _make_ktu_paper_text(month_year="May 2025", q1_topic="Define Big O and Theta asymptotic notation with suitable examples.")
    )
    (extracts_dir / "batch1.txt").write_text(batch_text, encoding="utf-8")

    run_parse_pyq(content_dir, parsed_dir)
    c_res = cluster_questions(parsed_dir)
    assert c_res["items"] == 60
    assert c_res["families"] == 30  # All 30 questions match across both papers

    families = _read_csv(parsed_dir / "question_families.csv")
    q1_fam = [f for f in families if "Big O" in f["representative_text"]][0]
    assert int(q1_fam["n_papers"]) == 2
    assert int(q1_fam["n_papers_in_course"]) == 2
    assert "suitable examples" in q1_fam["representative_text"]

    members = _read_csv(parsed_dir / "family_members.csv")
    may_q1_key = [m["item_key"] for m in members if m["paper_label"] == "May 2025" and m["question_no"] == "1"][0]
    with (parsed_dir / "family_overrides.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["item_key", "action", "target_family_id"])
        w.writeheader()
        w.writerow({"item_key": may_q1_key, "action": "split", "target_family_id": ""})

    c_res2 = cluster_questions(parsed_dir)
    assert c_res2["families"] == 31


@pytest.mark.asyncio
async def test_cross_module_candidate_flagging_and_dry_run_import(tmp_path: Path):
    content_dir = tmp_path / "content"
    extracts_dir = content_dir / "CST201" / "pyq" / "extracts"
    parsed_dir = content_dir / "_parsed"
    extracts_dir.mkdir(parents=True)

    # Put a Linear Search question in Module 1 slot (A Q1)
    p1 = _make_ktu_paper_text(
        month_year="December 2022",
        q1_topic="Compute the time complexity of linear search and binary search algorithms.",
    )
    (extracts_dir / "batch1.txt").write_text(
        "===== PAPER 1: CST201_December_2022.pdf =====\n" + p1,
        encoding="utf-8",
    )
    run_parse_pyq(content_dir, parsed_dir)
    cluster_questions(parsed_dir)

    async with async_session_factory() as db:
        subj = Subject(branch="CSE", semester="S3", code="CST201", name="Data Structures")
        db.add(subj)
        await db.flush()
        db.add_all([
            Concept(subject_id=subj.id, module="Module 1", topic="System Life Cycle and Algorithms", canonical_key="cst201.m1.slc"),
            Concept(subject_id=subj.id, module="Module 2", topic="Linear search and binary search algorithms", canonical_key="cst201.m2.search"),
            Concept(subject_id=subj.id, module="Module 3", topic="Singly and doubly linked lists", canonical_key="cst201.m3.lists"),
            Concept(subject_id=subj.id, module="Module 4", topic="Binary search trees and graph traversals", canonical_key="cst201.m4.trees"),
            Concept(subject_id=subj.id, module="Module 5", topic="Sorting and hashing techniques", canonical_key="cst201.m5.hashing"),
        ])
        await db.commit()

        # Dry-run import
        dry = await import_pyq_extracts(parsed_dir, db=db)
        assert dry.dry_run is True
        assert dry.inserted == 30
        assert (await db.execute(select(PyqItem))).scalars().all() == []

        # Suggestions from draft CSV
        sug_csv = parsed_dir / "pyq_concept_suggestions.csv"
        sug_res = await generate_module_concept_suggestions(
            sug_csv,
            subject_code="CST201",
            from_draft=parsed_dir / "pyq_items_draft.csv",
            db=db,
        )
        assert sug_res["total"] == 30
        assert sug_res["cross_module_candidates"] >= 1

        sugs = _read_csv(sug_csv)
        q1_sug = [s for s in sugs if s["question_no"] == "1"][0]
        assert q1_sug["module"] == "Module 1"  # Module NOT changed
        assert q1_sug["suggested_concept_key"] == "cst201.m1.slc"
        assert "Module 2: cst201.m2.search" in q1_sug["cross_module_candidate"]

        # Review sheet includes the cross-module candidate row
        sheet_csv = parsed_dir / "pyq_concept_review_sheet.csv"
        prepare_review_sheet(sug_csv, sheet_csv, high_sample_size=5, seed=42)
        sheet_rows = _read_csv(sheet_csv)
        assert any(r["question_no"] == "1" and r["cross_module_candidate"] for r in sheet_rows)


def test_clustering_blocks_cross_module_and_key_term_conflicts(tmp_path: Path):
    parsed_dir = tmp_path / "_parsed"
    parsed_dir.mkdir()
    draft_path = parsed_dir / "pyq_items_draft.csv"
    rows = [
        # Identical wording in Module 2 vs Module 3 -> must NOT merge across modules
        {
            "course_code": "CST201", "paper_label": "December 2020", "exam_month": "December", "exam_year": "2020",
            "scheme_printed": "2019", "part": "B", "question_no": "13", "subpart": "a", "marks_raw": "10",
            "marks_resolved": "10", "question_text": "Write an algorithm to add two polynomials.", "has_figure": "false",
            "module": "Module 2", "module_source": "ktu_2019_rule",
        },
        {
            "course_code": "CST201", "paper_label": "December 2021", "exam_month": "December", "exam_year": "2021",
            "scheme_printed": "2019", "part": "B", "question_no": "16", "subpart": "a", "marks_raw": "10",
            "marks_resolved": "10", "question_text": "Write an algorithm to add two polynomials.", "has_figure": "false",
            "module": "Module 3", "module_source": "ktu_2019_rule",
        },
        # Medium-similarity AND >= 0.80 high-similarity pairs differing in key DS word (BFS vs DFS) -> must NOT merge
        {
            "course_code": "CST201", "paper_label": "December 2020", "exam_month": "December", "exam_year": "2020",
            "scheme_printed": "2019", "part": "B", "question_no": "17", "subpart": "a", "marks_raw": "10",
            "marks_resolved": "10", "question_text": "Write an algorithm to perform BFS traversal on a graph with example.", "has_figure": "false",
            "module": "Module 4", "module_source": "ktu_2019_rule",
        },
        {
            "course_code": "CST201", "paper_label": "December 2021", "exam_month": "December", "exam_year": "2021",
            "scheme_printed": "2019", "part": "B", "question_no": "17", "subpart": "a", "marks_raw": "10",
            "marks_resolved": "10", "question_text": "Write an algorithm to perform DFS traversal on a graph with example.", "has_figure": "false",
            "module": "Module 4", "module_source": "ktu_2019_rule",
        },
    ]
    with draft_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    res = cluster_questions(parsed_dir)
    assert res["families"] == 4  # None of the 4 items merged
    rev = _read_csv(parsed_dir / "family_review.csv")
    assert any(r["suggested_action"].startswith("conflict_guard:") for r in rev)


@pytest.mark.asyncio
async def test_numbered_review_sheet_choices_ok_number_and_zero(tmp_path: Path):
    from scripts.apply_pyq_concept_reviews import apply_concept_reviews
    from scripts.prepare_pyq_concept_review import format_module_options

    async with async_session_factory() as db:
        subj = Subject(branch="CSE", semester="S3", code="CST201", name="Data Structures")
        db.add(subj)
        await db.flush()
        c1 = Concept(subject_id=subj.id, module="Module 1", topic="System Life Cycle", canonical_key="cst201.m1.slc")
        c2 = Concept(subject_id=subj.id, module="Module 1", topic="Asymptotic Notation", canonical_key="cst201.m1.asymp")
        db.add_all([c1, c2])
        await db.flush()

        q1 = PyqItem(subject_id=subj.id, exam_year=2020, part="A", module="Module 1", question_no="1", marks=3, question_text="Q1", review_status="DRAFT")
        q2 = PyqItem(subject_id=subj.id, exam_year=2020, part="A", module="Module 1", question_no="2", marks=3, question_text="Q2", review_status="DRAFT")
        q3 = PyqItem(subject_id=subj.id, exam_year=2021, part="A", module="Module 1", question_no="1", marks=3, question_text="Q3", review_status="DRAFT")
        db.add_all([q1, q2, q3])
        await db.commit()

        opts_str = format_module_options([(c1.canonical_key, c1.topic), (c2.canonical_key, c2.topic)])
        sug_csv = tmp_path / "suggestions.csv"
        sheet_csv = tmp_path / "review_sheet.csv"
        sug_rows = [
            {"pyq_item_id": str(q1.id), "module": "Module 1", "suggested_concept_id": str(c1.id), "suggested_concept_key": c1.canonical_key, "suggested_concept_topic": c1.topic, "confidence": "medium", "score": "0.60", "cross_module_candidate": ""},
            {"pyq_item_id": str(q2.id), "module": "Module 1", "suggested_concept_id": str(c1.id), "suggested_concept_key": c1.canonical_key, "suggested_concept_topic": c1.topic, "confidence": "medium", "score": "0.60", "cross_module_candidate": ""},
            {"pyq_item_id": str(q3.id), "module": "Module 1", "suggested_concept_id": str(c1.id), "suggested_concept_key": c1.canonical_key, "suggested_concept_topic": c1.topic, "confidence": "medium", "score": "0.60", "cross_module_candidate": ""},
        ]
        with sug_csv.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(sug_rows[0].keys()))
            w.writeheader()
            w.writerows(sug_rows)

        prepare_review_sheet(sug_csv, sheet_csv, module_options={"Module 1": opts_str})
        sheet_rows = _read_csv(sheet_csv)
        sheet_rows[0]["reviewer_choice"] = "ok"  # approve c1
        sheet_rows[1]["reviewer_choice"] = "2"   # change to c2
        sheet_rows[2]["reviewer_choice"] = "0"   # reject -> None
        with sheet_csv.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(sheet_rows[0].keys()))
            w.writeheader()
            w.writerows(sheet_rows)

        res = await apply_concept_reviews(
            sug_csv,
            sheet_csv,
            apply_writes=True,
            i_know_this_is_dev=True,
            db=db,
            database_url="sqlite+aiosqlite:///:memory:",
            app_env="test",
        )
        assert res["applied_explicit"] == 2
        await db.refresh(q1)
        await db.refresh(q2)
        await db.refresh(q3)
        assert q1.concept_id == c1.id
        assert q2.concept_id == c2.id
        assert q3.concept_id is None


@pytest.mark.asyncio
async def test_import_sets_part_b_choice_group_and_effective_marks_20_per_module(tmp_path: Path):
    from app.services.exam_weights import compute_concept_weights

    content_dir = tmp_path / "content"
    extracts_dir = content_dir / "CST201" / "pyq" / "extracts"
    parsed_dir = content_dir / "_parsed"
    extracts_dir.mkdir(parents=True)
    (extracts_dir / "batch1.txt").write_text(
        "===== PAPER 1: CST201_December_2020.pdf =====\n" + _make_ktu_paper_text(month_year="December 2020"),
        encoding="utf-8",
    )
    run_parse_pyq(content_dir, parsed_dir)
    cluster_questions(parsed_dir)

    async with async_session_factory() as db:
        subj = Subject(branch="CSE", semester="S3", code="CST201", name="Data Structures")
        db.add(subj)
        await db.flush()
        c_m1 = Concept(subject_id=subj.id, module="Module 1", topic="M1 Concept", canonical_key="cst201.m1.c")
        db.add(c_m1)
        await db.commit()

        await import_pyq_extracts(
            parsed_dir,
            apply_writes=True,
            i_know_this_is_dev=True,
            db=db,
            database_url="sqlite+aiosqlite:///:memory:",
            app_env="test",
        )

        items = (await db.execute(select(PyqItem).where(PyqItem.subject_id == subj.id))).scalars().all()
        assert len(items) == 30
        assert all(it.choice_group is None for it in items if it.part == "A")
        assert all(it.choice_group == f"PART_B_{it.module}" for it in items if it.part == "B")

        # Assign all Module 1 items (6 Part A + 28 Part B raw = 34 raw) to c_m1
        for it in items:
            if it.module == "Module 1":
                it.concept_id = c_m1.id
        await db.commit()

        weights = await compute_concept_weights(db, subj.id, only_reviewed=False)
        assert weights.total_marks == 100.0  # 5 modules x 20 effective marks
        assert weights.tagged_marks == 20.0  # 6 (Part A) + 14 (half of 28 Part B)
        assert len(weights.concepts) == 1
        assert weights.concepts[0].total_effective_marks == 20.0


@pytest.mark.asyncio
async def test_apply_reviews_resolves_composite_keys_via_family_map_and_marks_reviewed(tmp_path: Path):
    from scripts.apply_pyq_concept_reviews import apply_concept_reviews
    from scripts.prepare_pyq_concept_review import format_module_options

    async with async_session_factory() as db:
        subj = Subject(branch="CSE", semester="S3", code="CST201", name="Data Structures")
        db.add(subj)
        await db.flush()
        c1 = Concept(subject_id=subj.id, module="Module 1", topic="System Life Cycle", canonical_key="cst201.m1.slc")
        c2 = Concept(subject_id=subj.id, module="Module 1", topic="Asymptotic Notation", canonical_key="cst201.m1.asymp")
        db.add_all([c1, c2])
        await db.flush()

        q1 = PyqItem(subject_id=subj.id, exam_year=2020, part="A", module="Module 1", question_no="1", marks=3, question_text="Q1", review_status="DRAFT")
        q2 = PyqItem(subject_id=subj.id, exam_year=2020, part="A", module="Module 1", question_no="2", marks=3, question_text="Q2", review_status="DRAFT")
        q3 = PyqItem(subject_id=subj.id, exam_year=2021, part="B", module="Module 1", question_no="11", marks=7, question_text="Q3", review_status="DRAFT")
        q4 = PyqItem(subject_id=subj.id, exam_year=2022, part="A", module="Module 1", question_no="1", marks=3, question_text="Q4", review_status="DRAFT")
        db.add_all([q1, q2, q3, q4])
        await db.commit()

        fmap_csv = tmp_path / "pyq_family_map.csv"
        fmap_rows = [
            {"pyq_item_id": str(q1.id), "course_code": "CST201", "paper_label": "December 2020", "part": "A", "question_no": "1", "subpart": "", "family_id": "cst201.fam.001"},
            {"pyq_item_id": str(q2.id), "course_code": "CST201", "paper_label": "December 2020", "part": "A", "question_no": "2", "subpart": "", "family_id": "cst201.fam.002"},
            {"pyq_item_id": str(q3.id), "course_code": "CST201", "paper_label": "December 2021", "part": "B", "question_no": "11", "subpart": "a", "family_id": "cst201.fam.003"},
            {"pyq_item_id": str(q4.id), "course_code": "CST201", "paper_label": "December 2022", "part": "A", "question_no": "1", "subpart": "", "family_id": "cst201.fam.004"},
        ]
        with fmap_csv.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(fmap_rows[0].keys()))
            w.writeheader()
            w.writerows(fmap_rows)

        opts_str = format_module_options([(c1.canonical_key, c1.topic), (c2.canonical_key, c2.topic)])
        sug_csv = tmp_path / "pyq_concept_suggestions.csv"
        sheet_csv = tmp_path / "pyq_concept_review_sheet.csv"
        sug_rows = [
            {"pyq_item_id": "CST201|December 2020|A|1|", "module": "Module 1", "suggested_concept_id": str(c1.id), "suggested_concept_key": c1.canonical_key, "suggested_concept_topic": c1.topic, "confidence": "medium", "score": "0.60", "cross_module_candidate": ""},
            {"pyq_item_id": "CST201|December 2020|A|2|", "module": "Module 1", "suggested_concept_id": str(c1.id), "suggested_concept_key": c1.canonical_key, "suggested_concept_topic": c1.topic, "confidence": "medium", "score": "0.60", "cross_module_candidate": ""},
            {"pyq_item_id": "CST201|December 2021|B|11|a", "module": "Module 1", "suggested_concept_id": str(c1.id), "suggested_concept_key": c1.canonical_key, "suggested_concept_topic": c1.topic, "confidence": "medium", "score": "0.60", "cross_module_candidate": ""},
            {"pyq_item_id": "CST201|December 2022|A|1|", "module": "Module 1", "suggested_concept_id": str(c2.id), "suggested_concept_key": c2.canonical_key, "suggested_concept_topic": c2.topic, "confidence": "high", "score": "0.95", "cross_module_candidate": ""},
            {"pyq_item_id": "CST201|Missing Paper|A|99|", "module": "Module 1", "suggested_concept_id": str(c1.id), "suggested_concept_key": c1.canonical_key, "suggested_concept_topic": c1.topic, "confidence": "high", "score": "0.95", "cross_module_candidate": ""},
        ]
        with sug_csv.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(sug_rows[0].keys()))
            w.writeheader()
            w.writerows(sug_rows)

        prepare_review_sheet(sug_csv, sheet_csv, module_options={"Module 1": opts_str}, high_sample_size=0)
        sheet_rows = _read_csv(sheet_csv)
        choices = {r["pyq_item_id"]: r for r in sheet_rows}
        choices["CST201|December 2020|A|1|"]["reviewer_choice"] = "ok"
        choices["CST201|December 2020|A|2|"]["reviewer_choice"] = "2"
        choices["CST201|December 2021|B|11|a"]["reviewer_choice"] = "0"
        with sheet_csv.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(sheet_rows[0].keys()))
            w.writeheader()
            w.writerows(sheet_rows)

        res = await apply_concept_reviews(
            sug_csv,
            sheet_csv,
            family_map_csv=fmap_csv,
            apply_writes=True,
            i_know_this_is_dev=True,
            min_samples=0,
            min_wilson_low=0.0,
            db=db,
            database_url="sqlite+aiosqlite:///:memory:",
            app_env="test",
        )
        assert res["resolved_keys"] == 4
        assert res["unresolved_keys_count"] == 1
        assert res["unresolved_keys"] == ["CST201|Missing Paper|A|99|"]
        assert res["applied_explicit"] == 2
        assert res["rejected_explicit"] == 1
        assert res["bulk_accepted_high"] == 1
        assert res["would_mark_reviewed"] == 3

        for obj in (q1, q2, q3, q4):
            await db.refresh(obj)
        assert q1.concept_id == c1.id and q1.review_status == "REVIEWED"
        assert q2.concept_id == c2.id and q2.review_status == "REVIEWED"
        assert q3.concept_id is None and q3.review_status == "DRAFT"
        assert q4.concept_id == c2.id and q4.review_status == "REVIEWED"
