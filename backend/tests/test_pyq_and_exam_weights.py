import csv
import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings, get_settings
from app.db.models.concept import Concept
from app.db.models.pyq_item import PyqItem
from app.db.models.subject import Subject
from app.db.session import async_session_factory
from app.services.concepts import resolve_concept
from app.services.exam_weights import compute_concept_weights
from scripts.import_pyq_items import import_pyq_csv
from scripts.suggest_pyq_concepts import suggest_pyq_concepts


async def _create_subject(code: str = "CST401", name: str = "Artificial Intelligence") -> Subject:
    async with async_session_factory() as db:
        subj = Subject(
            code=code,
            name=name,
            branch="CSE",
            semester="S7",
            description=f"Syllabus for {name}",
        )
        db.add(subj)
        await db.commit()
        await db.refresh(subj)
        return subj


# ==============================================================================
# 1. IMPORTER TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_pyq_importer_valid_template_and_idempotency():
    """Verify template CSV imports cleanly, respects REVIEWED/DRAFT, and re-import is idempotent."""
    subj = await _create_subject("CST401", "Artificial Intelligence")
    template_path = (
        Path(__file__).resolve().parent.parent.parent
        / "docs"
        / "templates"
        / "pyq_items_template.csv"
    )
    assert template_path.exists()

    dry = await import_pyq_csv(template_path, dry_run=True)
    assert dry.total_rows == 2
    assert dry.valid_rows == 2
    assert dry.would_insert == 2
    assert dry.inserted == 0
    assert dry.aborted is False

    async with async_session_factory() as db:
        assert len((await db.execute(select(PyqItem))).scalars().all()) == 0
        assert len((await db.execute(select(Concept))).scalars().all()) == 0

    first = await import_pyq_csv(template_path)
    assert first.inserted == 2
    assert first.skipped_existing == 0
    assert first.aborted is False

    # Re-importing the exact same CSV must not create duplicates
    second = await import_pyq_csv(template_path)
    assert second.inserted == 0
    assert second.skipped_existing == 2
    assert second.aborted is False

    async with async_session_factory() as db:
        items = (
            await db.execute(select(PyqItem).where(PyqItem.subject_id == subj.id))
        ).scalars().all()
        assert len(items) == 2
        assert all(it.concept_id is not None for it in items)
        assert all(it.review_status == "REVIEWED" for it in items)


@pytest.mark.asyncio
async def test_pyq_importer_invalid_all_or_nothing_and_allow_partial(tmp_path: Path):
    """Verify all-or-nothing aborts on any invalid row while --allow-partial imports valid rows only."""
    await _create_subject("CST401", "Artificial Intelligence")
    csv_file = tmp_path / "mixed.csv"
    csv_file.write_text(
        "\n".join(
            [
                "subject_code,exam_year,exam_session,paper_code,part,module,question_no,sub_part,marks,choice_group,concept_topic,question_text,review_status,reviewed_by",
                'CST401,2024,May 2024,P1,A,Module 1,1,,3,,State Space Search,"Define state space search.",',
                'CST401,2024,May 2024,P1,C,Module 1,2,,-5,,A* Search,"Invalid part and negative marks.",DRAFT,',
                'UNKNOWN,1980,May 2024,P1,A,Module 1,3,,3,,,Unknown subject and bad year.,BAD_STATUS,',
            ]
        ),
        encoding="utf-8",
    )

    # Default all-or-nothing: nothing inserted
    aborted = await import_pyq_csv(csv_file)
    assert aborted.aborted is True
    assert aborted.inserted == 0
    assert len(aborted.errors) == 2
    assert [e.row_number for e in aborted.errors] == [2, 3]

    async with async_session_factory() as db:
        assert len((await db.execute(select(PyqItem))).scalars().all()) == 0

    # --allow-partial: imports the 1 valid row (defaulting review_status to DRAFT) and skips the 2 invalid rows
    partial = await import_pyq_csv(csv_file, allow_partial=True)
    assert partial.aborted is False
    assert partial.inserted == 1
    assert partial.skipped_invalid == 2
    assert len(partial.errors) == 2

    async with async_session_factory() as db:
        items = (await db.execute(select(PyqItem))).scalars().all()
        assert len(items) == 1
        assert items[0].review_status == "DRAFT"
        assert items[0].question_no == "1"


