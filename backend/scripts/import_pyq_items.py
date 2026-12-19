"""Idempotent CSV importer for KTU PYQ items into pyq_items.

Expected CSV columns:
  Required: subject_code, exam_year, part, question_no, marks, question_text
  Optional: exam_session, paper_code, module, sub_part, choice_group,
            concept_topic, review_status, reviewed_by, source_document_id

Usage:
  cd backend
  python -m scripts.import_pyq_items ../docs/templates/pyq_items_template.csv [--dry-run] [--allow-partial]
"""
import argparse
import asyncio
import csv
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.models.academic_document import AcademicDocument  # noqa: E402
from app.db.models.pyq_item import PyqItem  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.services.concepts import (  # noqa: E402
    is_usable_topic,
    normalize_module_label,
    resolve_concept,
)

REQUIRED_COLUMNS = {"subject_code", "exam_year", "part", "question_no", "marks", "question_text"}
MIN_PLAUSIBLE_YEAR = 2000
MAX_PLAUSIBLE_YEAR = 2035


@dataclass
class RowError:
    row_number: int
    message: str


@dataclass
class ValidatedPyqRow:
    row_number: int
    subject_id: uuid.UUID
    source_document_id: Optional[uuid.UUID]
    exam_year: int
    exam_session: Optional[str]
    paper_code: Optional[str]
    part: str
    module: Optional[str]
    question_no: str
    sub_part: Optional[str]
    marks: int
    choice_group: Optional[str]
    concept_topic: Optional[str]
    question_text: str
    review_status: str
    reviewed_by: Optional[str]

    @property
    def identity_key(self) -> Tuple[uuid.UUID, int, str, str, str]:
        return (
            self.subject_id,
            self.exam_year,
            self.exam_session or "",
            self.question_no,
            self.sub_part or "",
        )


@dataclass
class ImportPyqSummary:
    total_rows: int = 0
    valid_rows: int = 0
    inserted: int = 0
    would_insert: int = 0
    skipped_existing: int = 0
    skipped_invalid: int = 0
    aborted: bool = False
    dry_run: bool = False
    allow_partial: bool = False
    errors: List[RowError] = field(default_factory=list)


def _clean_opt(val: Optional[str], max_len: Optional[int] = None) -> Optional[str]:
    if val is None:
        return None
    s = val.strip()
    if not s:
        return None
    return s[:max_len] if max_len else s


