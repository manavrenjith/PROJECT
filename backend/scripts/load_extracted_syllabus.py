"""Parse human-verified KTU 2019 syllabus extracts into reviewable CSVs.

Usage:
    cd backend
    python -m scripts.load_extracted_syllabus
"""

from __future__ import annotations

import argparse
import csv
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_INPUT_DIR = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "_extracted"
DEFAULT_OUTPUT_DIR = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "_parsed"

_ROMAN_MAP = {
    "I": 1,
    "II": 2,
    "III": 3,
    "IV": 4,
    "V": 5,
    "VI": 6,
}

_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "into",
    "is", "it", "of", "on", "or", "the", "to", "using", "with", "basics", "overview",
    "introduction", "implementation", "various", "simple", "algorithm", "algorithms",
}


def parse_module_no(raw: str) -> int:
    """Parse Arabic or Roman module number into int."""
    token = (raw or "").strip().upper()
    if token.isdigit():
        return int(token)
    if token in _ROMAN_MAP:
        return _ROMAN_MAP[token]
    raise ValueError(f"Invalid module number: {raw!r}")


def clean_title(raw: str) -> str:
    """Remove trailing punctuation/whitespace from a module title."""
    return re.sub(r"[\s:;,\.\-]+$", "", (raw or "").strip())


def parse_nullable_int(raw: str) -> Optional[int]:
    val = (raw or "").strip()
    if not val or val.upper() in {"UNCLEAR", "NA", "N/A", "NONE", "-"}:
        return None
    if val.isdigit():
        return int(val)
    return None


def split_lecture_topic_and_part(raw_topic: str) -> Tuple[str, str]:
    """Extract '(Lecture N)' / '(LectureN)' suffix into part, and clean trailing commas."""
    text = (raw_topic or "").strip()
    part = ""
    match = re.search(r"\(\s*Lecture\s*(\d+)\s*\)\s*[.,;]*\s*$", text, re.IGNORECASE)
    if match:
        part = f"Lecture {match.group(1)}"
        text = text[: match.start()].strip()
    text = re.sub(r"[\s,]+$", "", text).strip()
    return text, part


def _substantive_words(text: str) -> Set[str]:
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {t for t in tokens if len(t) >= 3 and t not in _STOP_WORDS}


