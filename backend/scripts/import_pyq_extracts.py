"""Dry-run-first importer for parsed PYQ extracts into pyq_items + family sidecar CSV.

Follows scripts/import_pyq_items.py and uses scripts/_target_guard.py.
Never auto-assigns concepts (concept_id=None, review_status='DRAFT' pending review).

Usage:
    cd backend
    python -m scripts.import_pyq_extracts                    # dry-run
    python -m scripts.import_pyq_extracts --yes --i-know-this-is-dev
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402
from app.db.models.pyq_item import PyqItem  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.services.concepts import normalize_module_label  # noqa: E402
from scripts._target_guard import guard_target  # noqa: E402
from scripts.cluster_recurring_questions import make_item_key  # noqa: E402
from scripts.seed_demo_student import assert_dev_database  # noqa: E402

_REPO_ROOT = _BACKEND_DIR.parent
DEFAULT_PARSED_DIR = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "_parsed"


@dataclass
class PyqExtractImportSummary:
    dry_run: bool = True
    total_rows: int = 0
    inserted: int = 0
    already_present: int = 0
    skipped_missing_subject: int = 0
    skipped_invalid_marks: int = 0
    sidecar_rows_written: int = 0
    courses_seen: List[str] = field(default_factory=list)


def _load_family_map(parsed_dir: Path) -> Dict[str, str]:
    members_path = parsed_dir / "family_members.csv"
    if not members_path.exists():
        return {}
    with members_path.open("r", encoding="utf-8", newline="") as f:
        return {
            row["item_key"].strip(): row["family_id"].strip()
            for row in csv.DictReader(f)
            if row.get("item_key") and row.get("family_id")
        }


async def import_pyq_extracts(
    parsed_dir: Path = DEFAULT_PARSED_DIR,
    *,
    apply_writes: bool = False,
    i_know_this_is_dev: bool = False,
    allow_db_name: Optional[str] = None,
    db: Optional[AsyncSession] = None,
    database_url: Optional[str] = None,
    app_env: Optional[str] = None,
) -> PyqExtractImportSummary:
    """Import pyq_items_draft.csv into pyq_items (dry-run by default)."""
    settings = get_settings()
    eff_db_url = database_url if database_url is not None else settings.DATABASE_URL
    eff_app_env = app_env if app_env is not None else settings.APP_ENV

    guard_target(
        database_url=eff_db_url,
        write=apply_writes,
        require_demo_db=apply_writes,
        allow_db_name=allow_db_name,
        app_env=eff_app_env,
    )
    if apply_writes:
        assert_dev_database(
            eff_db_url,
            i_know_this_is_dev=i_know_this_is_dev,
            app_env=eff_app_env,
        )

    draft_path = parsed_dir / "pyq_items_draft.csv"
    if not draft_path.exists():
        raise FileNotFoundError(f"pyq_items_draft.csv not found at {draft_path}")

    with draft_path.open("r", encoding="utf-8", newline="") as f:
        draft_rows = list(csv.DictReader(f))

    family_by_item = _load_family_map(parsed_dir)
    summary = PyqExtractImportSummary(
        dry_run=not apply_writes,
        total_rows=len(draft_rows),
        courses_seen=sorted({r["course_code"].strip().upper() for r in draft_rows if r.get("course_code")}),
    )

    async def _run(session: AsyncSession) -> PyqExtractImportSummary:
        subjects = {
            s.code.upper(): s
            for s in (await session.execute(select(Subject))).scalars().all()
        }

        existing_rows = (
            await session.execute(
                select(
                    PyqItem.id,
                    PyqItem.subject_id,
                    PyqItem.exam_year,
                    PyqItem.paper_code,
                    PyqItem.part,
                    PyqItem.question_no,
                    PyqItem.sub_part,
                )
            )
        ).all()
        existing_map: Dict[Tuple[uuid.UUID, int, str, str, str, str], uuid.UUID] = {
            (
                r.subject_id,
                int(r.exam_year),
                (r.paper_code or "").strip(),
                r.part.strip().upper(),
                r.question_no.strip(),
                (r.sub_part or "").strip(),
            ): r.id
            for r in existing_rows
        }

        sidecar_rows: List[Dict[str, str]] = []

        for row in draft_rows:
            code = row["course_code"].strip().upper()
            subj = subjects.get(code)
            if subj is None:
                summary.skipped_missing_subject += 1
                continue

            raw_marks = (row.get("marks_resolved") or row.get("marks") or "").strip()
            if not raw_marks.isdigit() or int(raw_marks) <= 0:
                summary.skipped_invalid_marks += 1
                continue
            marks = int(raw_marks)

            exam_year = int(row["exam_year"]) if (row.get("exam_year") or "").isdigit() else 0
            paper_label = (row.get("paper_label") or "").strip()[:50]
            part = (row.get("part") or "").strip().upper()[:1]
            q_no = (row.get("question_no") or "").strip()[:30]
            subpart = (row.get("subpart") or "").strip()[:30]
            norm_mod = normalize_module_label(row.get("module"))
            q_text = (row.get("question_text") or "").strip()
            item_key = make_item_key(row)
            fam_id = family_by_item.get(item_key, "")

            sig = (subj.id, exam_year, paper_label, part, q_no, subpart)
            if sig in existing_map:
                summary.already_present += 1
                sidecar_rows.append({
                    "pyq_item_id": str(existing_map[sig]),
                    "course_code": code,
                    "paper_label": paper_label,
                    "part": part,
                    "question_no": q_no,
                    "subpart": subpart,
                    "family_id": fam_id,
                })
                continue

            new_id = uuid.uuid4()
            summary.inserted += 1
            choice_group = f"PART_B_{norm_mod}" if (part == "B" and norm_mod) else None
            if apply_writes:
                session.add(
                    PyqItem(
                        id=new_id,
                        subject_id=subj.id,
                        concept_id=None,
                        exam_year=exam_year,
                        exam_session=paper_label,
                        paper_code=paper_label,
                        part=part,
                        module=norm_mod,
                        question_no=q_no,
                        sub_part=subpart or None,
                        marks=marks,
                        choice_group=choice_group,
                        question_text=q_text,
                        review_status="DRAFT",
                    )
                )
                existing_map[sig] = new_id
                sidecar_rows.append({
                    "pyq_item_id": str(new_id),
                    "course_code": code,
                    "paper_label": paper_label,
                    "part": part,
                    "question_no": q_no,
                    "subpart": subpart,
                    "family_id": fam_id,
                })

        if apply_writes:
            await session.commit()
            sidecar_path = parsed_dir / "pyq_family_map.csv"
            sidecar_path.parent.mkdir(parents=True, exist_ok=True)
            with sidecar_path.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(
                    f,
                    fieldnames=[
                        "pyq_item_id",
                        "course_code",
                        "paper_label",
                        "part",
                        "question_no",
                        "subpart",
                        "family_id",
                    ],
                )
                w.writeheader()
                w.writerows(sidecar_rows)
            summary.sidecar_rows_written = len(sidecar_rows)

        return summary

    if db is not None:
        return await _run(db)

    async with async_session_factory() as session:
        return await _run(session)


def main() -> None:
    parser = argparse.ArgumentParser(description="Import parsed PYQ items into pyq_items (dry-run by default).")
    parser.add_argument("--parsed-dir", type=Path, default=DEFAULT_PARSED_DIR)
    parser.add_argument("--yes", action="store_true", help="Actually write to DB (otherwise dry-run).")
    parser.add_argument("--i-know-this-is-dev", action="store_true", help="Required dev guard when --yes is set.")
    parser.add_argument("--allow-db-name", default=None, help="Override required padam_demo DB name for --yes.")
    args = parser.parse_args()

    res = asyncio.run(
        import_pyq_extracts(
            parsed_dir=args.parsed_dir,
            apply_writes=args.yes,
            i_know_this_is_dev=args.i_know_this_is_dev,
            allow_db_name=args.allow_db_name,
        )
    )
    mode = "DRY-RUN" if res.dry_run else "APPLIED"
    print(
        f"[{mode}] courses={res.courses_seen} total={res.total_rows} "
        f"inserted={res.inserted} already_present={res.already_present} "
        f"skipped_missing_subject={res.skipped_missing_subject} "
        f"skipped_invalid_marks={res.skipped_invalid_marks} "
        f"sidecar_rows={res.sidecar_rows_written}"
    )


if __name__ == "__main__":
    main()