async def import_pyq_csv(
    csv_path: str | Path,
    *,
    dry_run: bool = False,
    allow_partial: bool = False,
    db: Optional[AsyncSession] = None,
) -> ImportPyqSummary:
    """Validate and import PYQ items from a CSV file into pyq_items."""
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(f"CSV file not found: {path}")

    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError("CSV file is empty or missing a header row.")
        header_set = {col.strip() for col in reader.fieldnames if col}
        missing_cols = sorted(REQUIRED_COLUMNS - header_set)
        if missing_cols:
            raise ValueError(f"CSV missing required columns: {', '.join(missing_cols)}")
        raw_rows: List[Tuple[int, Dict[str, Any]]] = [
            (idx, {k.strip(): (v if v is not None else "") for k, v in row.items() if k is not None})
            for idx, row in enumerate(reader, start=1)
        ]

    async def _run(session: AsyncSession) -> ImportPyqSummary:
        summary = ImportPyqSummary(
            total_rows=len(raw_rows),
            dry_run=dry_run,
            allow_partial=allow_partial,
        )

        subjects_by_code: Dict[str, Subject] = {
            s.code.strip().upper(): s
            for s in (await session.execute(select(Subject))).scalars().all()
        }
        existing_doc_ids = set(
            (await session.execute(select(AcademicDocument.id))).scalars().all()
        )
        existing_identities: set[Tuple[uuid.UUID, int, str, str, str]] = {
            (r[0], r[1], r[2] or "", r[3], r[4] or "")
            for r in (
                await session.execute(
                    select(
                        PyqItem.subject_id,
                        PyqItem.exam_year,
                        PyqItem.exam_session,
                        PyqItem.question_no,
                        PyqItem.sub_part,
                    )
                )
            ).all()
        }

        seen_csv_keys: Dict[Tuple[uuid.UUID, int, str, str, str], int] = {}
        validated_rows: List[ValidatedPyqRow] = []

        for row_num, row in raw_rows:
            row_errs: List[str] = []

            subj_code = row.get("subject_code", "").strip().upper()
            subject = subjects_by_code.get(subj_code)
            if not subj_code:
                row_errs.append("subject_code is required")
            elif subject is None:
                row_errs.append(f"unknown subject_code '{subj_code}'")

            raw_year = row.get("exam_year", "").strip()
            exam_year = 0
            try:
                exam_year = int(raw_year)
                if not (MIN_PLAUSIBLE_YEAR <= exam_year <= MAX_PLAUSIBLE_YEAR):
                    row_errs.append(
                        f"exam_year {exam_year} outside plausible range [{MIN_PLAUSIBLE_YEAR}, {MAX_PLAUSIBLE_YEAR}]"
                    )
            except ValueError:
                row_errs.append(f"invalid integer exam_year '{raw_year}'")

            part = row.get("part", "").strip().upper()
            if part not in ("A", "B"):
                row_errs.append(f"part must be 'A' or 'B', got '{row.get('part', '')}'")

            raw_marks = row.get("marks", "").strip()
            marks = 0
            try:
                marks = int(raw_marks)
                if marks <= 0:
                    row_errs.append(f"marks must be positive, got {marks}")
            except ValueError:
                row_errs.append(f"invalid integer marks '{raw_marks}'")

            question_no = row.get("question_no", "").strip()
            if not question_no:
                row_errs.append("question_no is required")
            elif len(question_no) > 30:
                row_errs.append("question_no exceeds 30 characters")

            question_text = row.get("question_text", "").strip()
            if not question_text:
                row_errs.append("question_text is required")

            exam_session = _clean_opt(row.get("exam_session"), max_len=50)
            paper_code = _clean_opt(row.get("paper_code"), max_len=50)
            raw_module = _clean_opt(row.get("module"))
            norm_module = normalize_module_label(raw_module) if raw_module else None
            sub_part = _clean_opt(row.get("sub_part"), max_len=30)
            choice_group = _clean_opt(row.get("choice_group"), max_len=64)

            concept_topic = _clean_opt(row.get("concept_topic"), max_len=255)
            if concept_topic is not None and not is_usable_topic(concept_topic):
                row_errs.append(f"unusable concept_topic '{concept_topic}'")

            raw_status = row.get("review_status", "").strip().upper()
            review_status = raw_status if raw_status else "DRAFT"
            if review_status not in ("DRAFT", "REVIEWED"):
                row_errs.append(f"review_status must be DRAFT or REVIEWED, got '{raw_status}'")

            reviewed_by = _clean_opt(row.get("reviewed_by"), max_len=100)

            source_document_id: Optional[uuid.UUID] = None
            raw_doc_id = _clean_opt(row.get("source_document_id"))
            if raw_doc_id is not None:
                try:
                    source_document_id = uuid.UUID(raw_doc_id)
                    if source_document_id not in existing_doc_ids:
                        row_errs.append(f"source_document_id '{raw_doc_id}' not found")
                except ValueError:
                    row_errs.append(f"invalid UUID source_document_id '{raw_doc_id}'")

            if not row_errs and subject is not None:
                vrow = ValidatedPyqRow(
                    row_number=row_num,
                    subject_id=subject.id,
                    source_document_id=source_document_id,
                    exam_year=exam_year,
                    exam_session=exam_session,
                    paper_code=paper_code,
                    part=part,
                    module=norm_module,
                    question_no=question_no,
                    sub_part=sub_part,
                    marks=marks,
                    choice_group=choice_group,
                    concept_topic=concept_topic,
                    question_text=question_text,
                    review_status=review_status,
                    reviewed_by=reviewed_by,
                )
                id_key = vrow.identity_key
                if id_key in seen_csv_keys:
                    row_errs.append(
                        f"duplicate item in CSV (matches row {seen_csv_keys[id_key]})"
                    )
                else:
                    seen_csv_keys[id_key] = row_num
                    validated_rows.append(vrow)

            if row_errs:
                summary.errors.append(RowError(row_number=row_num, message="; ".join(row_errs)))

        summary.valid_rows = len(validated_rows)

        if summary.errors and not allow_partial:
            summary.aborted = True
            summary.skipped_invalid = len(summary.errors)
            return summary

        summary.skipped_invalid = len(summary.errors)

        for vrow in validated_rows:
            if vrow.identity_key in existing_identities:
                summary.skipped_existing += 1
                continue

            if dry_run:
                summary.would_insert += 1
                existing_identities.add(vrow.identity_key)
                continue

            concept_id: Optional[uuid.UUID] = None
            if vrow.concept_topic is not None:
                concept = await resolve_concept(
                    subject_id=vrow.subject_id,
                    module=vrow.module,
                    topic=vrow.concept_topic,
                    db=session,
                )
                if concept is not None:
                    concept_id = concept.id

            item = PyqItem(
                id=uuid.uuid4(),
                subject_id=vrow.subject_id,
                concept_id=concept_id,
                source_document_id=vrow.source_document_id,
                exam_year=vrow.exam_year,
                exam_session=vrow.exam_session,
                paper_code=vrow.paper_code,
                part=vrow.part,
                module=vrow.module,
                question_no=vrow.question_no,
                sub_part=vrow.sub_part,
                marks=vrow.marks,
                choice_group=vrow.choice_group,
                question_text=vrow.question_text,
                review_status=vrow.review_status,
                reviewed_by=vrow.reviewed_by,
            )
            try:
                async with session.begin_nested():
                    session.add(item)
                    await session.flush()
                summary.inserted += 1
                existing_identities.add(vrow.identity_key)
            except IntegrityError:
                summary.skipped_existing += 1

        return summary

    if db is not None:
        return await _run(db)

    async with async_session_factory() as session:
        summary = await _run(session)
        if not dry_run and not summary.aborted:
            await session.commit()
        return summary


