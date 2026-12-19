"""Parse human-verified PYQ extract .txt files (single or batch*.txt) into CSVs.

Supports multi-paper batch files delimited by:
  ===== PAPER <n>: <pdf file name> =====

Validates KTU 2019 layout:
- Part A: 10 questions (1..10), marks sum = 30
- Part B: 10 questions (11..20, 2 per module), each question sum = 14 (effective 70, total 100)
- Course code matches expected (default CST201), scheme is 2019, no UNCLEAR marks.
Papers failing strict checks go to needs_manual.csv; NOTES warnings stay WARNING.

Usage:
    cd backend
    python -m scripts.parse_pyq_extracts
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_CONTENT_DIR = _REPO_ROOT / "content" / "2019" / "CS" / "S3"
DEFAULT_OUTPUT_DIR = DEFAULT_CONTENT_DIR / "_parsed"

DEFAULT_KTU_2019_MODULE_RULE: Dict[str, Dict[str, int]] = {
    "A": {str(q): ((q - 1) // 2) + 1 for q in range(1, 11)},
    "B": {str(q): ((q - 11) // 2) + 1 for q in range(11, 21)},
}

_MONTHS = (
    "January|February|March|April|May|June|July|August|September|October|November|December"
)
_PAPER_MARKER_RE = re.compile(r"^=====\s*PAPER\s+\d+\s*:\s*(.+?)\s*=====$", re.IGNORECASE)


def load_module_rule(rule_path: Optional[Path]) -> Dict[str, Dict[str, int]]:
    if rule_path is None:
        return DEFAULT_KTU_2019_MODULE_RULE
    data = json.loads(rule_path.read_text(encoding="utf-8"))
    return {
        str(part).upper(): {str(k): int(v) for k, v in mapping.items()}
        for part, mapping in data.items()
    }


def _parse_exam_month_year(raw: str, file_name: str) -> Tuple[str, str, str]:
    """Derive (paper_label, exam_month, exam_year) prioritizing PDF file_name."""
    fn_spaced = re.sub(r"[_\-]+", " ", Path(file_name).stem)
    m_month = re.search(rf"\b({_MONTHS})\b", fn_spaced, re.IGNORECASE)
    if not m_month:
        m_month = re.search(rf"\b({_MONTHS})\b", raw or "", re.IGNORECASE)
    m_year = re.search(r"\b(20\d{2})\b", fn_spaced)
    if not m_year:
        m_year = re.search(r"\b(20\d{2})\b", raw or "")

    exam_month = m_month.group(1).capitalize() if m_month else ""
    exam_year = m_year.group(1) if m_year else ""

    combined_fn = fn_spaced.lower()
    session_tag = ""
    if "supp" in combined_fn:
        session_tag = "Supplementary"
    elif "regular" in combined_fn:
        session_tag = "Regular"

    if exam_month and exam_year:
        paper_label = f"{exam_month} {exam_year}" + (f" {session_tag}" if session_tag else "")
    else:
        paper_label = (raw or "").strip() or Path(file_name).stem
    return paper_label, exam_month, exam_year


def resolve_module_by_rule(
    part: str,
    question_no: str,
    rule: Dict[str, Dict[str, int]],
) -> Tuple[str, str]:
    """Derive 'Module N' from (part, question_no) using the configured rule."""
    p_key = (part or "").strip().upper()
    q_clean = re.sub(r"[^0-9]", "", (question_no or "").strip())
    if not q_clean or p_key not in rule:
        return "", ""
    mod_num = rule[p_key].get(q_clean)
    if mod_num is None:
        return "", ""
    return f"Module {mod_num}", "ktu_2019_rule"


def split_batch_blocks(path: Path) -> List[Tuple[str, List[str]]]:
    """Split a .txt file into [(source_pdf_name, non_empty_lines), ...]."""
    raw_lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    blocks: List[Tuple[str, List[str]]] = []
    cur_name = path.name
    cur_lines: List[str] = []

    for ln in raw_lines:
        m = _PAPER_MARKER_RE.match(ln)
        if m:
            if cur_lines:
                blocks.append((cur_name, cur_lines))
                cur_lines = []
            cur_name = m.group(1).strip()
        else:
            cur_lines.append(ln)

    if cur_lines:
        blocks.append((cur_name, cur_lines))
    return blocks


def _scheme_matches(scheme_printed: str, include_schemes: Set[str]) -> bool:
    s_clean = (scheme_printed or "").strip()
    m = re.match(r"^(20\d{2})\b", s_clean)
    token = m.group(1) if m else s_clean
    return token in include_schemes or s_clean in include_schemes


def parse_paper_block(
    lines: List[str],
    source_name: str,
    *,
    module_rule: Dict[str, Dict[str, int]],
    include_schemes: Set[str],
    expected_course_code: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Optional[Dict[str, str]], Dict[str, Any]]:
    """Parse & validate one paper block. Returns (draft_rows, review_rows, needs_manual_row, paper_summary)."""
    if not lines:
        return [], [], None, {}

    header_printed = lines[0]
    hdr = [p.strip() for p in header_printed.split("|")]
    course_code = hdr[0].upper() if len(hdr) > 0 else ""
    exam_raw = hdr[2] if len(hdr) > 2 else ""
    scheme_printed = hdr[3] if len(hdr) > 3 else ""
    max_marks_raw = hdr[4] if len(hdr) > 4 else ""
    m_max = re.search(r"\d+", max_marks_raw)
    max_marks = int(m_max.group(0)) if m_max else None

    paper_label, exam_month, exam_year = _parse_exam_month_year(exam_raw, source_name)

    draft_rows: List[Dict[str, Any]] = []
    review_rows: List[Dict[str, Any]] = []
    fail_reasons: List[str] = []
    warn_reasons: List[str] = []

    if expected_course_code and course_code != expected_course_code.upper():
        fail_reasons.append(f"COURSE_CODE_MISMATCH (printed={course_code!r}, expected={expected_course_code!r})")

    if not _scheme_matches(scheme_printed, include_schemes):
        fail_reasons.append(f"NON_2019_SCHEME (printed={scheme_printed!r})")

    section: Optional[str] = None
    notes_lines: List[str] = []
    first_marks_by_q: Dict[Tuple[str, str], Optional[int]] = {}
    seen_q_keys: Set[Tuple[str, str, str]] = set()

    for ln in lines[1:]:
        upper = ln.upper()
        if upper.startswith("PART | QUESTION NO"):
            section = "TABLE"
            continue
        if upper.startswith("NOTES"):
            section = "NOTES"
            rest = ln.split(":", 1)[1].strip() if ":" in ln else ""
            if rest and rest.lower() not in {"none", "none."}:
                notes_lines.append(rest)
            continue
        if upper.startswith("CHECK"):
            section = "CHECK"
            continue

        if section == "NOTES":
            if ln.lower() not in {"none", "none."}:
                notes_lines.append(ln)
            continue

        if section != "TABLE":
            continue

        parts = [p.strip() for p in ln.split("|")]
        if len(parts) < 5:
            continue

        part = parts[0].upper()
        q_no = parts[1]
        subpart = "" if parts[2].upper() in {"-", "NONE", "NA", "N/A"} else parts[2]
        marks_raw = parts[3]
        q_text = " | ".join(parts[4:]).strip()

        for col_name, col_val in (
            ("part", part),
            ("question_no", q_no),
            ("marks", marks_raw),
            ("question_text", q_text),
        ):
            if "UNCLEAR" in col_val.upper():
                fail_reasons.append(f"UNCLEAR_CELL ({col_name} on {part} Q{q_no} {subpart})")

        q_sig = (part, q_no, subpart.lower())
        if q_sig in seen_q_keys:
            fail_reasons.append(f"DUPLICATE_QUESTION_NO ({part} Q{q_no} {subpart})")
        else:
            seen_q_keys.add(q_sig)

        marks_resolved: Optional[int] = None
        m_upper = marks_raw.strip().upper()
        if m_upper == "INHERIT":
            marks_resolved = first_marks_by_q.get((part, q_no))
            if marks_resolved is None:
                fail_reasons.append(f"UNRESOLVED_INHERIT_MARKS ({part} Q{q_no} {subpart})")
        elif m_upper.isdigit():
            marks_resolved = int(m_upper)
            if (part, q_no) not in first_marks_by_q:
                first_marks_by_q[(part, q_no)] = marks_resolved
        else:
            fail_reasons.append(f"NON_NUMERIC_MARKS ({part} Q{q_no} {subpart}: {marks_raw!r})")

        module_str, module_src = resolve_module_by_rule(part, q_no, module_rule)
        if not module_str:
            fail_reasons.append(f"MISSING_MODULE ({part} Q{q_no})")

        has_figure = "true" if "[FIGURE]" in q_text.upper() else "false"
        draft_rows.append({
            "course_code": course_code,
            "paper_label": paper_label,
            "header_printed": header_printed,
            "exam_month": exam_month,
            "exam_year": exam_year,
            "scheme_printed": scheme_printed,
            "part": part,
            "question_no": q_no,
            "subpart": subpart,
            "marks_raw": marks_raw,
            "marks_resolved": "" if marks_resolved is None else str(marks_resolved),
            "question_text": q_text,
            "has_figure": has_figure,
            "module": module_str,
            "module_source": module_src,
        })

    # KTU 2019 Part A (10 x 3 = 30) and Part B (10 questions 11..20, each = 14, effective 70)
    part_a = [r for r in draft_rows if r["part"] == "A"]
    part_b = [r for r in draft_rows if r["part"] == "B"]
    part_a_qnos = {r["question_no"] for r in part_a}
    part_b_qnos = {r["question_no"] for r in part_b}

    if len(part_a_qnos) != 10:
        fail_reasons.append(f"PART_A_COUNT_MISMATCH (got={len(part_a_qnos)}, expected=10)")
    if len(part_b_qnos) != 10:
        fail_reasons.append(f"PART_B_COUNT_MISMATCH (got={len(part_b_qnos)}, expected=10)")

    part_a_sum = sum(int(r["marks_resolved"]) for r in part_a if r["marks_resolved"].isdigit())
    if part_a_sum != 30:
        fail_reasons.append(f"PART_A_MARKS_SUM_MISMATCH (got={part_a_sum}, expected=30)")

    part_b_by_q: Dict[str, int] = {}
    for r in part_b:
        if r["marks_resolved"].isdigit():
            part_b_by_q[r["question_no"]] = part_b_by_q.get(r["question_no"], 0) + int(r["marks_resolved"])
    bad_b = [f"Q{q}={s}" for q, s in sorted(part_b_by_q.items()) if s != 14]
    if bad_b:
        fail_reasons.append(f"PART_B_QUESTION_MARKS_NOT_14 ({', '.join(bad_b)})")

    if max_marks is not None and max_marks != 100:
        fail_reasons.append(f"MAX_MARKS_NOT_100 (printed={max_marks})")

    # NOTES warnings (guessed sub-part label, obscured header, inferred marks) -> WARNING, not FAIL
    notes_blob = " ".join(notes_lines)
    if re.search(r"sub-?part\s+letter.*not\s+printed|inferred|obscured", notes_blob, re.IGNORECASE):
        warn_reasons.append(notes_blob[:300])

    if fail_reasons:
        reason_str = "; ".join(fail_reasons)
        review_rows.append({
            "course_code": course_code,
            "paper_label": paper_label,
            "file_name": source_name,
            "status": "FAIL",
            "reason": reason_str,
            "items": len(draft_rows),
        })
        needs_manual = {
            "course_code": course_code,
            "paper_label": paper_label,
            "file_name": source_name,
            "reason": reason_str,
        }
        return [], review_rows, needs_manual, {"status": "FAIL", "paper_label": paper_label}

    status = "WARNING" if warn_reasons else "PASS"
    review_rows.append({
        "course_code": course_code,
        "paper_label": paper_label,
        "file_name": source_name,
        "status": status,
        "reason": "; ".join(warn_reasons),
        "items": len(draft_rows),
    })
    return draft_rows, review_rows, None, {"status": status, "paper_label": paper_label}


def _discover_extract_files(content_dir: Path) -> List[Path]:
    extracts = sorted(content_dir.glob("*/pyq/extracts/batch*.txt"))
    if extracts:
        return extracts
    batches = sorted(content_dir.glob("*/pyq/batch*.txt"))
    if batches:
        return batches
    return sorted(content_dir.glob("*/pyq/*.txt"))


def run_parse_pyq(
    content_dir: Path = DEFAULT_CONTENT_DIR,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    *,
    include_schemes: Optional[Set[str]] = None,
    module_rule_path: Optional[Path] = None,
    expected_course_code: Optional[str] = None,
) -> Dict[str, Any]:
    """Parse all PYQ extract files under content_dir into _parsed/."""
    schemes = include_schemes or {"2019"}
    rule = load_module_rule(module_rule_path)
    txt_files = _discover_extract_files(content_dir)

    all_drafts: List[Dict[str, Any]] = []
    all_reviews: List[Dict[str, Any]] = []
    all_manual: List[Dict[str, str]] = []
    papers_parsed = 0
    papers_passed = 0
    papers_warned = 0
    papers_failed = 0

    for txt_path in txt_files:
        for source_name, block_lines in split_batch_blocks(txt_path):
            drafts, reviews, manual, summary = parse_paper_block(
                block_lines,
                source_name,
                module_rule=rule,
                include_schemes=schemes,
                expected_course_code=expected_course_code,
            )
            papers_parsed += 1
            st = summary.get("status")
            if st == "FAIL":
                papers_failed += 1
            elif st == "WARNING":
                papers_passed += 1
                papers_warned += 1
            elif st == "PASS":
                papers_passed += 1

            all_drafts.extend(drafts)
            all_reviews.extend(reviews)
            if manual is not None:
                all_manual.append(manual)

    output_dir.mkdir(parents=True, exist_ok=True)
    draft_fields = [
        "course_code",
        "paper_label",
        "header_printed",
        "exam_month",
        "exam_year",
        "scheme_printed",
        "part",
        "question_no",
        "subpart",
        "marks_raw",
        "marks_resolved",
        "question_text",
        "has_figure",
        "module",
        "module_source",
    ]
    with (output_dir / "pyq_items_draft.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=draft_fields)
        w.writeheader()
        w.writerows(all_drafts)

    review_fields = ["course_code", "paper_label", "file_name", "status", "reason", "items"]
    with (output_dir / "pyq_review.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=review_fields)
        w.writeheader()
        w.writerows(all_reviews)

    manual_fields = ["course_code", "paper_label", "file_name", "reason"]
    with (output_dir / "needs_manual.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=manual_fields)
        w.writeheader()
        w.writerows(all_manual)

    return {
        "files_found": len(txt_files),
        "papers_parsed": papers_parsed,
        "papers_passed": papers_passed,
        "papers_warned": papers_warned,
        "papers_failed": papers_failed,
        "draft_items": len(all_drafts),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse PYQ extract .txt files into pyq_items_draft.csv.")
    parser.add_argument("--content-dir", type=Path, default=DEFAULT_CONTENT_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--course-code", default=None)
    parser.add_argument("--include-scheme", action="append", default=[])
    parser.add_argument("--module-rule", type=Path, default=None)
    args = parser.parse_args()

    schemes = {"2019"} | {s.strip() for s in args.include_scheme if s.strip()}
    res = run_parse_pyq(
        content_dir=args.content_dir,
        output_dir=args.output_dir,
        include_schemes=schemes,
        module_rule_path=args.module_rule,
        expected_course_code=args.course_code,
    )
    print(f"Parsed PYQ extracts into {args.output_dir}: {res}")


if __name__ == "__main__":
    main()
