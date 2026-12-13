"""Tests for PYQ extract parsing, recurring-question clustering, and dry-run import."""

import csv
from pathlib import Path

import pytest
from sqlalchemy import select

from app.db.models.pyq_item import PyqItem
from app.db.models.subject import Subject
from app.db.session import async_session_factory
from scripts.cluster_recurring_questions import cluster_questions
from scripts.import_pyq_extracts import import_pyq_extracts
from scripts.parse_pyq_extracts import run_parse_pyq


_DEC_2020_PAPER = """CST201 | DATA STRUCTURES | December 2020 | 2019 | 100 | 3 hours | 1-2
PART | QUESTION NO | SUBPART | MARKS | QUESTION TEXT
A | 1 | - | 3 | Define asymptotic notation Big O and Theta with examples.
A | 3 | - | 3 | Explain circular queue representation using arrays. [FIGURE]
B | 13 | a | 7 | Write an algorithm to convert infix expression to postfix expression using stack.
B | 13 | b | INHERIT | Evaluate the postfix expression 5 3 + 8 2 - *.
"""

_MAY_2025_PAPER = """CST201 | DATA STRUCTURES | May 2025 | 2019 | 100 | 3 hours | 1-2
PART | QUESTION NO | SUBPART | MARKS | QUESTION TEXT
A | 1 | - | 3 | Define Big O and Theta asymptotic notation with suitable examples.
A | 3 | - | 3 | Explain array representation of circular queue with diagram.
B | 13 | a | 7 | Write algorithm for infix to postfix conversion using stack data structure.
B | 99 | a | UNCLEAR | Explain an unnumbered legacy question.
"""

_NON_2019_PAPER = """CST201 | DATA STRUCTURES | December 2018 | 2015 | 100 | 3 hours | 1-2
PART | QUESTION NO | SUBPART | MARKS | QUESTION TEXT
A | 1 | - | 3 | Legacy 2015 scheme question on arrays.
"""


def _read_csv(path: Path):
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_parse_inherit_marks_module_rule_and_non_2019_exclusion(tmp_path: Path):
    content_dir = tmp_path / "content"
    pyq_dir = content_dir / "CST201" / "pyq"
    parsed_dir = content_dir / "_parsed"
    pyq_dir.mkdir(parents=True)

    (pyq_dir / "dec_2020_regular.txt").write_text(_DEC_2020_PAPER, encoding="utf-8")
    (pyq_dir / "may_2025_supp.txt").write_text(_MAY_2025_PAPER, encoding="utf-8")
    (pyq_dir / "dec_2018.txt").write_text(_NON_2019_PAPER, encoding="utf-8")

    res = run_parse_pyq(content_dir, parsed_dir)
    assert res["papers_parsed"] == 3
    assert res["papers_excluded"] == 1
    assert res["draft_items"] == 8  # 4 from Dec 2020 + 4 from May 2025

    drafts = _read_csv(parsed_dir / "pyq_items_draft.csv")
    assert all(r["scheme_printed"] == "2019" for r in drafts)

    # Check INHERIT marks on Dec 2020 B Q13 subpart b
    q13b = [r for r in drafts if r["paper_label"] == "December 2020 Regular" and r["question_no"] == "13" and r["subpart"] == "b"][0]
    assert q13b["marks_raw"] == "INHERIT"
    assert q13b["marks_resolved"] == "7"
    assert q13b["module"] == "Module 2"

    # Check [FIGURE] detection
    q3_2020 = [r for r in drafts if r["paper_label"] == "December 2020 Regular" and r["question_no"] == "3"][0]
    assert q3_2020["has_figure"] == "true"

    # Check out-of-range Q99 leaves module blank and flags MISSING_MODULE
    q99 = [r for r in drafts if r["question_no"] == "99"][0]
    assert q99["module"] == ""

    reviews = _read_csv(parsed_dir / "pyq_review.csv")
    checks = {r["check_name"] for r in reviews}
    assert "NON_2019_SCHEME" in checks
    assert "UNCLEAR_CELL" in checks
    assert "MISSING_MODULE" in checks
    assert "MARKS_SUM_MISMATCH" in checks

    # Override --include-scheme includes 2015 paper
    res_inc = run_parse_pyq(content_dir, parsed_dir, include_schemes={"2019", "2015"})
    assert res_inc["papers_excluded"] == 0
    assert res_inc["draft_items"] == 9


