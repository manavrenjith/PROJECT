"""Suggest module-scoped concepts for PYQ items (read-only, never auto-approves).

Chooses only among existing Concept rows of the same subject and matching module.
Also flags `cross_module_candidate` when a concept from a DIFFERENT module of the
same subject matches strongly (without changing the item's module).

Usage:
    cd backend
    python -m scripts.suggest_pyq_module_concepts --subject CST201 [--from-draft ../content/2019/CS/S3/_parsed/pyq_items_draft.csv]
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import math
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.models.concept import Concept  # noqa: E402
from app.db.models.pyq_item import PyqItem  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.services.concepts import normalize_module_label  # noqa: E402
from app.services.embedding import EmbeddingService, get_embedding_service  # noqa: E402
from scripts.cluster_recurring_questions import make_item_key  # noqa: E402

_REPO_ROOT = _BACKEND_DIR.parent
DEFAULT_OUTPUT = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "_parsed" / "pyq_concept_suggestions.csv"


@dataclass
class _ItemRow:
    item_id: str
    exam_year: str
    paper_code: str
    module: str
    question_no: str
    question_text: str


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return (dot / (na * nb)) if (na > 0 and nb > 0) else 0.0


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) >= 3}


def _score_candidates(
    qv: Sequence[float],
    q_toks: set[str],
    candidates: List[Concept],
    c_vecs: Dict[uuid.UUID, List[float]],
) -> List[Tuple[float, int, Concept]]:
    scored: List[Tuple[float, int, Concept]] = []
    for c in candidates:
        sim = _cosine(qv, c_vecs[c.id])
        overlap = len(q_toks & _tokens(c.topic))
        blended = sim + min(0.15, 0.05 * overlap)
        scored.append((blended, overlap, c))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored


async def generate_module_concept_suggestions(
    output_csv: Path = DEFAULT_OUTPUT,
    *,
    subject_code: str = "CST201",
    from_draft: Optional[Path] = None,
    db: Optional[AsyncSession] = None,
    embedding_service: Optional[EmbeddingService] = None,
) -> Dict[str, int]:
    """Generate pyq_concept_suggestions.csv with confidence labels and cross_module_candidate."""
    emb = embedding_service or get_embedding_service()
    code_norm = subject_code.strip().upper()

    async def _run(session: AsyncSession) -> Dict[str, int]:
        subj = (
            await session.execute(select(Subject).where(Subject.code == code_norm))
        ).scalar_one_or_none()
        if subj is None:
            raise ValueError(f"Subject '{code_norm}' not found in database.")

        concepts = list(
            (
                await session.execute(
                    select(Concept)
                    .where(Concept.subject_id == subj.id)
                    .order_by(Concept.module.asc(), Concept.topic.asc())
                )
            )
            .scalars()
            .all()
        )

        item_rows: List[_ItemRow] = []
        if from_draft is not None and from_draft.exists():
            with from_draft.open("r", encoding="utf-8", newline="") as f:
                for r in csv.DictReader(f):
                    if (r.get("course_code") or "").strip().upper() != code_norm:
                        continue
                    item_rows.append(
                        _ItemRow(
                            item_id=make_item_key(r),
                            exam_year=(r.get("exam_year") or "").strip(),
                            paper_code=(r.get("paper_label") or "").strip(),
                            module=normalize_module_label(r.get("module")) or "",
                            question_no=(r.get("question_no") or "").strip(),
                            question_text=(r.get("question_text") or "").strip(),
                        )
                    )
        else:
            db_items = list(
                (
                    await session.execute(
                        select(PyqItem)
                        .where(PyqItem.subject_id == subj.id, PyqItem.concept_id.is_(None))
                        .order_by(PyqItem.exam_year.desc(), PyqItem.question_no.asc())
                    )
                )
                .scalars()
                .all()
            )
            for it in db_items:
                item_rows.append(
                    _ItemRow(
                        item_id=str(it.id),
                        exam_year=str(it.exam_year),
                        paper_code=it.paper_code or "",
                        module=normalize_module_label(it.module) or "",
                        question_no=it.question_no,
                        question_text=it.question_text,
                    )
                )

        c_vecs: Dict[uuid.UUID, List[float]] = {}
        if concepts:
            vecs = emb.generate_embeddings([c.topic for c in concepts])
            for c, v in zip(concepts, vecs):
                c_vecs[c.id] = v

        q_vecs = emb.generate_embeddings([it.question_text for it in item_rows]) if item_rows else []

        by_mod: Dict[str, List[Concept]] = {}
        for c in concepts:
            m_key = normalize_module_label(c.module) or ""
            by_mod.setdefault(m_key, []).append(c)

        rows: List[Dict[str, str]] = []
        conf_counts: Counter[str] = Counter()
        cross_count = 0

        for it, qv in zip(item_rows, q_vecs):
            it_mod = it.module
            candidates = by_mod.get(it_mod) if it_mod else []
            mod_matched = bool(candidates)
            if not candidates:
                candidates = concepts

            if not candidates:
                conf_counts["low"] += 1
                rows.append({
                    "pyq_item_id": it.item_id,
                    "course_code": code_norm,
                    "exam_year": it.exam_year,
                    "paper_code": it.paper_code,
                    "module": it_mod,
                    "question_no": it.question_no,
                    "question_text": it.question_text,
                    "suggested_concept_id": "",
                    "suggested_concept_key": "",
                    "suggested_concept_topic": "",
                    "score": "0.0000",
                    "confidence": "low",
                    "reason": "no_concepts_in_subject",
                    "cross_module_candidate": "",
                })
                continue

            q_toks = _tokens(it.question_text)
            scored = _score_candidates(qv, q_toks, candidates, c_vecs)
            best_score, best_overlap, best_c = scored[0]
            second_score = scored[1][0] if len(scored) > 1 else 0.0
            margin = best_score - second_score

            # Check for strong cross-module candidate (without changing item's module)
            cross_candidate = ""
            if mod_matched:
                other_cands = [c for c in concepts if (normalize_module_label(c.module) or "") != it_mod]
                if other_cands:
                    other_scored = _score_candidates(qv, q_toks, other_cands, c_vecs)
                    o_score, o_overlap, o_c = other_scored[0]
                    if (o_score >= 0.60 and o_score >= best_score + 0.05) or (
                        o_overlap >= 2 and o_score > best_score
                    ):
                        cross_mod_label = normalize_module_label(o_c.module) or ""
                        cross_candidate = f"{cross_mod_label}: {o_c.canonical_key} ({o_c.topic}) [score={o_score:.3f}]"
                        cross_count += 1

            if not mod_matched:
                conf = "low"
                reason = f"no_module_match_fallback (score={best_score:.3f}, overlap={best_overlap})"
            elif (best_score >= 0.65 and margin >= 0.05) or (best_overlap >= 2 and best_score >= 0.55):
                conf = "high"
                reason = f"module_match (score={best_score:.3f}, margin={margin:.3f}, overlap={best_overlap})"
            elif best_score >= 0.45:
                conf = "medium"
                reason = f"moderate_similarity (score={best_score:.3f}, margin={margin:.3f}, overlap={best_overlap})"
            else:
                conf = "low"
                reason = f"low_similarity (score={best_score:.3f}, overlap={best_overlap})"

            conf_counts[conf] += 1
            rows.append({
                "pyq_item_id": it.item_id,
                "course_code": code_norm,
                "exam_year": it.exam_year,
                "paper_code": it.paper_code,
                "module": it_mod,
                "question_no": it.question_no,
                "question_text": it.question_text,
                "suggested_concept_id": str(best_c.id),
                "suggested_concept_key": best_c.canonical_key,
                "suggested_concept_topic": best_c.topic,
                "score": f"{best_score:.4f}",
                "confidence": conf,
                "reason": reason,
                "cross_module_candidate": cross_candidate,
            })

        output_csv.parent.mkdir(parents=True, exist_ok=True)
        fields = [
            "pyq_item_id",
            "course_code",
            "exam_year",
            "paper_code",
            "module",
            "question_no",
            "question_text",
            "suggested_concept_id",
            "suggested_concept_key",
            "suggested_concept_topic",
            "score",
            "confidence",
            "reason",
            "cross_module_candidate",
        ]
        with output_csv.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)

        return {
            "total": len(rows),
            "high": conf_counts["high"],
            "medium": conf_counts["medium"],
            "low": conf_counts["low"],
            "cross_module_candidates": cross_count,
        }

    if db is not None:
        return await _run(db)

    async with async_session_factory() as session:
        return await _run(session)


def main() -> None:
    parser = argparse.ArgumentParser(description="Suggest module-scoped concepts for PYQ items.")
    parser.add_argument("--subject", default="CST201")
    parser.add_argument("--from-draft", type=Path, default=None, help="Optional pyq_items_draft.csv path.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    res = asyncio.run(
        generate_module_concept_suggestions(
            args.output,
            subject_code=args.subject,
            from_draft=args.from_draft,
        )
    )
    print(f"Wrote PYQ concept suggestions to {args.output}: {res}")


if __name__ == "__main__":
    main()