@pytest.mark.asyncio
async def test_pyq_duplicate_null_handling(tmp_path: Path):
    """Verify NULL exam_session and sub_part duplicates are blocked both in CSV validation and at DB index level."""
    subj = await _create_subject("MCN401", "Industrial Safety")

    # 1. Intra-CSV duplicate where exam_session and sub_part are both blank/NULL
    dup_csv = tmp_path / "null_dups.csv"
    dup_csv.write_text(
        "\n".join(
            [
                "subject_code,exam_year,exam_session,paper_code,part,module,question_no,sub_part,marks,choice_group,concept_topic,question_text,review_status,reviewed_by",
                'MCN401,2024,,,A,Module 1,1,,3,,Hazard Identification,"Define hazard.",REVIEWED,rev1',
                'MCN401,2024,,,A,Module 1,1,,3,,Hazard Identification,"Duplicate with NULL session/sub_part.",REVIEWED,rev1',
            ]
        ),
        encoding="utf-8",
    )
    res = await import_pyq_csv(dup_csv)
    assert res.aborted is True
    assert res.inserted == 0
    assert len(res.errors) == 1
    assert "duplicate item in CSV" in res.errors[0].message

    # 2. DB-level unique expression index rejects duplicate NULL exam_session / sub_part directly
    async with async_session_factory() as db:
        db.add(
            PyqItem(
                subject_id=subj.id,
                exam_year=2024,
                exam_session=None,
                part="A",
                question_no="1",
                sub_part=None,
                marks=3,
                question_text="First",
            )
        )
        await db.commit()

        db.add(
            PyqItem(
                subject_id=subj.id,
                exam_year=2024,
                exam_session=None,
                part="A",
                question_no="1",
                sub_part=None,
                marks=3,
                question_text="Duplicate NULL",
            )
        )
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()


# ==============================================================================
# 2. EXAM WEIGHTS TESTS (HAND-COMPUTED, CHOICE GROUPS, SMOOTHING, DRAFT FILTER)
# ==============================================================================


