"""Deterministically propose concept groups from parsed syllabus lectures.

Usage:
    cd backend
    python -m scripts.propose_concept_groups
"""

from __future__ import annotations

import argparse
import csv
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_PARSED_DIR = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "_parsed"

_SLUG_STOP = {
    "a", "an", "and", "of", "the", "in", "on", "for", "to", "with", "using", "by",
    "from", "basic", "basics", "overview", "introduction", "implementation", "various",
}


@dataclass
class LectureUnit:
    """One lecture or merged consecutive '(Lecture N)' parts."""

    lecture_ids: List[str]
    topic: str


def _slugify(text: str, max_len: int = 48) -> str:
    tokens = [
        t for t in re.findall(r"[a-z0-9]+", (text or "").lower())
        if t not in _SLUG_STOP
    ]
    if not tokens:
        tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    slug = "_".join(tokens)[:max_len].strip("_")
    return slug or "concept"


def merge_lecture_parts(lectures: List[Dict[str, str]]) -> List[LectureUnit]:
    """Merge consecutive '(Lecture N)' parts sharing the same cleaned topic."""
    units: List[LectureUnit] = []
    for lec in lectures:
        lid = str(lec["lecture_id"]).strip()
        topic = str(lec["topic"]).strip()
        part = str(lec.get("part", "")).strip()

        if (
            units
            and part
            and units[-1].topic.lower() == topic.lower()
        ):
            units[-1].lecture_ids.append(lid)
        else:
            units.append(LectureUnit(lecture_ids=[lid], topic=topic))
    return units


def group_units_evenly(units: List[LectureUnit], target_groups: int = 3) -> List[List[LectureUnit]]:
    """Partition consecutive LectureUnits into 2..4 balanced groups."""
    if not units:
        return []
    clamped_target = max(2, min(4, target_groups))
    n_groups = min(clamped_target, len(units))
    if n_groups <= 1:
        return [units]

    groups: List[List[LectureUnit]] = []
    base, rem = divmod(len(units), n_groups)
    idx = 0
    for g in range(n_groups):
        size = base + (1 if g < rem else 0)
        groups.append(units[idx : idx + size])
        idx += size
    return groups


def build_deterministic_concept_name(units: List[LectureUnit], max_len: int = 120) -> str:
    """Build a descriptive <= 120-char concept name from a group's lecture topics."""
    phrases: List[str] = []
    seen_norm: set[str] = set()

    for unit in units:
        # Split compound lecture topics on commas/semicolons while preserving parentheticals
        raw = re.sub(r"\s+", " ", unit.topic).strip().rstrip(".,;:")
        # Strip noisy boilerplate prefixes
        raw = re.sub(
            r"^(?:Introduction to|Implementation of|Basic|Basics of|Overview of)\s+",
            "",
            raw,
            flags=re.IGNORECASE,
        ).strip()
        # Split on comma or colon-space when it separates distinct subtopics
        parts = [p.strip().rstrip(".,;:") for p in re.split(r"\s*;\s*|,\s*", raw) if p.strip()]
        for p in parts:
            norm = re.sub(r"[^a-z0-9]+", " ", p.lower()).strip()
            if not norm or norm in seen_norm:
                continue
            seen_norm.add(norm)
            phrases.append(p)

    if not phrases:
        return units[0].topic[:max_len]

    # Join phrases up to max_len, keeping as many key terms as fit cleanly
    selected: List[str] = []
    for p in phrases:
        candidate = ", ".join(selected + [p])
        if len(candidate) <= max_len:
            selected.append(p)
        elif not selected:
            selected.append(p[: max_len - 3].rstrip() + "...")
            break
        else:
            break

    if len(selected) >= 2:
        joined = ", ".join(selected[:-1]) + " and " + selected[-1]
        if len(joined) <= max_len:
            return joined
    return ", ".join(selected)


def propose_groups(
    parsed_dir: Path,
    output_path: Optional[Path] = None,
    target_groups: int = 3,
) -> List[Dict[str, str]]:
    """Read lectures.csv and write concept_groups_draft.csv."""
    lectures_path = parsed_dir / "lectures.csv"
    if not lectures_path.exists():
        raise FileNotFoundError(f"lectures.csv not found at {lectures_path}")

    with lectures_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))

    by_course_mod: Dict[Tuple[str, int], List[Dict[str, str]]] = defaultdict(list)
    for row in rows:
        by_course_mod[(row["course_code"].strip().upper(), int(row["module_no"]))].append(row)

    draft_rows: List[Dict[str, str]] = []
    used_keys: Dict[str, set[str]] = defaultdict(set)

    for (course_code, module_no) in sorted(by_course_mod.keys()):
        units = merge_lecture_parts(by_course_mod[(course_code, module_no)])
        groups = group_units_evenly(units, target_groups=target_groups)

        for g_idx, grp in enumerate(groups, start=1):
            lec_ids = [lid for u in grp for lid in u.lecture_ids]
            name = build_deterministic_concept_name(grp, max_len=120)
            base_slug = _slugify(name, max_len=40)
            candidate_key = f"{course_code.lower()}.m{module_no}.{base_slug}"
            if candidate_key in used_keys[course_code]:
                candidate_key = f"{candidate_key}_{g_idx}"
            used_keys[course_code].add(candidate_key)

            draft_rows.append({
                "course_code": course_code,
                "concept_key": candidate_key,
                "concept_name": name,
                "module_no": str(module_no),
                "lecture_ids": ",".join(lec_ids),
                "status": "proposed",
            })

    out_file = output_path or (parsed_dir / "concept_groups_draft.csv")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    with out_file.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "course_code",
                "concept_key",
                "concept_name",
                "module_no",
                "lecture_ids",
                "status",
            ],
        )
        writer.writeheader()
        writer.writerows(draft_rows)

    return draft_rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Propose deterministic concept groups from lectures.csv.")
    parser.add_argument("--parsed-dir", type=Path, default=DEFAULT_PARSED_DIR)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--target-groups", type=int, default=3, help="Target groups per module (2-4, default 3)")
    args = parser.parse_args()

    rows = propose_groups(args.parsed_dir, args.output, target_groups=args.target_groups)
    counts: Dict[str, int] = defaultdict(int)
    for r in rows:
        counts[r["course_code"]] += 1
    print(f"Wrote {len(rows)} proposed concept groups: {dict(counts)}")


if __name__ == "__main__":
    main()