def test_cluster_recurring_questions_and_override_persistence(tmp_path: Path):
    content_dir = tmp_path / "content"
    pyq_dir = content_dir / "CST201" / "pyq"
    parsed_dir = content_dir / "_parsed"
    pyq_dir.mkdir(parents=True)
    (pyq_dir / "dec_2020_regular.txt").write_text(_DEC_2020_PAPER, encoding="utf-8")
    (pyq_dir / "may_2025_supp.txt").write_text(_MAY_2025_PAPER, encoding="utf-8")

    run_parse_pyq(content_dir, parsed_dir)
    c_res = cluster_questions(parsed_dir)
    assert c_res["items"] == 8
    assert c_res["families"] < 8  # Q1 / Q13a clustered across papers

    families = _read_csv(parsed_dir / "question_families.csv")
    multi_paper = [f for f in families if int(f["n_papers"]) == 2]
    assert len(multi_paper) >= 1
    assert any("December 2020 Regular; May 2025 Supplementary" in f["papers"] for f in multi_paper)
    # Representative text is most recent wording (May 2025)
    q1_fam = [f for f in multi_paper if "Big O" in f["representative_text"]][0]
    assert "suitable examples" in q1_fam["representative_text"]

    # Add a persistent split override for May 2025 Q1 and re-run
    members = _read_csv(parsed_dir / "family_members.csv")
    may_q1_key = [m["item_key"] for m in members if m["paper_label"] == "May 2025 Supplementary" and m["question_no"] == "1"][0]
    with (parsed_dir / "family_overrides.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["item_key", "action", "target_family_id"])
        w.writeheader()
        w.writerow({"item_key": may_q1_key, "action": "split", "target_family_id": ""})

    c_res2 = cluster_questions(parsed_dir)
    assert c_res2["families"] == c_res["families"] + 1
    members2 = _read_csv(parsed_dir / "family_members.csv")
    split_row = [m for m in members2 if m["item_key"] == may_q1_key][0]
    assert "split" in split_row["family_id"]


@pytest.mark.asyncio
async def test_import_pyq_extracts_dry_run_guard_and_idempotency(tmp_path: Path):
    content_dir = tmp_path / "content"
    pyq_dir = content_dir / "CST201" / "pyq"
    parsed_dir = content_dir / "_parsed"
    pyq_dir.mkdir(parents=True)
    (pyq_dir / "dec_2020_regular.txt").write_text(_DEC_2020_PAPER, encoding="utf-8")
    run_parse_pyq(content_dir, parsed_dir)
    cluster_questions(parsed_dir)

    async with async_session_factory() as db:
        subj = Subject(branch="CSE", semester="S3", code="CST201", name="Data Structures")
        db.add(subj)
        await db.commit()

        # 1. Dry-run writes nothing
        dry = await import_pyq_extracts(parsed_dir, db=db)
        assert dry.dry_run is True
        assert dry.inserted == 4
        assert (await db.execute(select(PyqItem))).scalars().all() == []

        # 2. Supabase URL refused on --yes
        with pytest.raises(RuntimeError, match="supabase"):
            await import_pyq_extracts(
                parsed_dir,
                apply_writes=True,
                i_know_this_is_dev=True,
                db=db,
                database_url="postgresql+asyncpg://u:p@db.xyz.supabase.co:5432/postgres",
                app_env="development",
            )

        # 3. Localhost wrong DB name refused without --allow-db-name
        with pytest.raises(RuntimeError, match="padam_demo"):
            await import_pyq_extracts(
                parsed_dir,
                apply_writes=True,
                i_know_this_is_dev=True,
                db=db,
                database_url="postgresql+asyncpg://u:p@127.0.0.1:5432/wrong_db",
                app_env="development",
            )

        # 4. Real apply inserts items with review_status='DRAFT', concept_id=None, + sidecar
        res1 = await import_pyq_extracts(
            parsed_dir,
            apply_writes=True,
            i_know_this_is_dev=True,
            db=db,
            database_url="sqlite+aiosqlite:///:memory:",
            app_env="test",
        )
        assert res1.dry_run is False
        assert res1.inserted == 4
        assert res1.sidecar_rows_written == 4
        items = (await db.execute(select(PyqItem))).scalars().all()
        assert len(items) == 4
        assert all(it.review_status == "DRAFT" and it.concept_id is None for it in items)
        assert (parsed_dir / "pyq_family_map.csv").exists()

        # 5. Second run is idempotent
        res2 = await import_pyq_extracts(
            parsed_dir,
            apply_writes=True,
            i_know_this_is_dev=True,
            db=db,
            database_url="sqlite+aiosqlite:///:memory:",
            app_env="test",
        )
        assert res2.inserted == 0
        assert res2.already_present == 4