@pytest.mark.asyncio
async def test_exam_weights_hand_computed_choice_smoothing_and_draft_filtering():
    """Verify choice-group discounting, Empirical-Bayes module smoothing, DRAFT exclusion, and coverage stats.

    Hand-computed arithmetic (with EXAM_CHOICE_DISCOUNT=True, pseudo-count m=1.0):
      Module 1 has 2 concepts observed across 3 papers (2022, 2023, 2024):
        - Concept C1 (Minimax):
            * 2022 Part A Q1: 3 marks (no choice_group) -> 3.0
            * 2023 Part A Q1: 3 marks (no choice_group) -> 3.0
            * 2024 Part A Q1: 3 marks (no choice_group) -> 3.0
            Total M_C1 = 9.0, n_papers_observed n_C1 = 3, n_items = 3, raw = 3.0
        - Concept C2 (Alpha-Beta Pruning):
            * 2024 Part B Q11 (choice_group='M1_B', 2 alternatives in 2024): 14 / 2 = 7.0
            Total M_C2 = 7.0, n_papers_observed n_C2 = 1, n_items = 1, raw = 7.0
        - Concept C3 (Expectimax, 2024 Part B Q12, choice_group='M1_B'):
            * 2024 Part B Q12 (choice_group='M1_B', 2 alternatives in 2024): 14 / 2 = 7.0
            Total M_C3 = 7.0, n_papers_observed n_C3 = 1, n_items = 1, raw = 7.0

      Module 1 pooled average mu_mod1:
        (M_C1 + M_C2 + M_C3) / (n_C1 + n_C2 + n_C3)
        = (9.0 + 7.0 + 7.0) / (3 + 1 + 1) = 23.0 / 5 = 4.6

      Smoothed expected_marks with m = 1.0:
        - C1 (n_obs = 3): (9.0 + 1.0 * 4.6) / (3 + 1.0) = 13.6 / 4.0 = 3.40
          (barely moved from raw 3.0 toward 4.6 because n_obs=3)
        - C2 (n_obs = 1): (7.0 + 1.0 * 4.6) / (1 + 1.0) = 11.6 / 2.0 = 5.80
          (single-observation concept pulled from raw 7.0 down toward module avg 4.6!)
        - C3 (n_obs = 1): (7.0 + 1.0 * 4.6) / (1 + 1.0) = 11.6 / 2.0 = 5.80

      Additionally, Module 1 has:
        - 1 REVIEWED item with concept_id=None (2023 Part A Q2, 3 marks)
        - 1 DRAFT item tagged to C1 (2024 Part A Q2, 3 marks)
      When only_reviewed=True:
        - DRAFT item is excluded (draft_items_count = 1)
        - items_without_concept = 1
        - total_marks = 9.0 + 7.0 + 7.0 + 3.0 = 26.0
        - tagged_marks = 23.0
        - tagged_marks_share = 23.0 / 26.0 = 0.8846
    """
    subj = await _create_subject("CST401", "Artificial Intelligence")

    async with async_session_factory() as db:
        c1 = await resolve_concept(subj.id, "Module 1", "Minimax", db=db)
        c2 = await resolve_concept(subj.id, "Module 1", "Alpha-Beta Pruning", db=db)
        c3 = await resolve_concept(subj.id, "Module 1", "Expectimax", db=db)
        assert c1 and c2 and c3

        items = [
            PyqItem(
                subject_id=subj.id, concept_id=c1.id, exam_year=2022, exam_session="May",
                part="A", module="Module 1", question_no="1", marks=3,
                question_text="Define Minimax.", review_status="REVIEWED",
            ),
            PyqItem(
                subject_id=subj.id, concept_id=c1.id, exam_year=2023, exam_session="May",
                part="A", module="Module 1", question_no="1", marks=3,
                question_text="Explain Minimax.", review_status="REVIEWED",
            ),
            PyqItem(
                subject_id=subj.id, concept_id=None, exam_year=2023, exam_session="May",
                part="A", module="Module 1", question_no="2", marks=3,
                question_text="Untagged question.", review_status="REVIEWED",
            ),
            PyqItem(
                subject_id=subj.id, concept_id=c1.id, exam_year=2024, exam_session="May",
                part="A", module="Module 1", question_no="1", marks=3,
                question_text="Apply Minimax.", review_status="REVIEWED",
            ),
            PyqItem(
                subject_id=subj.id, concept_id=c1.id, exam_year=2024, exam_session="May",
                part="A", module="Module 1", question_no="2", marks=3,
                question_text="Draft Minimax item.", review_status="DRAFT",
            ),
            PyqItem(
                subject_id=subj.id, concept_id=c2.id, exam_year=2024, exam_session="May",
                part="B", module="Module 1", question_no="11", marks=14, choice_group="M1_B",
                question_text="Explain Alpha-Beta pruning.", review_status="REVIEWED",
            ),
            PyqItem(
                subject_id=subj.id, concept_id=c3.id, exam_year=2024, exam_session="May",
                part="B", module="Module 1", question_no="12", marks=14, choice_group="M1_B",
                question_text="Explain Expectimax search.", review_status="REVIEWED",
            ),
        ]
        db.add_all(items)
        await db.commit()

        settings_discounted = Settings(
            DATABASE_URL="sqlite+aiosqlite:///:memory:",
            JWT_SECRET_KEY="test-secret-key-for-unit-testing-32-chars-long",
            EXAM_CHOICE_DISCOUNT=True,
            EXAM_WEIGHT_SMOOTHING_PSEUDO_COUNT=1.0,
        )
        res = await compute_concept_weights(
            db=db, subject_id=subj.id, only_reviewed=True, settings=settings_discounted
        )

        assert res.total_papers == 3
        assert res.items_total == 7
        assert res.items_included == 6
        assert res.draft_items_count == 1
        assert res.items_without_concept == 1
        assert res.total_marks == pytest.approx(26.0, abs=1e-4)
        assert res.tagged_marks == pytest.approx(23.0, abs=1e-4)
        assert res.tagged_marks_share == pytest.approx(23.0 / 26.0, abs=1e-4)

        by_key = {c.canonical_key: c for c in res.concepts}
        assert by_key["minimax"].n_papers_observed == 3
        assert by_key["minimax"].n_items == 3
        assert by_key["minimax"].raw_marks_per_paper == pytest.approx(3.0, abs=1e-4)
        assert by_key["minimax"].module_average_marks == pytest.approx(4.6, abs=1e-4)
        assert by_key["minimax"].expected_marks == pytest.approx(3.4, abs=1e-4)

        assert by_key["alpha-beta pruning"].n_papers_observed == 1
        assert by_key["alpha-beta pruning"].raw_marks_per_paper == pytest.approx(7.0, abs=1e-4)
        assert by_key["alpha-beta pruning"].expected_marks == pytest.approx(5.8, abs=1e-4)
        # Single-observation concept pulled from 7.0 toward module avg 4.6
        assert by_key["alpha-beta pruning"].module_average_marks < by_key["alpha-beta pruning"].expected_marks < by_key["alpha-beta pruning"].raw_marks_per_paper

        # Verify EXAM_CHOICE_DISCOUNT=False does not divide choice-group marks
        settings_undiscounted = Settings(
            DATABASE_URL="sqlite+aiosqlite:///:memory:",
            JWT_SECRET_KEY="test-secret-key-for-unit-testing-32-chars-long",
            EXAM_CHOICE_DISCOUNT=False,
            EXAM_WEIGHT_SMOOTHING_PSEUDO_COUNT=1.0,
        )
        res_nodisc = await compute_concept_weights(
            db=db, subject_id=subj.id, only_reviewed=True, settings=settings_undiscounted
        )
        by_key_nodisc = {c.canonical_key: c for c in res_nodisc.concepts}
        assert by_key_nodisc["alpha-beta pruning"].total_effective_marks == pytest.approx(14.0, abs=1e-4)

        # Verify only_reviewed=False includes the DRAFT Minimax item (M_C1 becomes 12.0 across 3 papers)
        res_with_draft = await compute_concept_weights(
            db=db, subject_id=subj.id, only_reviewed=False, settings=settings_discounted
        )
        assert res_with_draft.items_included == 7
        by_key_draft = {c.canonical_key: c for c in res_with_draft.concepts}
        assert by_key_draft["minimax"].n_items == 4
        assert by_key_draft["minimax"].total_effective_marks == pytest.approx(12.0, abs=1e-4)


