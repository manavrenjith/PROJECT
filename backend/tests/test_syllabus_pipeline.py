"""Tests for syllabus extraction -> concept proposal -> dry-run/idempotent import pipeline."""

import csv
from pathlib import Path

import pytest
from sqlalchemy import select

from app.db.models.concept import Concept
from app.db.models.subject import Subject
from app.db.session import async_session_factory
from scripts.import_syllabus_concepts import import_syllabus_concepts
from scripts.load_extracted_syllabus import run_parse
from scripts.propose_concept_groups import propose_groups


_CST201_FIXTURE = """CST201 | DATA STRUCTURES | PCC | 3-1-0 | 4 | SEMESTER -3 | 224-234

MODULE NO | MODULE TITLE | HOURS | TOPICS
2 | Arrays and Searching | UNCLEAR | Stacks ; Queues-Circular Queues ; Double Ended Queues ; Evaluation of Expressions ; Linear Search and Binary Search

COURSE OUTCOMES
CO1 | Design an algorithm for a computational task (Cognitive Knowledge Level: Apply)

TEXT BOOKS
1. Ellis Horowitz, Fundamentals of Data Structures in C

REFERENCE BOOKS
1. Samanta D., Classic Data Structures, Prentice Hall India.

CST201 | TEACHING PLAN | PAGES 232-234

MODULE NO | LECTURE NO | TOPIC | HOURS | PAGE
2 | 2.4 | Stacks | 1 | 233
2 | 2.8 | Conversion and Evaluation of Expressions (Lecture 1) | 1 | 233
2 | 2.9 | Conversion and Evaluation of Expressions (Lecture 2) | 1 | 233
2 | 2.10 | Linear Search and Binary Search | 1 | 233
"""

_CST203_FIXTURE = """CST203 | Logic System Design | PCC | 3-1-0 | 4 | SEMESTER -3 | 235-245

MODULE NO | MODULE TITLE | HOURS | TEACHING_PLAN_HOURS | TOPICS | PAGE
IV | Sequential logic circuits: | UNCLEAR | 3 | Flip-flops- SR, JK, T and D ; Registers | 238
V | Shift registers | UNCLEAR | 4 | Shift registers ; Ring counter | 238

TEACHING PLAN | PAGES 242-245
MODULE NO | LECTURE NO | TOPIC | HOURS | PAGE
4 | 4.1 | Flip flops: SR, JK, T and D flip- flops (Lecture 1) | 1 | 244
4 | 4.2 | Flip flops: SR, JK, T and D flip- flops (Lecture 2) | 1 | 244
5 | 5.1 | Shift Registers - Serial In Serial Out. | 1 | 244
5 | 5.2 | Ring Counter | 1 | 245

NOTES
Module V: the PDF has three subheadings. "Shift registers" is used as the title, and "Arithmetic algorithms" is kept inside TOPICS.
"""

_CST205_FIXTURE = """CST205 | OBJECT ORIENTED PROGRAMMING USING JAVA | PCC | 3-1-0 | 4 | SEMESTER -3 | 246-257

MODULE NO | MODULE TITLE | HOURS | TEACHING_PLAN_HOURS | TOPICS | PAGE
5 | Graphical User Interface and Database support of Java | UNCLEAR | 2 | Java DataBase Connectivity (JDBC) - create table, delete, insert, select | 250

TEACHING PLAN | PAGES 255-257
MODULE NO | LECTURE NO | TOPIC | HOURS | PAGE
5 | 5.7 | Creating and Executing Queries – create table, delete, insert, select. | 1 | 257
5 | 5.8 | Creating and Executing Queries – create table, delete, insert, select. | 1 | 257
"""


def _read_csv(path: Path):
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_parse_handles_roman_missing_tp_duplicates_and_hours_mismatch(tmp_path: Path):
    ext_dir = tmp_path / "_extracted"
    parsed_dir = tmp_path / "_parsed"
    ext_dir.mkdir()
    (ext_dir / "CST201.txt").write_text(_CST201_FIXTURE, encoding="utf-8")
    (ext_dir / "CST203.txt").write_text(_CST203_FIXTURE, encoding="utf-8")
    (ext_dir / "CST205.txt").write_text(_CST205_FIXTURE, encoding="utf-8")

    counts = run_parse(ext_dir, parsed_dir)
    assert counts["courses"] == 3
    assert counts["modules"] == 4
    assert counts["lectures"] == 10

    modules = _read_csv(parsed_dir / "modules.csv")
    cst201_m2 = [m for m in modules if m["course_code"] == "CST201"][0]
    assert cst201_m2["teaching_plan_hours"] == ""
    assert cst201_m2["syllabus_hours"] == ""

    cst203_m4 = [m for m in modules if m["course_code"] == "CST203" and m["module_no"] == "4"][0]
    assert cst203_m4["title"] == "Sequential logic circuits"  # trailing colon stripped
    cst203_m5 = [m for m in modules if m["course_code"] == "CST203" and m["module_no"] == "5"][0]
    assert cst203_m5["title_provisional"] == "true"

    lectures = _read_csv(parsed_dir / "lectures.csv")
    lec_ids = [l["lecture_id"] for l in lectures if l["course_code"] == "CST201"]
    assert "2.10" in lec_ids  # kept as TEXT, not truncated to 2.1
    l28 = [l for l in lectures if l["lecture_id"] == "2.8"][0]
    assert l28["part"] == "Lecture 1"
    assert l28["topic"] == "Conversion and Evaluation of Expressions"

    reviews = _read_csv(parsed_dir / "review.csv")
    check_names = {(r["course_code"], r["check_name"]) for r in reviews}
    assert ("CST203", "MODULE_HOURS_MISMATCH") in check_names
    assert ("CST203", "PROVISIONAL_MODULE_TITLE") in check_names
    assert ("CST201", "COURSE_TOTAL_HOURS_NOT_45") in check_names
    assert ("CST205", "IDENTICAL_LECTURE_TEXT") in check_names