def parse_syllabus_file(path: Path) -> Dict[str, Any]:
    """Parse a single pipe-separated syllabus extract file."""
    lines = [line.rstrip("\r\n") for line in path.read_text(encoding="utf-8").splitlines()]
    non_empty = [ln.strip() for ln in lines if ln.strip()]
    if not non_empty:
        raise ValueError(f"Empty syllabus file: {path}")

    # 1. Course header: code | name | category | L-T-P | credits | semester | pages
    header_parts = [p.strip() for p in non_empty[0].split("|")]
    if len(header_parts) < 7:
        raise ValueError(f"Invalid course header in {path}: {non_empty[0]!r}")
    course_code = header_parts[0].upper()
    course = {
        "course_code": course_code,
        "name": header_parts[1],
        "category": header_parts[2],
        "ltp": header_parts[3],
        "credits": header_parts[4],
        "semester": header_parts[5],
        "pages": header_parts[6],
    }

    modules: List[Dict[str, Any]] = []
    lectures: List[Dict[str, Any]] = []
    outcomes: List[Dict[str, Any]] = []
    books: List[Dict[str, Any]] = []
    notes_lines: List[str] = []

    section: Optional[str] = None
    module_headers: List[str] = []
    outcomes_page = ""
    books_page = ""

    for ln in non_empty[1:]:
        upper_ln = ln.upper()

        if upper_ln.startswith("MODULE NO | MODULE TITLE"):
            section = "MODULES"
            module_headers = [h.strip().upper() for h in ln.split("|")]
            continue
        if upper_ln.startswith("COURSE OUTCOMES"):
            section = "OUTCOMES"
            parts = [p.strip() for p in ln.split("|")]
            outcomes_page = parts[1].replace("PAGE", "").strip() if len(parts) > 1 else ""
            continue
        if upper_ln.startswith("TEXT BOOKS"):
            section = "TEXT_BOOKS"
            parts = [p.strip() for p in ln.split("|")]
            books_page = parts[1].replace("PAGE", "").strip() if len(parts) > 1 else ""
            continue
        if upper_ln.startswith("REFERENCE BOOKS"):
            section = "REFERENCE_BOOKS"
            parts = [p.strip() for p in ln.split("|")]
            books_page = parts[1].replace("PAGE", "").strip() if len(parts) > 1 else ""
            continue
        if upper_ln.startswith("TEACHING PLAN") or (
            "| TEACHING PLAN |" in upper_ln
        ):
            section = "TEACHING_PLAN_HEADER"
            continue
        if upper_ln.startswith("MODULE NO | LECTURE NO"):
            section = "LECTURES"
            continue
        if upper_ln == "NOTES":
            section = "NOTES"
            continue
        if upper_ln == "CHECK":
            section = "CHECK"
            continue

        if section == "MODULES":
            parts = [p.strip() for p in ln.split("|")]
            row_map = dict(zip(module_headers, parts))
            mod_no = parse_module_no(row_map.get("MODULE NO", parts[0]))
            title = clean_title(row_map.get("MODULE TITLE", ""))
            syl_hrs = parse_nullable_int(row_map.get("HOURS", ""))
            tp_hrs = parse_nullable_int(row_map.get("TEACHING_PLAN_HOURS", ""))
            topics_raw = row_map.get("TOPICS", "")
            topics_list = [t.strip() for t in topics_raw.split(";") if t.strip()]
            modules.append({
                "course_code": course_code,
                "module_no": mod_no,
                "title": title,
                "syllabus_hours": "" if syl_hrs is None else syl_hrs,
                "teaching_plan_hours": "" if tp_hrs is None else tp_hrs,
                "topics_split": " ; ".join(topics_list),
                "page": row_map.get("PAGE", ""),
                "title_provisional": "false",
            })
        elif section == "OUTCOMES":
            parts = [p.strip() for p in ln.split("|")]
            co_code = parts[0]
            desc = parts[1] if len(parts) > 1 else ""
            cog = ""
            m_cog = re.search(r"\(Cognitive Knowledge Level:\s*([^)]+)\)", desc, re.IGNORECASE)
            if m_cog:
                cog = m_cog.group(1).strip()
            outcomes.append({
                "course_code": course_code,
                "co_code": co_code,
                "description": desc,
                "cognitive_level": cog,
                "page": outcomes_page,
            })
        elif section in {"TEXT_BOOKS", "REFERENCE_BOOKS"}:
            m_book = re.match(r"^(\d+)\.\s*(.+)$", ln)
            entry_no = m_book.group(1) if m_book else ""
            citation = m_book.group(2).strip() if m_book else ln
            books.append({
                "course_code": course_code,
                "book_type": "TEXT_BOOK" if section == "TEXT_BOOKS" else "REFERENCE_BOOK",
                "entry_no": entry_no,
                "citation": citation,
                "page": books_page,
            })
        elif section == "LECTURES":
            parts = [p.strip() for p in ln.split("|")]
            if len(parts) < 4:
                continue
            mod_no = parse_module_no(parts[0])
            lecture_id = str(parts[1]).strip()
            clean_topic, part = split_lecture_topic_and_part(parts[2])
            hrs_val = parse_nullable_int(parts[3])
            lectures.append({
                "course_code": course_code,
                "lecture_id": lecture_id,
                "module_no": mod_no,
                "topic": clean_topic,
                "part": part,
                "hours": 0 if hrs_val is None else hrs_val,
                "page": parts[4] if len(parts) > 4 else "",
            })
        elif section == "NOTES":
            notes_lines.append(ln)

    # Detect provisional module titles from NOTES
    provisional_mods: Set[int] = set()
    for note in notes_lines:
        m_prov = re.search(r"\bModule\s+([0-9]+|[IVX]+)\b.*used as the title", note, re.IGNORECASE)
        if m_prov:
            provisional_mods.add(parse_module_no(m_prov.group(1)))

    for mod in modules:
        if mod["module_no"] in provisional_mods:
            mod["title_provisional"] = "true"

    # Build review.csv flags (never silently fix)
    reviews: List[Dict[str, Any]] = []
    hours_by_mod: Dict[int, int] = defaultdict(int)
    for lec in lectures:
        hours_by_mod[int(lec["module_no"])] += int(lec["hours"])

    for mod in modules:
        m_no = int(mod["module_no"])
        tp_hrs = mod["teaching_plan_hours"]
        actual_hrs = hours_by_mod.get(m_no, 0)
        if tp_hrs != "" and int(tp_hrs) != actual_hrs:
            reviews.append({
                "course_code": course_code,
                "severity": "ERROR",
                "check_name": "MODULE_HOURS_MISMATCH",
                "module_no": m_no,
                "lecture_id": "",
                "message": f"Module {m_no} lecture hours sum ({actual_hrs}) != teaching_plan_hours ({tp_hrs}).",
            })
        if mod["title_provisional"] == "true":
            reviews.append({
                "course_code": course_code,
                "severity": "WARNING",
                "check_name": "PROVISIONAL_MODULE_TITLE",
                "module_no": m_no,
                "lecture_id": "",
                "message": f"Module {m_no} title '{mod['title']}' is provisional (multiple subheadings in syllabus).",
            })

    total_hours = sum(int(lec["hours"]) for lec in lectures)
    if total_hours != 45:
        reviews.append({
            "course_code": course_code,
            "severity": "ERROR",
            "check_name": "COURSE_TOTAL_HOURS_NOT_45",
            "module_no": "",
            "lecture_id": "",
            "message": f"Course total lecture hours is {total_hours}, expected 45.",
        })

    # Identical lecture text inside a course (comparing cleaned topic + part)
    seen_texts: Dict[Tuple[str, str], str] = {}
    for lec in lectures:
        sig = (lec["topic"].lower(), lec["part"].lower())
        if sig in seen_texts:
            reviews.append({
                "course_code": course_code,
                "severity": "WARNING",
                "check_name": "IDENTICAL_LECTURE_TEXT",
                "module_no": lec["module_no"],
                "lecture_id": lec["lecture_id"],
                "message": (
                    f"Lecture {lec['lecture_id']} has identical wording to lecture {seen_texts[sig]}: "
                    f"'{lec['topic']}'"
                ),
            })
        else:
            seen_texts[sig] = lec["lecture_id"]

    # Lecture topics sharing no substantive words with module topics
    mod_words_map = {
        int(m["module_no"]): _substantive_words(f"{m['title']} {m['topics_split']}")
        for m in modules
    }
    for lec in lectures:
        m_no = int(lec["module_no"])
        lec_words = _substantive_words(lec["topic"])
        mod_words = mod_words_map.get(m_no, set())
        if lec_words and mod_words and not (lec_words & mod_words):
            reviews.append({
                "course_code": course_code,
                "severity": "WARNING",
                "check_name": "LECTURE_MODULE_WORD_MISMATCH",
                "module_no": m_no,
                "lecture_id": lec["lecture_id"],
                "message": f"Lecture {lec['lecture_id']} ('{lec['topic']}') shares no substantive words with Module {m_no} topics.",
            })

    return {
        "course": course,
        "modules": modules,
        "lectures": lectures,
        "outcomes": outcomes,
        "books": books,
        "reviews": reviews,
    }