@pytest.mark.asyncio
async def test_exam_weights_choice_group_counts_distinct_question_no_subparts():
    """Verify choice_group alternatives are counted by distinct question_no, not row count.

    Hand-computed arithmetic (with EXAM_CHOICE_DISCOUNT=True, pseudo-count m=1.0):
      Single sitting (2024, May), choice_group='M1_B' contains 3 rows across 2 questions:
        - Q11 sub_part='a': 7 marks -> Concept C1 (Minimax)
        - Q11 sub_part='b': 7 marks -> Concept C2 (Alpha-Beta Pruning)
        - Q12 sub_part=None: 14 marks -> Concept C3 (Expectimax)
      Distinct question_no values in choice_group 'M1_B' = {'11', '12'} -> 2 alternatives.
      Sub-parts 11a and 11b share question_no='11', so they belong to the same alternative:
        - 11a effective marks = 7 / 2 = 3.5  (M_C1 = 3.5, n_C1 = 1, raw = 3.5)
        - 11b effective marks = 7 / 2 = 3.5  (M_C2 = 3.5, n_C2 = 1, raw = 3.5)
        - 12  effective marks = 14 / 2 = 7.0 (M_C3 = 7.0, n_C3 = 1, raw = 7.0)
      Total marks in paper = 3.5 + 3.5 + 7.0 = 14.0 (not 28/3 = 9.3333 from counting 3 rows).
      Module 1 pooled average mu_mod1 = (3.5 + 3.5 + 7.0) / (1 + 1 + 1) = 14.0 / 3 = 4.6667.
      Smoothed expected_marks (m = 1.0):
        - C1: (3.5 + 1.0 * (14.0 / 3.0)) / (1 + 1.0) = 24.5 / 6.0 = 4.0833
        - C2: (3.5 + 1.0 * (14.0 / 3.0)) / (1 + 1.0) = 24.5 / 6.0 = 4.0833
        - C3: (7.0 + 1.0 * (14.0 / 3.0)) / (1 + 1.0) = 35.0 / 6.0 = 5.8333
    """
    subj = await _create_subject("CST401", "Artificial Intelligence")

    async with async_session_factory() as db:
        c1 = await resolve_concept(subj.id, "Module 1", "Minimax", db=db)
        c2 = await resolve_concept(subj.id, "Module 1", "Alpha-Beta Pruning", db=db)
        c3 = await resolve_concept(subj.id, "Module 1", "Expectimax", db=db)
        assert c1 and c2 and c3

        items = [
            PyqItem(
                subject_id=subj.id, concept_id=c1.id, exam_year=2024, exam_session="May",
                part="B", module="Module 1", question_no="11", sub_part="a", marks=7,
                choice_group="M1_B", question_text="Explain Minimax.", review_status="REVIEWED",
            ),
            PyqItem(
                subject_id=subj.id, concept_id=c2.id, exam_year=2024, exam_session="May",
                part="B", module="Module 1", question_no="11", sub_part="b", marks=7,
                choice_group="M1_B", question_text="Explain Alpha-Beta pruning.", review_status="REVIEWED",
            ),
            PyqItem(
                subject_id=subj.id, concept_id=c3.id, exam_year=2024, exam_session="May",
                part="B", module="Module 1", question_no="12", sub_part=None, marks=14,
                choice_group="M1_B", question_text="Explain Expectimax search.", review_status="REVIEWED",
            ),
        ]
        db.add_all(items)
        await db.commit()

        settings_discounted = Settings(
            DATABASE_URL="sqlite+aiosqlite:///:memory:",
            JWT_SECRET_KEY="test-secret-key-for-unit-testing-32-chars-long",
            EXAM_CHOICE_DISCOUNT=True,
            EXAM_WEIGHT_SMOOTHING_PSEUDO_COUNT=1.0,
        )
        res = await compute_concept_weights(
            db=db, subject_id=subj.id, only_reviewed=True, settings=settings_discounted
        )

        assert res.total_marks == pytest.approx(14.0, abs=1e-4)
        assert res.tagged_marks == pytest.approx(14.0, abs=1e-4)
        by_key = {c.canonical_key: c for c in res.concepts}
        assert by_key["minimax"].total_effective_marks == pytest.approx(3.5, abs=1e-4)
        assert by_key["minimax"].raw_marks_per_paper == pytest.approx(3.5, abs=1e-4)
        assert by_key["minimax"].expected_marks == pytest.approx(24.5 / 6.0, abs=1e-4)

        assert by_key["alpha-beta pruning"].total_effective_marks == pytest.approx(3.5, abs=1e-4)
        assert by_key["alpha-beta pruning"].raw_marks_per_paper == pytest.approx(3.5, abs=1e-4)
        assert by_key["alpha-beta pruning"].expected_marks == pytest.approx(24.5 / 6.0, abs=1e-4)

        assert by_key["expectimax"].total_effective_marks == pytest.approx(7.0, abs=1e-4)
        assert by_key["expectimax"].raw_marks_per_paper == pytest.approx(7.0, abs=1e-4)
        assert by_key["expectimax"].expected_marks == pytest.approx(35.0 / 6.0, abs=1e-4)


