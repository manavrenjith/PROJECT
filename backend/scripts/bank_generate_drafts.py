"""Generate candidate DRAFT question bank items per concept using retrieval + validator + LLMService (B1).

Usage:
    cd backend
    python -m scripts.bank_generate_drafts --subject CST401 [--target-per-concept 6] [--max-llm-calls 20] [--dry-run]
"""

import argparse
import asyncio
import json
import logging
from pathlib import Path
import random
import re
import sys
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.models.concept import Concept  # noqa: E402
from app.db.models.question_bank_item import QuestionBankItem  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.services.llm import LLMService, get_llm_service  # noqa: E402
from app.services.question_bank import capture_draft  # noqa: E402
from app.services.retrieval import HybridRetrievalService, get_retrieval_service  # noqa: E402
from app.services.retrieval_validator import RetrievalValidationService, get_retrieval_validator  # noqa: E402

logger = logging.getLogger("scripts.bank_generate_drafts")


async def generate_drafts_for_subject(
    session: AsyncSession,
    *,
    subject: str,
    target_per_concept: int = 6,
    max_items: Optional[int] = None,
    max_llm_calls: Optional[int] = None,
    concept_filter: Optional[str] = None,
    dry_run: bool = False,
    seed: int = 42,
    retrieval_service: Optional[HybridRetrievalService] = None,
    validator_service: Optional[RetrievalValidationService] = None,
    llm_service: Optional[LLMService] = None,
) -> Dict[str, Any]:
    """Generate MCQ + SHORT drafts per concept up to `target_per_concept` with cost caps."""
    raw_subj = subject.strip()
    try:
        subj_id = uuid.UUID(raw_subj)
        subj = (await session.execute(select(Subject).where(Subject.id == subj_id))).scalar_one_or_none()
    except ValueError:
        subj = (
            await session.execute(select(Subject).where(Subject.code == raw_subj.upper()))
        ).scalar_one_or_none()
    if subj is None:
        raise ValueError(f"Subject not found: {subject!r}")

    retrieval = retrieval_service or get_retrieval_service()
    validator = validator_service or get_retrieval_validator()
    llm = llm_service or get_llm_service()

    c_stmt = select(Concept).where(Concept.subject_id == subj.id).order_by(Concept.canonical_key.asc())
    if concept_filter:
        cf = concept_filter.strip()
        try:
            c_uuid = uuid.UUID(cf)
            c_stmt = c_stmt.where(Concept.id == c_uuid)
        except ValueError:
            c_stmt = c_stmt.where(
                (Concept.canonical_key == cf.lower()) | (Concept.topic == cf)
            )
    concepts = list((await session.execute(c_stmt)).scalars().all())
    rng = random.Random(seed)
    rng.shuffle(concepts)

    llm_calls_used = 0
    total_captured = 0
    providers_used: List[str] = []
    per_concept: List[Dict[str, Any]] = []
    skipped_concepts: List[Dict[str, str]] = []

    for concept in concepts:
        existing_cnt = int(
            (
                await session.execute(
                    select(func.count(QuestionBankItem.id)).where(
                        QuestionBankItem.subject_id == subj.id,
                        QuestionBankItem.concept_id == concept.id,
                        QuestionBankItem.status != "RETIRED",
                    )
                )
            ).scalar_one()
        )
        needed = max(0, int(target_per_concept) - existing_cnt)
        if needed == 0:
            per_concept.append(
                {"concept": concept.topic, "existing": existing_cnt, "added": 0, "status": "already_at_target"}
            )
            continue
        if max_items is not None and total_captured >= max(0, int(max_items)):
            skipped_concepts.append({"concept": concept.topic, "reason": "max_items_reached"})
            continue
        if max_llm_calls is not None and llm_calls_used >= max(0, int(max_llm_calls)):
            skipped_concepts.append({"concept": concept.topic, "reason": "max_llm_calls_reached"})
            continue

        if max_items is not None:
            needed = min(needed, max(0, int(max_items) - total_captured))

        query = f"{subj.code} {subj.name} {concept.topic} {concept.canonical_key}".strip()
        chunks = await retrieval.search(
            query=query,
            subject_code=subj.code,
            module=concept.module,
            branch=subj.branch,
            semester=subj.semester,
            top_k=5,
            db_session=session,
        )
        validation = validator.validate(
            retrieved_chunks=chunks,
            query=query,
            student_branch=subj.branch,
            student_semester=subj.semester,
        )
        if not validation.is_valid or not validation.accepted_chunks:
            skipped_concepts.append(
                {"concept": concept.topic, "reason": f"validator_abstained: {validation.rejection_reason}"}
            )
            continue

        accepted = validation.accepted_chunks
        context_text = "\n\n".join(
            f"[Excerpt {i + 1}] {c.get('content', '')}" for i, c in enumerate(accepted)
        )
        doc_ids = [
            str((c.get("metadata") or {}).get("document_id"))
            for c in accepted
            if (c.get("metadata") or {}).get("document_id")
        ]
        chunk_ids = [str(c.get("chunk_id") or c.get("id")) for c in accepted if c.get("chunk_id") or c.get("id")]
        pages = [
            (c.get("metadata") or {}).get("page")
            for c in accepted
            if (c.get("metadata") or {}).get("page") is not None
        ]
        default_citation: Dict[str, Any] = {
            "document_id": doc_ids[0] if doc_ids else None,
            "page": pages[0] if pages else None,
            "chunk_ids": chunk_ids,
        }

        n_mcq = max(1, (needed + 1) // 2)
        n_short = max(0, needed - n_mcq)
        prompt = (
            f"Generate {needed} candidate bank questions ({n_mcq} MCQ with 4 distinct options, {n_short} SHORT with >=2 key_points) "
            f"testing concept '{concept.topic}' ({subj.code}). Return ONLY JSON with exact keys:\n"
            '{"questions": [{"question_type": "MCQ"|"SHORT", "stem": "<question text>", '
            '"options": ["<opt1>", "<opt2>", "<opt3>", "<opt4>"], "correct_answer": "<exact option or short answer>", '
            '"key_points": ["<point1>", "<point2>"]}]}\n\n'
            f"<context>\n{context_text}\n</context>"
        )

        llm_calls_used += 1
        raw_resp, provider_used = await llm.generate(
            messages=[{"role": "user", "content": prompt}],
            system_prompt="You are a careful engineering item writer generating strictly grounded questions.",
            temperature=0.2,
            max_tokens=3000,
        )
        logger.info("Draft generation for '%s' used LLM provider '%s'.", concept.topic, provider_used)
        if provider_used and provider_used not in providers_used:
            providers_used.append(provider_used)
        cleaned = re.sub(r"^```(?:json)?|```$", "", (raw_resp or "").strip(), flags=re.MULTILINE).strip()
        try:
            parsed = json.loads(cleaned)
        except Exception:
            skipped_concepts.append({"concept": concept.topic, "reason": "malformed_llm_json"})
            continue

        q_items = parsed.get("questions", []) if isinstance(parsed, dict) else []
        added_here = 0
        for qd in q_items[:needed]:
            if not isinstance(qd, dict):
                continue
            if not qd.get("stem") and not qd.get("question_text"):
                fallback_stem = qd.get("question") or qd.get("prompt") or ""
                if fallback_stem:
                    qd = {**qd, "stem": fallback_stem}
            cit = dict(default_citation)
            if isinstance(qd.get("citation"), dict):
                cit.update(qd["citation"])
            if not dry_run:
                created_id = await capture_draft(
                    session,
                    subject_id=subj.id,
                    concept_id=concept.id,
                    question_dict=qd,
                    source="LLM_DRAFT",
                    citation=cit,
                    module=concept.module,
                )
                if created_id is not None:
                    added_here += 1
                    total_captured += 1
            else:
                added_here += 1
                total_captured += 1

        per_concept.append(
            {
                "concept": concept.topic,
                "existing": existing_cnt,
                "added": added_here,
                "total": existing_cnt + added_here,
                "status": "ok",
            }
        )

    return {
        "subject_code": subj.code,
        "subject_id": str(subj.id),
        "llm_calls": llm_calls_used,
        "providers_used": providers_used,
        "total_captured": total_captured,
        "per_concept": per_concept,
        "skipped_concepts": skipped_concepts,
        "dry_run": dry_run,
    }


async def _async_main(args: argparse.Namespace) -> Dict[str, Any]:
    async with async_session_factory() as session:
        res = await generate_drafts_for_subject(
            session,
            subject=args.subject,
            target_per_concept=args.target_per_concept,
            max_items=args.max_items,
            max_llm_calls=args.max_llm_calls,
            concept_filter=args.concept,
            dry_run=args.dry_run,
            seed=args.seed,
        )
        if not args.dry_run:
            await session.commit()
        return res


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate grounded DRAFT question bank items per concept.")
    parser.add_argument("--subject", required=True, help="Subject code or UUID.")
    parser.add_argument("--target-per-concept", type=int, default=6, help="Target items per concept (default 6).")
    parser.add_argument("--max-items", type=int, default=None, help="Maximum total drafts to create.")
    parser.add_argument("--max-llm-calls", type=int, default=None, help="Hard cap on LLM calls.")
    parser.add_argument("--concept", default=None, help="Optional single concept filter (UUID, canonical_key, topic).")
    parser.add_argument("--dry-run", action="store_true", help="Do not persist generated drafts.")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic PRNG seed.")
    args = parser.parse_args()
    from scripts._target_guard import guard_target

    guard_target(write=not args.dry_run)

    res = asyncio.run(_async_main(args))
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
