"""Dry-run-first importer for approved syllabus concept groups into subjects & concepts.

Usage:
    cd backend
    python -m scripts.import_syllabus_concepts                 # dry-run (read-only)
    python -m scripts.import_syllabus_concepts --yes --i-know-this-is-dev
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402
from app.db.models.concept import Concept  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.services.concepts import normalize_canonical_key, normalize_module_label  # noqa: E402
from scripts._target_guard import guard_target  # noqa: E402
from scripts.seed_demo_student import assert_dev_database  # noqa: E402

_REPO_ROOT = _BACKEND_DIR.parent
DEFAULT_PARSED_DIR = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "_parsed"


@dataclass
class ImportSummary:
    dry_run: bool = True
    subjects_found: int = 0
    subjects_created: int = 0
    approved_rows: int = 0
    skipped_non_approved: int = 0
    concepts_created: int = 0
    concepts_existing: int = 0
    sidecar_mappings_written: int = 0
    course_codes: List[str] = field(default_factory=list)


def _read_courses(parsed_dir: Path) -> Dict[str, Dict[str, str]]:
    courses_path = parsed_dir / "courses.csv"
    if not courses_path.exists():
        raise FileNotFoundError(f"courses.csv not found at {courses_path}")
    with courses_path.open("r", encoding="utf-8", newline="") as f:
        return {
            row["course_code"].strip().upper(): row
            for row in csv.DictReader(f)
            if row.get("course_code")
        }


def _read_concept_groups(draft_path: Path) -> List[Dict[str, str]]:
    if not draft_path.exists():
        raise FileNotFoundError(f"Concept groups CSV not found at {draft_path}")
    with draft_path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_lecture_concept_sidecar(
    approved_rows: List[Dict[str, str]],
    output_path: Path,
) -> int:
    """Write lecture_id -> concept_key sidecar CSV (since concepts table has no lecture_ids column)."""
    sidecar_rows: List[Dict[str, str]] = []
    for row in approved_rows:
        course_code = row["course_code"].strip().upper()
        module_no = row["module_no"].strip()
        concept_key = row["concept_key"].strip()
        concept_name = row["concept_name"].strip()
        for lid in [x.strip() for x in row.get("lecture_ids", "").split(",") if x.strip()]:
            sidecar_rows.append({
                "course_code": course_code,
                "module_no": module_no,
                "lecture_id": lid,
                "concept_key": concept_key,
                "concept_name": concept_name,
            })

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["course_code", "module_no", "lecture_id", "concept_key", "concept_name"],
        )
        writer.writeheader()
        writer.writerows(sidecar_rows)
    return len(sidecar_rows)


async def import_syllabus_concepts(
    parsed_dir: Path = DEFAULT_PARSED_DIR,
    *,
    draft_csv: Optional[Path] = None,
    apply_writes: bool = False,
    i_know_this_is_dev: bool = False,
    allow_db_name: Optional[str] = None,
    db: Optional[AsyncSession] = None,
    database_url: Optional[str] = None,
    app_env: Optional[str] = None,
) -> ImportSummary:
    """Import approved syllabus concepts (dry-run unless apply_writes=True and dev guards pass)."""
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

    courses = _read_courses(parsed_dir)
    groups_path = draft_csv or (parsed_dir / "concept_groups_draft.csv")
    all_groups = _read_concept_groups(groups_path)

    approved_rows = [
        r for r in all_groups if (r.get("status") or "").strip().lower() == "approved"
    ]
    summary = ImportSummary(
        dry_run=not apply_writes,
        approved_rows=len(approved_rows),
        skipped_non_approved=len(all_groups) - len(approved_rows),
        course_codes=sorted(courses.keys()),
    )

    async def _run(session: AsyncSession) -> ImportSummary:
        subject_map: Dict[str, Optional[Subject]] = {}
        for code, c_row in sorted(courses.items()):
            existing_subj = (
                await session.execute(select(Subject).where(Subject.code == code))
            ).scalar_one_or_none()
            if existing_subj is not None:
                subject_map[code] = existing_subj
                summary.subjects_found += 1
            else:
                summary.subjects_created += 1
                if apply_writes:
                    desc = (
                        f"KTU 2019 scheme ({c_row.get('category', 'PCC')}, "
                        f"{c_row.get('ltp', '3-1-0')}, {c_row.get('credits', '4')} credits)"
                    )
                    new_subj = Subject(
                        branch="CSE",
                        semester="S3",
                        code=code,
                        name=c_row["name"].strip(),
                        description=desc,
                    )
                    session.add(new_subj)
                    await session.flush()
                    subject_map[code] = new_subj
                else:
                    subject_map[code] = None

        existing_concept_keys: set[Tuple[uuid.UUID, str]] = set(
            (await session.execute(select(Concept.subject_id, Concept.canonical_key))).all()
        )
        seen_in_run: set[Tuple[uuid.UUID, str]] = set()

        for row in approved_rows:
            code = row["course_code"].strip().upper()
            subj = subject_map.get(code)
            canonical_key = normalize_canonical_key(row["concept_key"])
            if not canonical_key:
                continue

            if subj is None:
                # Dry-run for a subject that does not yet exist in DB
                summary.concepts_created += 1
                continue

            pair = (subj.id, canonical_key)
            if pair in existing_concept_keys or pair in seen_in_run:
                summary.concepts_existing += 1
                continue

            seen_in_run.add(pair)
            summary.concepts_created += 1
            if apply_writes:
                norm_mod = normalize_module_label(row["module_no"])
                session.add(
                    Concept(
                        subject_id=subj.id,
                        module=norm_mod,
                        topic=row["concept_name"].strip()[:255],
                        canonical_key=canonical_key,
                    )
                )

        if apply_writes:
            await session.commit()
            sidecar_path = parsed_dir / "lecture_concept_map.csv"
            summary.sidecar_mappings_written = write_lecture_concept_sidecar(
                approved_rows, sidecar_path
            )

        return summary

    if db is not None:
        return await _run(db)

    async with async_session_factory() as session:
        return await _run(session)


def main() -> None:
    parser = argparse.ArgumentParser(description="Import approved syllabus concept groups (dry-run by default).")
    parser.add_argument("--parsed-dir", type=Path, default=DEFAULT_PARSED_DIR)
    parser.add_argument("--draft-csv", type=Path, default=None)
    parser.add_argument("--yes", action="store_true", help="Actually write to DB (otherwise dry-run).")
    parser.add_argument(
        "--i-know-this-is-dev",
        action="store_true",
        help="Required dev-DB safety acknowledgement when --yes is passed.",
    )
    parser.add_argument(
        "--allow-db-name",
        default=None,
        help="Override required padam_demo database name for --yes runs.",
    )
    args = parser.parse_args()

    res = asyncio.run(
        import_syllabus_concepts(
            parsed_dir=args.parsed_dir,
            draft_csv=args.draft_csv,
            apply_writes=args.yes,
            i_know_this_is_dev=args.i_know_this_is_dev,
            allow_db_name=args.allow_db_name,
        )
    )
    mode = "DRY-RUN" if res.dry_run else "APPLIED"
    print(
        f"[{mode}] courses={res.course_codes} | "
        f"subjects(found={res.subjects_found}, to_create/created={res.subjects_created}) | "
        f"rows(approved={res.approved_rows}, skipped_non_approved={res.skipped_non_approved}) | "
        f"concepts(to_create/created={res.concepts_created}, existing={res.concepts_existing}) | "
        f"sidecar_rows={res.sidecar_mappings_written}"
    )


if __name__ == "__main__":
    main()