def test_propose_concept_groups_merges_parts(tmp_path: Path):
    ext_dir = tmp_path / "_extracted"
    parsed_dir = tmp_path / "_parsed"
    ext_dir.mkdir()
    (ext_dir / "CST201.txt").write_text(_CST201_FIXTURE, encoding="utf-8")
    run_parse(ext_dir, parsed_dir)

    draft = propose_groups(parsed_dir, target_groups=3)
    assert len(draft) == 3
    assert all(r["status"] == "proposed" for r in draft)
    # 2.8 and 2.9 were merged before grouping, so they stay in the same group
    all_lec_lists = [r["lecture_ids"].split(",") for r in draft]
    assert any("2.8" in lst and "2.9" in lst for lst in all_lec_lists)


@pytest.mark.asyncio
async def test_import_dry_run_guards_and_idempotency(tmp_path: Path):
    ext_dir = tmp_path / "_extracted"
    parsed_dir = tmp_path / "_parsed"
    ext_dir.mkdir()
    (ext_dir / "CST201.txt").write_text(_CST201_FIXTURE, encoding="utf-8")
    (ext_dir / "CST203.txt").write_text(_CST203_FIXTURE, encoding="utf-8")
    run_parse(ext_dir, parsed_dir)
    propose_groups(parsed_dir, target_groups=2)

    draft_path = parsed_dir / "concept_groups_draft.csv"
    rows = _read_csv(draft_path)
    # Approve only CST201 rows, keep CST203 as proposed
    for r in rows:
        if r["course_code"] == "CST201":
            r["status"] = "approved"
    with draft_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    async with async_session_factory() as db:
        # 1. Dry-run (default apply_writes=False) writes nothing
        dry_res = await import_syllabus_concepts(parsed_dir, db=db)
        assert dry_res.dry_run is True
        assert dry_res.approved_rows == 2
        assert (await db.execute(select(Subject))).scalars().all() == []
        assert (await db.execute(select(Concept))).scalars().all() == []

        # 2. --yes without --i-know-this-is-dev is refused
        with pytest.raises(RuntimeError, match="i-know-this-is-dev"):
            await import_syllabus_concepts(
                parsed_dir,
                apply_writes=True,
                i_know_this_is_dev=False,
                db=db,
                database_url="sqlite+aiosqlite:///:memory:",
                app_env="test",
            )

        # 3. Non-local DB URL is refused even with --i-know-this-is-dev
        with pytest.raises(RuntimeError, match="supabase"):
            await import_syllabus_concepts(
                parsed_dir,
                apply_writes=True,
                i_know_this_is_dev=True,
                db=db,
                database_url="postgresql+asyncpg://u:p@db.proj.supabase.co:5432/postgres",
                app_env="development",
            )

        # 4. Real apply creates subjects + approved concepts + sidecar CSV
        res1 = await import_syllabus_concepts(
            parsed_dir,
            apply_writes=True,
            i_know_this_is_dev=True,
            db=db,
            database_url="sqlite+aiosqlite:///:memory:",
            app_env="test",
        )
        assert res1.dry_run is False
        assert res1.subjects_created == 2
        assert res1.concepts_created == 2
        assert res1.sidecar_mappings_written == 4

        concepts = (await db.execute(select(Concept))).scalars().all()
        assert len(concepts) == 2
        assert all(c.module == "Module 2" for c in concepts)
        assert (parsed_dir / "lecture_concept_map.csv").exists()

        # 5. Second run is idempotent: creates 0 new subjects or concepts
        res2 = await import_syllabus_concepts(
            parsed_dir,
            apply_writes=True,
            i_know_this_is_dev=True,
            db=db,
            database_url="sqlite+aiosqlite:///:memory:",
            app_env="test",
        )
        assert res2.subjects_created == 0
        assert res2.subjects_found == 2
        assert res2.concepts_created == 0
        assert res2.concepts_existing == 2
