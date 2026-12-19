import csv
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.db.models.answer_event import AnswerEvent
from app.db.models.concept import Concept
from app.db.models.pyq_item import PyqItem
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.services.exam_weights import compute_concept_weights
from scripts.content_coverage import collect_content_coverage
from scripts.exam_weights import write_weights_csv
from scripts.seed_demo_student import seed_prepared_and_fresh_demo_accounts


@pytest.mark.asyncio
async def test_seed_prepared_and_fresh_demo_accounts_on_cst201():
    async with async_session_factory() as db:
        subj = Subject(branch="CSE", semester="S3", code="CST201", name="Data Structures")
        db.add(subj)
        await db.flush()
        concepts = [
            Concept(subject_id=subj.id, module="Module 1", topic="M1 Topic", canonical_key="cst201.m1.t"),
            Concept(subject_id=subj.id, module="Module 2", topic="M2 Topic", canonical_key="cst201.m2.t"),
            Concept(subject_id=subj.id, module="Module 3", topic="M3 Topic", canonical_key="cst201.m3.t"),
            Concept(subject_id=subj.id, module="Module 4", topic="M4 Topic", canonical_key="cst201.m4.t"),
            Concept(subject_id=subj.id, module="Module 5", topic="M5 Topic", canonical_key="cst201.m5.t"),
        ]
        db.add_all(concepts)
        await db.commit()

        now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
        res1 = await seed_prepared_and_fresh_demo_accounts(db, subject_code="CST201", seed=42, now=now)
        await db.commit()
        assert res1["subject_code"] == "CST201"
        assert res1["demo_users"] == [
            "demo_prepared@demo.padam.invalid",
            "demo_fresh@demo.padam.invalid",
        ]
        assert res1["events_inserted"] > 0
        assert res1["concepts_covered"] == 5

        prep = (await db.execute(select(User).where(User.email == "demo_prepared@demo.padam.invalid"))).scalar_one()
        fresh = (await db.execute(select(User).where(User.email == "demo_fresh@demo.padam.invalid"))).scalar_one()

        prep_prof = (await db.execute(select(StudentProfile).where(StudentProfile.user_id == prep.id))).scalar_one()
        fresh_prof = (await db.execute(select(StudentProfile).where(StudentProfile.user_id == fresh.id))).scalar_one()
        assert prep_prof.branch == "CSE" and prep_prof.active_semester == "S3"
        assert fresh_prof.branch == "CSE" and fresh_prof.active_semester == "S3"

        prep_cnt = (await db.execute(select(func.count(AnswerEvent.id)).where(AnswerEvent.user_id == prep.id))).scalar_one()
        fresh_cnt = (await db.execute(select(func.count(AnswerEvent.id)).where(AnswerEvent.user_id == fresh.id))).scalar_one()
        assert prep_cnt == res1["events_inserted"]
        assert fresh_cnt == 0

        # Idempotent second run
        res2 = await seed_prepared_and_fresh_demo_accounts(db, subject_code="CST201", seed=42, now=now)
        assert res2["events_inserted"] == 0


@pytest.mark.asyncio
async def test_write_weights_csv_flags_thin_evidence_and_coverage(tmp_path: Path):
    async with async_session_factory() as db:
        subj = Subject(branch="CSE", semester="S3", code="CST201", name="Data Structures")
        db.add(subj)
        await db.flush()
        c_wide = Concept(subject_id=subj.id, module="Module 1", topic="Wide Concept", canonical_key="cst201.m1.wide")
        c_thin = Concept(subject_id=subj.id, module="Module 2", topic="Thin Concept", canonical_key="cst201.m2.thin")
        db.add_all([c_wide, c_thin])
        await db.flush()

        for yr in range(2019, 2025):  # 6 papers
            db.add(
                PyqItem(
                    subject_id=subj.id,
                    concept_id=c_wide.id,
                    exam_year=yr,
                    paper_code=f"DEC-{yr}",
                    part="A",
                    module="Module 1",
                    question_no="1",
                    marks=3,
                    question_text=f"Wide Q {yr}",
                    review_status="REVIEWED",
                )
            )
        for yr in (2020, 2021):  # 2 papers (< 5)
            db.add(
                PyqItem(
                    subject_id=subj.id,
                    concept_id=c_thin.id,
                    exam_year=yr,
                    paper_code=f"DEC-{yr}",
                    part="A",
                    module="Module 2",
                    question_no="3",
                    marks=3,
                    question_text=f"Thin Q {yr}",
                    review_status="REVIEWED",
                )
            )
        await db.commit()

        weights = await compute_concept_weights(db, subj.id, only_reviewed=True)
        out_csv = tmp_path / "weights.csv"
        n = write_weights_csv(weights, out_csv, thin_papers_threshold=5)
        assert n == 2

        with out_csv.open("r", encoding="utf-8", newline="") as f:
            rows = {r["canonical_key"]: r for r in csv.DictReader(f)}
        assert rows["cst201.m1.wide"]["thin_evidence"] == "false"
        assert rows["cst201.m2.thin"]["thin_evidence"] == "true"
        assert "seen_in_2_of_6_papers" in rows["cst201.m2.thin"]["thin_reason"]

        cov = await collect_content_coverage(db, subject_code="CST201", min_papers=3, min_bank_per_concept=5, bank_informational=True)
        assert len(cov) == 1
        assert cov[0]["demo_ready"] is False
        assert any("0 notes chunks" in b for b in cov[0]["blockers"])
        assert any("reviewed bank items" in w for w in cov[0]["info_warnings"])
