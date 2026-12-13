"""Prepare an easy-to-fill human review sheet from pyq_concept_suggestions.csv.

Includes ALL medium, low, and cross-module-candidate rows plus a random sample
of up to 30 remaining high-confidence rows. Each row lists that module's concepts
as numbered options (1, 2, 3...) so the reviewer only fills `reviewer_choice`
with 'ok', a number (1..N), or '0' (none of these).

Usage:
    cd backend
    python -m scripts.prepare_pyq_concept_review --subject CST201
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import random
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.models.concept import Concept  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.services.concepts import normalize_module_label  # noqa: E402

_REPO_ROOT = _BACKEND_DIR.parent
DEFAULT_SUGGESTIONS = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "_parsed" / "pyq_concept_suggestions.csv"
DEFAULT_REVIEW_SHEET = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "_parsed" / "pyq_concept_review_sheet.csv"


def format_module_options(concepts: List[Tuple[str, str]]) -> str:
    """Format [(canonical_key, topic), ...] as '1: key (topic) | 2: ...'."""
    return " | ".join(f"{i}: {key} ({topic})" for i, (key, topic) in enumerate(concepts, start=1))


async def _load_module_options_from_db(
    subject_code: str,
    db: Optional[AsyncSession] = None,
) -> Dict[str, str]:
    code_norm = subject_code.strip().upper()

    async def _run(session: AsyncSession) -> Dict[str, str]:
        subj = (
            await session.execute(select(Subject).where(Subject.code == code_norm))
        ).scalar_one_or_none()
        if subj is None:
            return {}
        concepts = (
            await session.execute(
                select(Concept)
                .where(Concept.subject_id == subj.id)
                .order_by(Concept.module.asc(), Concept.canonical_key.asc())
            )
        ).scalars().all()
        by_mod: Dict[str, List[Tuple[str, str]]] = {}
        for c in concepts:
            m_label = normalize_module_label(c.module) or ""
            by_mod.setdefault(m_label, []).append((c.canonical_key, c.topic))
        return {m: format_module_options(pairs) for m, pairs in by_mod.items()}

    if db is not None:
        return await _run(db)
    async with async_session_factory() as session:
        return await _run(session)


def prepare_review_sheet(
    suggestions_csv: Path = DEFAULT_SUGGESTIONS,
    output_csv: Path = DEFAULT_REVIEW_SHEET,
    *,
    high_sample_size: int = 30,
    seed: int = 42,
    module_options: Optional[Dict[str, str]] = None,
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
    mod_opts = module_options or {}

    out_fields = [
        "pyq_item_id",
        "paper_code",
        "module",
        "question_no",
        "question_text",
        "suggested_concept_id",
        "suggested_concept_key",
        "suggested_concept_topic",
        "confidence",
        "score",
        "cross_module_candidate",
        "module_concepts_numbered",
        "reviewer_choice",
        "reviewer_notes",
    ]

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=out_fields)
        w.writeheader()
        for r in selected:
            mod = normalize_module_label(r.get("module")) or (r.get("module") or "")
            w.writerow({
                "pyq_item_id": r.get("pyq_item_id", ""),
                "paper_code": r.get("paper_code", ""),
                "module": mod,
                "question_no": r.get("question_no", ""),
                "question_text": r.get("question_text", ""),
                "suggested_concept_id": r.get("suggested_concept_id", ""),
                "suggested_concept_key": r.get("suggested_concept_key", ""),
                "suggested_concept_topic": r.get("suggested_concept_topic", ""),
                "confidence": r.get("confidence", ""),
                "score": r.get("score", ""),
                "cross_module_candidate": r.get("cross_module_candidate", ""),
                "module_concepts_numbered": mod_opts.get(mod, ""),
                "reviewer_choice": "",
                "reviewer_notes": "",
            })

    return {
        "total_suggestions": len(rows),
        "medium_low_included": len(med_low),
        "cross_module_high_included": len(cross_rows),
        "high_sampled": len(sampled_high),
        "review_sheet_rows": len(selected),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare numbered-option PYQ concept review sheet.")
    parser.add_argument("--subject", default="CST201")
    parser.add_argument("--suggestions", type=Path, default=DEFAULT_SUGGESTIONS)
    parser.add_argument("--output", type=Path, default=DEFAULT_REVIEW_SHEET)
    parser.add_argument("--high-sample", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    mod_opts = asyncio.run(_load_module_options_from_db(args.subject))
    res = prepare_review_sheet(
        args.suggestions,
        args.output,
        high_sample_size=args.high_sample,
        seed=args.seed,
        module_options=mod_opts,
    )
    print(f"Prepared review sheet at {args.output}: {res}")


if __name__ == "__main__":
    main()