def _write_csv(path: Path, fieldnames: List[str], rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def run_parse(input_dir: Path, output_dir: Path) -> Dict[str, int]:
    """Parse all *.txt files in input_dir and write normalized CSVs to output_dir."""
    txt_files = sorted(input_dir.glob("*.txt"))
    if not txt_files:
        raise FileNotFoundError(f"No .txt syllabus extracts found in {input_dir}")

    all_courses: List[Dict[str, Any]] = []
    all_modules: List[Dict[str, Any]] = []
    all_lectures: List[Dict[str, Any]] = []
    all_outcomes: List[Dict[str, Any]] = []
    all_books: List[Dict[str, Any]] = []
    all_reviews: List[Dict[str, Any]] = []

    for txt_path in txt_files:
        parsed = parse_syllabus_file(txt_path)
        all_courses.append(parsed["course"])
        all_modules.extend(parsed["modules"])
        all_lectures.extend(parsed["lectures"])
        all_outcomes.extend(parsed["outcomes"])
        all_books.extend(parsed["books"])
        all_reviews.extend(parsed["reviews"])

    _write_csv(
        output_dir / "courses.csv",
        ["course_code", "name", "category", "ltp", "credits", "semester", "pages"],
        all_courses,
    )
    _write_csv(
        output_dir / "modules.csv",
        [
            "course_code",
            "module_no",
            "title",
            "syllabus_hours",
            "teaching_plan_hours",
            "topics_split",
            "page",
            "title_provisional",
        ],
        all_modules,
    )
    _write_csv(
        output_dir / "lectures.csv",
        ["course_code", "lecture_id", "module_no", "topic", "part", "hours", "page"],
        all_lectures,
    )
    _write_csv(
        output_dir / "outcomes.csv",
        ["course_code", "co_code", "description", "cognitive_level", "page"],
        all_outcomes,
    )
    _write_csv(
        output_dir / "books.csv",
        ["course_code", "book_type", "entry_no", "citation", "page"],
        all_books,
    )
    _write_csv(
        output_dir / "review.csv",
        ["course_code", "severity", "check_name", "module_no", "lecture_id", "message"],
        all_reviews,
    )

    return {
        "courses": len(all_courses),
        "modules": len(all_modules),
        "lectures": len(all_lectures),
        "outcomes": len(all_outcomes),
        "books": len(all_books),
        "reviews": len(all_reviews),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse extracted KTU syllabus files into CSVs.")
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    counts = run_parse(args.input_dir, args.output_dir)
    print(f"Parsed syllabus extracts into {args.output_dir}: {counts}")


if __name__ == "__main__":
    main()