# ==============================================================================
# 3. CONCEPT SUGGESTION SCRIPT TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_suggest_pyq_concepts_writes_csv_and_never_modifies_db(tmp_path: Path):
    """Verify suggest_pyq_concepts writes ranked top-3 CSV without modifying pyq_items.concept_id."""
    subj = await _create_subject("CST463", "Web Programming")

    async with async_session_factory() as db:
        await resolve_concept(subj.id, "Module 1", "HTML5 Semantics", db=db)
        await resolve_concept(subj.id, "Module 2", "CSS Flexbox", db=db)
        await resolve_concept(subj.id, "Module 3", "PHP Superglobals", db=db)
        await resolve_concept(subj.id, "Module 4", "RESTful APIs", db=db)

        untagged = PyqItem(
            subject_id=subj.id,
            concept_id=None,
            exam_year=2024,
            exam_session="May",
            part="A",
            module="Module 3",
            question_no="5",
            marks=3,
            question_text="Differentiate between $_GET and $_POST PHP superglobal arrays.",
            review_status="DRAFT",
        )
        tagged = PyqItem(
            subject_id=subj.id,
            concept_id=uuid.uuid4(),  # should be ignored because concept_id is set? Wait: FK! Use real concept
            exam_year=2024,
            exam_session="May",
            part="A",
            module="Module 1",
            question_no="1",
            marks=3,
            question_text="Already tagged",
            review_status="REVIEWED",
        )
        # Set tagged.concept_id to a real concept to satisfy FK
        c_html = await resolve_concept(subj.id, "Module 1", "HTML5 Semantics", db=db)
        assert c_html is not None
        tagged.concept_id = c_html.id

        db.add_all([untagged, tagged])
        await db.commit()
        untagged_id = untagged.id

    out_csv = tmp_path / "suggestions.csv"
    summary = await suggest_pyq_concepts(out_csv, subject_code="CST463", top_k=3)
    assert summary.items_processed == 1
    assert summary.rows_written == 1
    assert out_csv.exists()

    with out_csv.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1
    row = rows[0]
    assert row["pyq_item_id"] == str(untagged_id)
    assert row["subject_code"] == "CST463"
    assert row["suggestion_1_concept_id"] != ""
    assert row["suggestion_2_concept_id"] != ""
    assert row["suggestion_3_concept_id"] != ""
    s1 = float(row["suggestion_1_score"])
    s2 = float(row["suggestion_2_score"])
    s3 = float(row["suggestion_3_score"])
    assert s1 >= s2 >= s3

    # Verify DB concept_id was NEVER modified
    async with async_session_factory() as db:
        reloaded = (
            await db.execute(select(PyqItem).where(PyqItem.id == untagged_id))
        ).scalar_one()
        assert reloaded.concept_id is None


