"""Tests for KTU PYQ PDF parsing, validation, clustering, concept suggestions, and gated review apply."""

import csv
from pathlib import Path
from typing import List

import pytest
from sqlalchemy import select

from app.db.models.concept import Concept
from app.db.models.pyq_item import PyqItem
from app.db.models.subject import Subject
from app.db.session import async_session_factory
from scripts.apply_pyq_concept_reviews import apply_concept_reviews
from scripts.cluster_recurring_questions import cluster_questions
from scripts.import_pyq_extracts import import_pyq_extracts
from scripts.parse_pyq_pdfs import run_parse_pyq_pdfs
from scripts.prepare_pyq_concept_review import prepare_review_sheet
from scripts.suggest_pyq_module_concepts import generate_module_concept_suggestions


def _build_pdf_from_pages(pages_lines: List[List[str]]) -> bytes:
    """Build a valid multi-page PDF with extractable text lines."""
    objects: List[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog_id = add_obj(b"")
    pages_id = add_obj(b"")
    font_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_ids: List[int] = []

    for lines in pages_lines:
        ops = ["BT /F1 10 Tf 50 750 Td 14 TL"]
        for i, ln in enumerate(lines):
            safe = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            if i == 0:
                ops.append(f"({safe}) Tj")
            else:
                ops.append(f"T* ({safe}) Tj")
        ops.append("ET")
        stream = "\n".join(ops).encode("latin-1")
        cid = add_obj(f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream")
        pid = add_obj(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {cid} 0 R >>".encode("latin-1")
        )
        page_ids.append(pid)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("latin-1")
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("latin-1")

    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{idx} 0 obj\n".encode("latin-1"))
        buf.extend(obj)
        buf.extend(b"\nendobj\n")
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(buf)


def _clean_ktu_pdf_bytes(scheme: str = "2019", q1_marks: int = 3, q1_topic: str = "Define asymptotic Big O notation") -> bytes:
    p1 = [
        f"APJ ABDUL KALAM TECHNOLOGICAL UNIVERSITY",
        f"Third Semester B.Tech Examination ({scheme} Scheme)",
        "Max. Marks: 100",
        "Course Code: CST201",
        "Course Name: DATA STRUCTURES",
        "PART A",
        f"1 {q1_topic} ({q1_marks})",
        "2 Explain space complexity and frequency count (3)",
        "3 Explain circular queue using array (3)",
        "4 Convert infix expression to postfix using stack (3)",
        "5 What is dynamic memory allocation? (3)",
        "6 Write algorithm to count nodes in singly linked list (3)",
        "7 Find inorder traversal of the following tree (3)",
        "8 List three applications of graphs (3)",
        "9 Explain max heap with example (3)",
        "10 What is hashing and collision? (3)",
    ]
    p2 = ["PART B"]
    for q in range(11, 21):
        p2.append(f"{q} a) Explain core topic for question {q}a (10)")
        p2.append(f"b) Explain subtopic for question {q}b (4)")
    return _build_pdf_from_pages([p1, p2])


def _read_csv(path: Path):
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_parse_pyq_pdfs_clean_bad_marks_and_non_2019(tmp_path: Path):
    pdf_dir = tmp_path / "pyq"
    parsed_dir = tmp_path / "_parsed"
    pdf_dir.mkdir()

    (pdf_dir / "CST201_December_2020.pdf").write_bytes(_clean_ktu_pdf_bytes("2019", 3))
    (pdf_dir / "CST201_December_2021.pdf").write_bytes(_clean_ktu_pdf_bytes("2019", 5))  # bad Part A sum = 32
    (pdf_dir / "CST201_December_2018.pdf").write_bytes(_clean_ktu_pdf_bytes("2015", 3))  # non-2019

    res = run_parse_pyq_pdfs(pdf_dir, parsed_dir)
    assert res["pdfs_found"] == 3
    assert res["passed"] == 1
    assert res["failed"] == 2
    assert res["draft_items"] == 30  # 10 Part A + 20 Part B subparts

    drafts = _read_csv(parsed_dir / "pyq_items_draft.csv")
    q7 = [d for d in drafts if d["part"] == "A" and d["question_no"] == "7"][0]
    assert q7["has_figure"] == "true"
    assert q7["module"] == "Module 4"

    manual = _read_csv(parsed_dir / "needs_manual.csv")
    reasons_by_file = {m["file_name"]: m["reason"] for m in manual}
    assert "PART_A_MARKS_SUM_MISMATCH" in reasons_by_file["CST201_December_2021.pdf"]
    assert "SCHEME_NOT_2019" in reasons_by_file["CST201_December_2018.pdf"]


def test_cluster_three_papers_and_override_persistence(tmp_path: Path):
    pdf_dir = tmp_path / "pyq"
    parsed_dir = tmp_path / "_parsed"
    pdf_dir.mkdir()

    (pdf_dir / "CST201_December_2020.pdf").write_bytes(
        _clean_ktu_pdf_bytes("2019", 3, "Define asymptotic Big O notation with example")
    )
    (pdf_dir / "CST201_December_2022.pdf").write_bytes(
        _clean_ktu_pdf_bytes("2019", 3, "Define asymptotic Big O notation with examples")
    )
    (pdf_dir / "CST201_May_2025.pdf").write_bytes(
        _clean_ktu_pdf_bytes("2019", 3, "Define Big O asymptotic notation with suitable examples")
    )

    res = run_parse_pyq_pdfs(pdf_dir, parsed_dir)
    assert res["passed"] == 3

    c1 = cluster_questions(parsed_dir)
    fams = _read_csv(parsed_dir / "question_families.csv")
    q1_fam = [f for f in fams if "Big O" in f["representative_text"]][0]
    assert int(q1_fam["n_papers"]) == 3
    assert int(q1_fam["n_papers_in_course"]) == 3
    assert "suitable examples" in q1_fam["representative_text"]

    # Override split survives re-run
    members = _read_csv(parsed_dir / "family_members.csv")
    m_2020 = [m["item_key"] for m in members if m["paper_label"] == "December 2020" and m["question_no"] == "1"][0]
    with (parsed_dir / "family_overrides.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["item_key", "action", "target_family_id"])
        w.writeheader()
        w.writerow({"item_key": m_2020, "action": "split", "target_family_id": ""})

    c2 = cluster_questions(parsed_dir)
    assert c2["families"] == c1["families"] + 1


@pytest.mark.asyncio
async def test_dry_run_import_suggestions_review_sheet_and_wilson_gate(tmp_path: Path):
    pdf_dir = tmp_path / "pyq"
    parsed_dir = tmp_path / "_parsed"
    pdf_dir.mkdir()
    (pdf_dir / "CST201_December_2020.pdf").write_bytes(_clean_ktu_pdf_bytes("2019", 3))
    run_parse_pyq_pdfs(pdf_dir, parsed_dir)
    cluster_questions(parsed_dir)

    async with async_session_factory() as db:
        subj = Subject(branch="CSE", semester="S3", code="CST201", name="Data Structures")
        db.add(subj)
        await db.flush()
        for m in range(1, 6):
            db.add(Concept(
                subject_id=subj.id,
                module=f"Module {m}",
                topic=f"Module {m} Core Topic hashing stack tree graph",
                canonical_key=f"cst201.m{m}.core",
            ))
        await db.commit()

        # Dry-run import
        dry = await import_pyq_extracts(parsed_dir, db=db)
        assert dry.dry_run is True
        assert dry.inserted == 30
        assert (await db.execute(select(PyqItem))).scalars().all() == []

        # Apply import
        app_res = await import_pyq_extracts(
            parsed_dir,
            apply_writes=True,
            i_know_this_is_dev=True,
            db=db,
            database_url="sqlite+aiosqlite:///:memory:",
            app_env="test",
        )
        assert app_res.inserted == 30

        sug_csv = parsed_dir / "pyq_concept_suggestions.csv"
        sug_res = await generate_module_concept_suggestions(sug_csv, subject_code="CST201", db=db)
        assert sug_res["total"] == 30

        sheet_csv = parsed_dir / "pyq_concept_review_sheet.csv"
        prep_res = prepare_review_sheet(sug_csv, sheet_csv, high_sample_size=30, seed=42)
        assert prep_res["total_suggestions"] == 30

        # Empty review sheet -> gate fails (0 high_sample_n < 30)
        gate_fail = await apply_concept_reviews(
            sug_csv,
            sheet_csv,
            apply_writes=False,
            db=db,
            database_url="sqlite+aiosqlite:///:memory:",
            app_env="test",
        )
        assert gate_fail["gate_passed"] is False
        assert gate_fail["bulk_accepted_high"] == 0
