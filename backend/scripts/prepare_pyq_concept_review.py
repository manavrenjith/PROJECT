"""Prepare human review sheet from pyq_concept_suggestions.csv.

Includes ALL medium and low confidence rows plus a deterministic random sample
of up to 30 high-confidence rows.

Usage:
    cd backend
    python -m scripts.prepare_pyq_concept_review
"""

from __future__ import annotations

import argparse
import csv
import random
from pathlib import Path
from typing import Dict, List

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_SUGGESTIONS = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "_parsed" / "pyq_concept_suggestions.csv"
DEFAULT_REVIEW_SHEET = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "_parsed" / "pyq_concept_review_sheet.csv"


def prepare_review_sheet(
    suggestions_csv: Path = DEFAULT_SUGGESTIONS,
    output_csv: Path = DEFAULT_REVIEW_SHEET,
    *,
    high_sample_size: int = 30,
    seed: int = 42,
) -> Dict[str, int]:
    if not suggestions_csv.exists():
        raise FileNotFoundError(f"Suggestions CSV not found: {suggestions_csv}")

    with suggestions_csv.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))

    med_low = [r for r in rows if (r.get("confidence") or "").lower() in {"medium", "low"}]
    cross_rows = [
        r for r in rows
        if (r.get("cross_module_candidate") or "").strip()
        and (r.get("confidence") or "").lower() == "high"
    ]
    high_rows = [
        r for r in rows
        if (r.get("confidence") or "").lower() == "high"
        and not (r.get("cross_module_candidate") or "").strip()
    ]

    rng = random.Random(seed)
    sampled_high = (
        rng.sample(high_rows, min(high_sample_size, len(high_rows)))
        if high_rows
        else []
    )

    selected = med_low + cross_rows + sampled_high
    out_fields = list(rows[0].keys()) if rows else [
        "pyq_item_id", "course_code", "exam_year", "paper_code", "module",
        "question_no", "question_text", "suggested_concept_id",
        "suggested_concept_key", "suggested_concept_topic", "score", "confidence", "reason",
        "cross_module_candidate",
    ]
    for extra in ("human_decision", "human_concept_key", "reviewer_notes"):
        if extra not in out_fields:
            out_fields.append(extra)

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=out_fields)
        w.writeheader()
        for r in selected:
            row_out = dict(r)
            row_out.setdefault("human_decision", "")
            row_out.setdefault("human_concept_key", "")
            row_out.setdefault("reviewer_notes", "")
            w.writerow(row_out)

    return {
        "total_suggestions": len(rows),
        "medium_low_included": len(med_low),
        "cross_module_high_included": len(cross_rows),
        "high_sampled": len(sampled_high),
        "review_sheet_rows": len(selected),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare PYQ concept review sheet.")
    parser.add_argument("--suggestions", type=Path, default=DEFAULT_SUGGESTIONS)
    parser.add_argument("--output", type=Path, default=DEFAULT_REVIEW_SHEET)
    parser.add_argument("--high-sample", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    res = prepare_review_sheet(
        args.suggestions,
        args.output,
        high_sample_size=args.high_sample,
        seed=args.seed,
    )
    print(f"Prepared review sheet at {args.output}: {res}")


if __name__ == "__main__":
    main()
