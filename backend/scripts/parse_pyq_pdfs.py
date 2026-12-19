"""Deterministic parser and validator for KTU question-paper PDFs.

Uses pypdf only. Papers with 0 extractable text (scans) or any validation failure
(course code, scheme, Part A/B counts, marks sum) are routed to needs_manual.csv
with the exact failure reason and are never silently fixed or guessed.

Usage:
    cd backend
    python -m scripts.parse_pyq_pdfs [--include-scheme 2019] [--module-rule rule.json]
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from pypdf import PdfReader

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_PDF_DIR = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "CST201" / "pyq"
DEFAULT_OUTPUT_DIR = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "_parsed"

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


def _derive_paper_label(file_name: str, full_text: str) -> Tuple[str, str, str]:
    fn_spaced = re.sub(r"[_\-]+", " ", file_name)
    m_month = re.search(rf"\b({_MONTHS})\b", fn_spaced, re.IGNORECASE)
    if not m_month:
        m_month = re.search(rf"\b({_MONTHS})\b", full_text, re.IGNORECASE)
    m_year = re.search(r"\b(20\d{2})\b", fn_spaced)
    if not m_year:
        m_year = re.search(r"\b(20\d{2})\b", full_text)

    month = m_month.group(1).capitalize() if m_month else ""
    year = m_year.group(1) if m_year else ""
    fn_lower = fn_spaced.lower()
    tag = ""
    if "supp" in fn_lower:
        tag = " Supplementary"
    elif "regular" in fn_lower:
        tag = " Regular"

    if month and year:
        return f"{month} {year}{tag}", month, year
    return Path(file_name).stem, month, year


def _resolve_module(part: str, q_no: str, rule: Dict[str, Dict[str, int]]) -> Tuple[str, str]:
    p = (part or "").strip().upper()
    q_clean = re.sub(r"[^0-9]", "", (q_no or "").strip())
    if not q_clean or p not in rule:
        return "", ""
    m_num = rule[p].get(q_clean)
    if m_num is None:
        return "", ""
    return f"Module {m_num}", "ktu_2019_rule"


def _extract_header_fields(full_text: str) -> Dict[str, Any]:
    course_code = ""
    m_code = re.search(r"Course\s+Code\s*:\s*([A-Za-z0-9]+)", full_text, re.IGNORECASE)
    if m_code:
        course_code = m_code.group(1).strip()

    course_name = ""
    m_name = re.search(r"Course\s+Name\s*:\s*([^\r\n]+)", full_text, re.IGNORECASE)
    if m_name:
        course_name = m_name.group(1).strip()

    scheme_printed = ""
    m_scheme = re.search(
        r"Examination[^\r\n]*?\(([^)\r\n]+?)(?:\s+Scheme)?\)",
        full_text,
        re.IGNORECASE,
    )
    if m_scheme:
        scheme_printed = m_scheme.group(1).strip()
    else:
        # Check truncated open-paren scheme like "(20rg" or "(2019"
        m_trunc = re.search(r"Examination[^\r\n]*?\(([^\s)\r\n]+)", full_text, re.IGNORECASE)
        if m_trunc:
            scheme_printed = m_trunc.group(1).strip()

    max_marks: Optional[int] = None
    m_max = re.search(r"Max\.?\s*Marks\s*:\s*(\d+)", full_text, re.IGNORECASE)
    if m_max:
        max_marks = int(m_max.group(1))

    return {
        "course_code": course_code,
        "course_name": course_name,
        "scheme_printed": scheme_printed,
        "max_marks": max_marks,
    }


def _parse_questions_from_text(
    full_text: str,
    *,
    course_code: str,
    paper_label: str,
    exam_month: str,
    exam_year: str,
    scheme_printed: str,
    module_rule: Dict[str, Dict[str, int]],
) -> List[Dict[str, Any]]:
    """Parse Part A (1..10) and Part B (11..20 with subparts) deterministically."""
    items: List[Dict[str, Any]] = []

    # Strip page footers/headers like "Page 1 of 2"
    cleaned_lines: List[str] = []
    for raw in full_text.splitlines():
        s = raw.strip()
        if not s:
            continue
        if re.match(r"^Page\s+\d+\s+of\s+\d+$", s, re.IGNORECASE):
            continue
        cleaned_lines.append(s)

    text_norm = "\n".join(cleaned_lines)
    m_part_a = re.search(r"\bPART\s+A\b", text_norm, re.IGNORECASE)
    m_part_b = re.search(r"\bPART\s+B\b", text_norm, re.IGNORECASE)

    part_a_text = ""
    part_b_text = ""
    if m_part_a and m_part_b and m_part_b.start() > m_part_a.start():
        part_a_text = text_norm[m_part_a.end() : m_part_b.start()]
        part_b_text = text_norm[m_part_b.end() :]
    elif m_part_a:
        part_a_text = text_norm[m_part_a.end() :]

    def _add_item(part: str, q_no: str, subpart: str, marks: Optional[int], q_text: str) -> None:
        text_clean = re.sub(r"\s+", " ", q_text).strip()
        has_fig = (
            "[FIGURE]" in text_clean.upper()
            or bool(re.search(r"\b(?:following\s+(?:tree|graph|figure|diagram)|figure\s+below)\b", text_clean, re.IGNORECASE))
        )
        if has_fig and "[FIGURE]" not in text_clean.upper():
            text_clean = f"{text_clean} [FIGURE]"
        mod_str, mod_src = _resolve_module(part, q_no, module_rule)
        items.append({
            "course_code": course_code,
            "paper_label": paper_label,
            "exam_month": exam_month,
            "exam_year": exam_year,
            "scheme_printed": scheme_printed,
            "part": part,
            "question_no": q_no,
            "subpart": subpart,
            "marks": "" if marks is None else str(marks),
            "question_text": text_clean,
            "has_figure": "true" if has_fig else "false",
            "module": mod_str,
            "module_source": mod_src,
        })

    # Parse Part A lines: "<1..10> <text> (<marks>)"
    if part_a_text:
        a_lines = [
            ln for ln in part_a_text.splitlines()
            if not re.match(r"^(?:Answer\s+all|Marks$)", ln, re.IGNORECASE)
        ]
        a_joined = "\n".join(a_lines)
        q_matches = list(re.finditer(r"(?m)^(\d{1,2})\s+(.+?)(?=\n\d{1,2}\s+|\Z)", a_joined, re.DOTALL))
        for m in q_matches:
            q_no = m.group(1)
            body = m.group(2).strip()
            m_mk = re.search(r"\((\d+)\)\s*$", body)
            marks = int(m_mk.group(1)) if m_mk else None
            if m_mk:
                body = body[: m_mk.start()].strip()
            _add_item("A", q_no, "", marks, body)

    # Parse Part B: "<11..20> a) ... (<marks>)" and "b) ... (<marks>)"
    if part_b_text:
        b_lines = [
            ln for ln in part_b_text.splitlines()
            if not re.match(r"^(?:Answer\s+any|Module\s+\d+|\*+)$", ln, re.IGNORECASE)
        ]
        b_joined = "\n".join(b_lines)
        b_blocks = list(re.finditer(r"(?m)^(\d{2})\s*([a-d]\).+?)(?=\n\d{2}\s*[a-d]\)|\Z)", b_joined, re.DOTALL))
        for blk in b_blocks:
            q_no = blk.group(1)
            blk_body = blk.group(2).strip()
            sub_matches = list(re.finditer(r"(?m)^([a-d])\)\s*(.+?)(?=\n[a-d]\)\s*|\Z)", blk_body, re.DOTALL))
            for sm in sub_matches:
                sub = sm.group(1).lower()
                s_body = sm.group(2).strip()
                m_mk = re.search(r"\((\d+)\)\s*$", s_body)
                marks = int(m_mk.group(1)) if m_mk else None
                if m_mk:
                    s_body = s_body[: m_mk.start()].strip()
                _add_item("B", q_no, sub, marks, s_body)

    return items


def parse_pdf_paper(
    pdf_path: Path,
    *,
    expected_course_code: str = "CST201",
    include_schemes: Set[str] | None = None,
    module_rule: Optional[Dict[str, Dict[str, int]]] = None,
) -> Dict[str, Any]:
    """Parse and strictly validate one KTU PYQ PDF."""
    schemes = include_schemes or {"2019"}
    rule = module_rule or DEFAULT_KTU_2019_MODULE_RULE

    reader = PdfReader(str(pdf_path))
    page_texts = [pg.extract_text() or "" for pg in reader.pages]
    full_text = "\n".join(page_texts).strip()
    paper_label, exam_month, exam_year = _derive_paper_label(pdf_path.name, full_text)

    if not full_text:
        return {
            "status": "FAIL",
            "reason": "SCANNED_PDF_NO_EXTRACTABLE_TEXT",
            "details": f"0 extractable characters across {len(reader.pages)} pages.",
            "course_code": expected_course_code,
            "paper_label": paper_label,
            "file_name": pdf_path.name,
            "items": [],
        }

    hdr = _extract_header_fields(full_text)
    reasons: List[str] = []

    if hdr["course_code"].upper() != expected_course_code.upper():
        reasons.append(f"COURSE_CODE_MISMATCH (printed={hdr['course_code']!r}, expected={expected_course_code!r})")

    if hdr["scheme_printed"] not in schemes:
        reasons.append(f"SCHEME_NOT_2019 (printed={hdr['scheme_printed']!r})")

    items = _parse_questions_from_text(
        full_text,
        course_code=hdr["course_code"] or expected_course_code,
        paper_label=paper_label,
        exam_month=exam_month,
        exam_year=exam_year,
        scheme_printed=hdr["scheme_printed"],
        module_rule=rule,
    )

    part_a_items = [it for it in items if it["part"] == "A"]
    part_b_items = [it for it in items if it["part"] == "B"]
    part_a_qnos = {it["question_no"] for it in part_a_items}
    part_b_qnos = {it["question_no"] for it in part_b_items}

    if len(part_a_qnos) != 10:
        reasons.append(f"PART_A_COUNT_MISMATCH (got={len(part_a_qnos)}, expected=10)")
    if len(part_b_qnos) != 10:
        reasons.append(f"PART_B_COUNT_MISMATCH (got={len(part_b_qnos)}, expected=10)")

    missing_marks = [
        f"{it['part']} Q{it['question_no']}{it['subpart']}"
        for it in items
        if not it["marks"].isdigit()
    ]
    if missing_marks:
        reasons.append(f"MISSING_MARKS ({', '.join(missing_marks[:5])})")

    part_a_sum = sum(int(it["marks"]) for it in part_a_items if it["marks"].isdigit())
    part_b_by_q: Dict[str, int] = {}
    for it in part_b_items:
        if it["marks"].isdigit():
            part_b_by_q[it["question_no"]] = part_b_by_q.get(it["question_no"], 0) + int(it["marks"])

    bad_b_qs = [f"Q{q}={s}" for q, s in sorted(part_b_by_q.items()) if s != 14]
    if part_a_sum != 30:
        reasons.append(f"PART_A_MARKS_SUM_MISMATCH (got={part_a_sum}, expected=30)")
    if bad_b_qs:
        reasons.append(f"PART_B_QUESTION_MARKS_NOT_14 ({', '.join(bad_b_qs[:5])})")

    max_m = hdr["max_marks"]
    if max_m is not None and max_m != 100:
        reasons.append(f"MAX_MARKS_NOT_100 (printed={max_m})")

    if reasons:
        return {
            "status": "FAIL",
            "reason": "; ".join(reasons),
            "details": f"pages={len(reader.pages)}, chars={len(full_text)}, parsed_items={len(items)}",
            "course_code": hdr["course_code"] or expected_course_code,
            "paper_label": paper_label,
            "file_name": pdf_path.name,
            "items": [],
        }

    return {
        "status": "PASS",
        "reason": "",
        "details": f"pages={len(reader.pages)}, chars={len(full_text)}, items={len(items)}",
        "course_code": hdr["course_code"],
        "paper_label": paper_label,
        "file_name": pdf_path.name,
        "items": items,
    }


def run_parse_pyq_pdfs(
    pdf_dir: Path = DEFAULT_PDF_DIR,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    *,
    expected_course_code: str = "CST201",
    include_schemes: Optional[Set[str]] = None,
    module_rule_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Parse and validate all *.pdf files in pdf_dir."""
    schemes = include_schemes or {"2019"}
    rule = load_module_rule(module_rule_path)
    pdf_files = sorted(pdf_dir.glob("*.pdf"))

    passed_items: List[Dict[str, Any]] = []
    needs_manual: List[Dict[str, Any]] = []
    review_rows: List[Dict[str, Any]] = []

    passed_count = 0
    failed_count = 0

    for pdf_path in pdf_files:
        res = parse_pdf_paper(
            pdf_path,
            expected_course_code=expected_course_code,
            include_schemes=schemes,
            module_rule=rule,
        )
        review_rows.append({
            "course_code": res["course_code"],
            "paper_label": res["paper_label"],
            "file_name": res["file_name"],
            "status": res["status"],
            "reason": res["reason"],
            "details": res["details"],
        })
        if res["status"] == "PASS":
            passed_count += 1
            passed_items.extend(res["items"])
        else:
            failed_count += 1
            needs_manual.append({
                "course_code": res["course_code"],
                "paper_label": res["paper_label"],
                "file_name": res["file_name"],
                "reason": res["reason"],
                "details": res["details"],
            })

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
        "marks",
        "question_text",
        "has_figure",
        "module",
        "module_source",
    ]
    with (output_dir / "pyq_items_draft.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=draft_fields)
        w.writeheader()
        w.writerows(passed_items)

    manual_fields = ["course_code", "paper_label", "file_name", "reason", "details"]
    with (output_dir / "needs_manual.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=manual_fields)
        w.writeheader()
        w.writerows(needs_manual)

    rev_fields = ["course_code", "paper_label", "file_name", "status", "reason", "details"]
    with (output_dir / "pyq_review.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rev_fields)
        w.writeheader()
        w.writerows(review_rows)

    return {
        "pdfs_found": len(pdf_files),
        "passed": passed_count,
        "failed": failed_count,
        "draft_items": len(passed_items),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse and validate KTU PYQ PDFs.")
    parser.add_argument("--pdf-dir", type=Path, default=DEFAULT_PDF_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--course-code", default="CST201")
    parser.add_argument("--include-scheme", action="append", default=[])
    parser.add_argument("--module-rule", type=Path, default=None)
    args = parser.parse_args()

    schemes = {"2019"} | {s.strip() for s in args.include_scheme if s.strip()}
    res = run_parse_pyq_pdfs(
        pdf_dir=args.pdf_dir,
        output_dir=args.output_dir,
        expected_course_code=args.course_code,
        include_schemes=schemes,
        module_rule_path=args.module_rule,
    )
    print(f"Parsed PYQ PDFs into {args.output_dir}: {res}")


if __name__ == "__main__":
    main()