def print_summary(summary: ImportPyqSummary) -> None:
    mode = "DRY-RUN" if summary.dry_run else "IMPORT"
    print(f"=== PYQ Items {mode} Summary ===")
    print(f"Total CSV rows     : {summary.total_rows}")
    print(f"Valid rows         : {summary.valid_rows}")
    print(f"Skipped (existing) : {summary.skipped_existing}")
    print(f"Invalid rows       : {summary.skipped_invalid}")
    if summary.dry_run:
        print(f"Would insert       : {summary.would_insert}")
    else:
        print(f"Inserted           : {summary.inserted}")
    if summary.aborted:
        print("Status             : ABORTED (all-or-nothing; 0 rows imported)")
    if summary.errors:
        print("\nRow errors:")
        for err in summary.errors:
            print(f"  Row {err.row_number}: {err.message}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Import KTU PYQ items from a CSV file.")
    parser.add_argument("csv_path", help="Path to CSV file matching docs/templates/pyq_items_template.csv")
    parser.add_argument("--dry-run", action="store_true", help="Validate without modifying the database.")
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help="Import valid rows even when some rows fail validation, listing skipped rows.",
    )
    args = parser.parse_args()
    from scripts._target_guard import guard_target

    guard_target(write=not args.dry_run)
    summary = asyncio.run(
        import_pyq_csv(args.csv_path, dry_run=args.dry_run, allow_partial=args.allow_partial)
    )
    print_summary(summary)
    if summary.aborted:
        sys.exit(1)


if __name__ == "__main__":
    main()
