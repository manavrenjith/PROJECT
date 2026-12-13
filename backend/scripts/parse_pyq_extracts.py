"""Parse human-verified PYQ extract .txt files into pyq_items_draft.csv and review.csv.

Usage:
    cd backend
    python -m scripts.parse_pyq_extracts [--include-scheme 2019] [--module-rule rule.json]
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


def load_module_rule(rule_path: Optional[Path]) -> Dict[str, Dict[str, int]]:
    if rule_path is None:
        return DEFAULT_KTU_2019_MODULE_RULE
    data = json.loads(rule_path.read_text(encoding="utf-8"))
    return {
        str(part).upper(): {str(k): int(v) for k, v in mapping.items()}
        for part, mapping in data.items()
    }


def _parse_exam_month_year(raw: str, file_name: str) -> Tuple[str, str, str]:
    """Return (paper_label, exam_month, exam_year)."""
    text = (raw or "").strip()
    m_month = re.search(rf"\b({_MONTHS})\b", text, re.IGNORECASE)
    m_year = re.search(r"\b(20\d{2})\b", text)
    exam_month = m_month.group(1).capitalize() if m_month else ""
    exam_year = m_year.group(1) if m_year else ""

    session_tag = ""
    combined = f"{text} {file_name}".lower()
    if "supp" in combined:
        session_tag = "Supplementary"
    elif "regular" in combined:
        session_tag = "Regular"

    if exam_month and exam_year:
        paper_label = f"{exam_month} {exam_year}" + (f" {session_tag}" if session_tag else "")
    else:
        paper_label = text or file_name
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


def parse_single_pyq_file(
    path: Path,
    *,
    module_rule: Dict[str, Dict[str, int]],
    include_schemes: Set[str],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], bool]:
    """Parse one PYQ extract file into (draft_rows, review_rows, included_in_draft)."""
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not lines:
        return [], [], False

    # Header: COURSE CODE | COURSE NAME | EXAM MONTH AND YEAR | SCHEME | MAX MARKS | DURATION | PAGES
    hdr = [p.strip() for p in lines[0].split("|")]
    course_code = hdr[0].upper() if len(hdr) > 0 else ""
    exam_raw = hdr[2] if len(hdr) > 2 else ""
    scheme_printed = hdr[3] if len(hdr) > 3 else ""
    max_marks_raw = hdr[4] if len(hdr) > 4 else ""
    m_max = re.search(r"\d+", max_marks_raw)
    max_marks = int(m_max.group(0)) if m_max else None

    paper_label, exam_month, exam_year = _parse_exam_month_year(exam_raw, path.stem)

    draft_rows: List[Dict[str, Any]] = []
    review_rows: List[Dict[str, Any]] = []

    scheme_norm = scheme_printed.strip()
    scheme_included = scheme_norm in include_schemes
    if scheme_norm != "2019":
        review_rows.append({
            "course_code": course_code,
            "paper_label": paper_label,
            "severity": "WARNING",
            "check_name": "NON_2019_SCHEME",
            "question_no": "",
            "message": f"Scheme is '{scheme_printed}' (not 2019); excluded={not scheme_included}.",
        })

    in_table = False
    first_marks_by_q: Dict[Tuple[str, str], Optional[int]] = {}
    seen_q_keys: Set[Tuple[str, str, str]] = set()
    total_resolved_marks = 0

    for ln in lines[1:]:
        upper = ln.upper()
        if upper.startswith("PART | QUESTION NO"):
            in_table = True
            continue
        if upper.startswith("NOTES") or upper.startswith("CHECK"):
            in_table = False
            continue
        if not in_table:
            continue

        parts = [p.strip() for p in ln.split("|")]
        if len(parts) < 5:
            continue

        part = parts[0].upper()
        q_no = parts[1]
        subpart = "" if parts[2].upper() in {"-", "NONE", "NA", "N/A"} else parts[2]
        marks_raw = parts[3]
        q_text = " | ".join(parts[4:]).strip()

        # Flag UNCLEAR cells
        for col_name, col_val in (
            ("part", part),
            ("question_no", q_no),
            ("marks", marks_raw),
            ("question_text", q_text),
        ):
            if "UNCLEAR" in col_val.upper():
                review_rows.append({
                    "course_code": course_code,
                    "paper_label": paper_label,
                    "severity": "WARNING",
                    "check_name": "UNCLEAR_CELL",
                    "question_no": q_no,
                    "message": f"UNCLEAR value in {col_name} for {part} Q{q_no} {subpart}: {col_val!r}",
                })

        # Duplicate (part, question_no, subpart) inside paper
        q_sig = (part, q_no, subpart.lower())
        if q_sig in seen_q_keys:
            review_rows.append({
                "course_code": course_code,
                "paper_label": paper_label,
                "severity": "ERROR",
                "check_name": "DUPLICATE_QUESTION_NO",
                "question_no": q_no,
                "message": f"Duplicate question key in {paper_label}: Part {part} Q{q_no} {subpart}".strip(),
            })
        else:
            seen_q_keys.add(q_sig)

        # Resolve marks (numeric or INHERIT from first row of same (part, q_no))
        marks_resolved: Optional[int] = None
        m_upper = marks_raw.strip().upper()
        if m_upper == "INHERIT":
            marks_resolved = first_marks_by_q.get((part, q_no))
            if marks_resolved is None:
                review_rows.append({
                    "course_code": course_code,
                    "paper_label": paper_label,
                    "severity": "WARNING",
                    "check_name": "UNRESOLVED_INHERIT_MARKS",
                    "question_no": q_no,
                    "message": f"INHERIT marks on {part} Q{q_no} {subpart} has no prior numeric marks.",
                })
        elif m_upper.isdigit():
            marks_resolved = int(m_upper)
            if (part, q_no) not in first_marks_by_q:
                first_marks_by_q[(part, q_no)] = marks_resolved

        if marks_resolved is not None:
            total_resolved_marks += marks_resolved

        module_str, module_src = resolve_module_by_rule(part, q_no, module_rule)
        if not module_str:
            review_rows.append({
                "course_code": course_code,
                "paper_label": paper_label,
                "severity": "WARNING",
                "check_name": "MISSING_MODULE",
                "question_no": q_no,
                "message": f"Could not derive module for Part '{part}' Q'{q_no}'.",
            })

        has_figure = "true" if "[FIGURE]" in q_text.upper() else "false"
        draft_rows.append({
            "course_code": course_code,
            "paper_label": paper_label,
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

    if max_marks is not None and total_resolved_marks != max_marks:
        review_rows.append({
            "course_code": course_code,
            "paper_label": paper_label,
            "severity": "WARNING",
            "check_name": "MARKS_SUM_MISMATCH",
            "question_no": "",
            "message": f"Sum of resolved marks ({total_resolved_marks}) != printed MAX MARKS ({max_marks}).",
        })

    if not scheme_included:
        return [], review_rows, False

    return draft_rows, review_rows, True


def run_parse_pyq(
    content_dir: Path = DEFAULT_CONTENT_DIR,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    *,
    include_schemes: Optional[Set[str]] = None,
    module_rule_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Parse all <CODE>/pyq/*.txt files under content_dir."""
    schemes = include_schemes or {"2019"}
    rule = load_module_rule(module_rule_path)
    pyq_files = sorted(content_dir.glob("*/pyq/*.txt"))

    all_drafts: List[Dict[str, Any]] = []
    all_reviews: List[Dict[str, Any]] = []
    papers_parsed = 0
    papers_excluded = 0

    for txt_path in pyq_files:
        drafts, reviews, included = parse_single_pyq_file(
            txt_path,
            module_rule=rule,
            include_schemes=schemes,
        )
        papers_parsed += 1
        if not included:
            papers_excluded += 1
        all_drafts.extend(drafts)
        all_reviews.extend(reviews)

    output_dir.mkdir(parents=True, exist_ok=True)
    draft_fields = [
        "course_code",
        "paper_label",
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

    review_fields = ["course_code", "paper_label", "severity", "check_name", "question_no", "message"]
    with (output_dir / "pyq_review.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=review_fields)
        w.writeheader()
        w.writerows(all_reviews)

    return {
        "files_found": len(pyq_files),
        "papers_parsed": papers_parsed,
        "papers_excluded": papers_excluded,
        "draft_items": len(all_drafts),
        "review_flags": len(all_reviews),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse PYQ extract .txt files into pyq_items_draft.csv.")
    parser.add_argument("--content-dir", type=Path, default=DEFAULT_CONTENT_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--include-scheme",
        action="append",
        default=[],
        help="Additional schemes to include (default: 2019 only).",
    )
    parser.add_argument("--module-rule", type=Path, default=None, help="Optional JSON module rule file.")
    args = parser.parse_args()

    schemes = {"2019"} | {s.strip() for s in args.include_scheme if s.strip()}
    res = run_parse_pyq(
        content_dir=args.content_dir,
        output_dir=args.output_dir,
        include_schemes=schemes,
        module_rule_path=args.module_rule,
    )
    print(f"Parsed PYQ extracts into {args.output_dir}: {res}")


if __name__ == "__main__":
    main()