def test_pyq_items_migration_upgrade_and_downgrade(tmp_path: Path):
    """Verify e4f6c0d3a504 migration creates pyq_items with unique index and downgrades cleanly."""
    db_file = tmp_path / "pyq_mig.db"
    backend_dir = Path(__file__).resolve().parent.parent
    prev_db_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    get_settings.cache_clear()
    try:
        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))
        command.upgrade(cfg, "head")

        eng = create_engine(f"sqlite:///{db_file.as_posix()}")
        try:
            insp = inspect(eng)
            assert "pyq_items" in insp.get_table_names()
            with eng.connect() as conn:
                idx_names = {
                    row[0]
                    for row in conn.execute(
                        text(
                            "SELECT name FROM sqlite_master "
                            "WHERE type = 'index' AND tbl_name = 'pyq_items'"
                        )
                    ).all()
                }
            assert "uq_pyq_items_identity" in idx_names

            command.downgrade(cfg, "d3e5b9c2f403")
            insp2 = inspect(eng)
            assert "pyq_items" not in insp2.get_table_names()
            assert "concepts" in insp2.get_table_names()

            command.upgrade(cfg, "head")
            assert "pyq_items" in inspect(eng).get_table_names()
        finally:
            eng.dispose()
    finally:
        if prev_db_url is not None:
            os.environ["DATABASE_URL"] = prev_db_url
        else:
            os.environ.pop("DATABASE_URL", None)
        get_settings.cache_clear()
