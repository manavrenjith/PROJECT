"""Service orchestration and sidecar JSONL storage for question bank auto-triage (Part B2)."""

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import random
import re
from typing import Any, Dict, List, Optional, Sequence
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.models.document_chunk import DocumentChunk
from app.db.models.question_bank_item import QuestionBankItem
from app.db.models.subject import Subject
from app.learner.triage import (
    NEAR_DUPLICATE_JACCARD_THRESHOLD,
    SHORT_KEYPOINT_OVERLAP_THRESHOLD,
    check_item_structure,
    classify_triage_outcome,
    compare_mcq_answer,
    compare_short_key_points,
    find_near_duplicate,
)
from app.services.llm import LLMService, get_llm_service
from app.services.question_bank import AUTO_TRIAGE_REVIEWER_NAME, get_auto_triage_reviewer_hash
from app.services.question_quality import QuestionQualityGate

DEFAULT_TRIAGE_DIR = Path(__file__).resolve().parent.parent.parent.parent / "evaluation" / "bank_triage"
logger = logging.getLogger("app.services.bank_triage")


def default_sidecar_path(subject_code: str, sidecar_dir: Optional[Path] = None) -> Path:
    base = sidecar_dir or DEFAULT_TRIAGE_DIR
    safe_code = re.sub(r"[^A-Za-z0-9_\-]", "_", (subject_code or "unknown").upper())
    return Path(base) / f"{safe_code}_triage.jsonl"


def load_triage_records(path: Path) -> Dict[str, Dict[str, Any]]:
    """Load sidecar JSONL keyed by content_hash (latest record wins on duplicates)."""
    records: Dict[str, Dict[str, Any]] = {}
    p = Path(path)
    if not p.exists():
        return records
    with p.open("r", encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except Exception:
                continue
            c_hash = obj.get("content_hash")
            if c_hash:
                records[str(c_hash)] = obj
    return records


def save_triage_records(path: Path, records_by_hash: Dict[str, Dict[str, Any]]) -> Path:
    """Persist sidecar triage JSONL deterministically sorted by content_hash."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as fh:
        for c_hash in sorted(records_by_hash.keys()):
            fh.write(json.dumps(records_by_hash[c_hash], ensure_ascii=False) + "\n")
    return p


async def _load_cited_passage(session: AsyncSession, citation: Optional[Dict[str, Any]]) -> str:
    """Load passage text from DocumentChunk IDs in citation without querying answer keys."""
    if not citation or not isinstance(citation, dict):
        return ""
    raw_ids: List[str] = []
    if citation.get("chunk_id"):
        raw_ids.append(str(citation["chunk_id"]))
    if citation.get("source_chunk_id"):
        raw_ids.append(str(citation["source_chunk_id"]))
    for key in ("chunk_ids", "source_chunk_ids"):
        val = citation.get(key)
        if isinstance(val, list):
            raw_ids.extend(str(x) for x in val if x)

    chunk_uuids: List[uuid.UUID] = []
    for raw in raw_ids:
        try:
            u = uuid.UUID(raw)
            if u not in chunk_uuids:
                chunk_uuids.append(u)
        except Exception:
            continue

    if chunk_uuids:
        rows = (
            await session.execute(
                select(DocumentChunk.content)
                .where(DocumentChunk.id.in_(chunk_uuids))
                .order_by(DocumentChunk.chunk_index.asc())
            )
        ).scalars().all()
        if rows:
            return "\n\n".join(str(r) for r in rows if r)

    doc_raw = citation.get("document_id") or citation.get("source_document_id")
    if doc_raw:
        try:
            doc_uuid = uuid.UUID(str(doc_raw))
            rows = (
                await session.execute(
                    select(DocumentChunk.content)
                    .where(DocumentChunk.document_id == doc_uuid)
                    .order_by(DocumentChunk.chunk_index.asc())
                    .limit(3)
                )
            ).scalars().all()
            if rows:
                return "\n\n".join(str(r) for r in rows if r)
        except Exception:
            pass

    return ""


async def _check_answerability_with_llm(
    *,
    llm: LLMService,
    item: QuestionBankItem,
    passage: str,
) -> tuple[bool, bool, Optional[str], Optional[str]]:
    """Ask a second LLM call seeing ONLY cited passage + stem + options (NEVER correct_answer or key_points)."""
    if not passage.strip():
        return False, False, "ANSWERABILITY: missing cited passage", None

    opts_block = ""
    if item.question_type == "MCQ" and item.options:
        opts_block = "\nOptions:\n" + "\n".join(f"- {o}" for o in item.options)

    user_prompt = (
        "Answer the following question using ONLY the provided study passage. "
        "Do not guess outside the passage. Respond cleanly.\n\n"
        f"<passage>\n{passage}\n</passage>\n\n"
        f"Question ({item.question_type}): {item.stem}{opts_block}\n\n"
        "Respond ONLY with JSON: {\"answer\": \"<exact chosen option for MCQ or concise answer>\"}"
    )

    try:
        raw_resp, provider_used = await llm.generate(
            messages=[{"role": "user", "content": user_prompt}],
            system_prompt="You verify whether a question is unambiguously answerable from a given passage.",
            temperature=0.0,
            max_tokens=400,
        )
        logger.info("Bank triage answerability check for item %s used LLM provider '%s'.", item.id, provider_used)
    except Exception as exc:
        return False, False, f"ANSWERABILITY: LLM check error ({exc})", None

    pred_text = (raw_resp or "").strip()
    try:
        cleaned = re.sub(r"^```(?:json)?|```$", "", pred_text, flags=re.MULTILINE).strip()
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict) and parsed.get("answer") is not None:
            pred_text = str(parsed["answer"]).strip()
    except Exception:
        pass

    if item.question_type == "MCQ":
        ok = compare_mcq_answer(pred_text, item.correct_answer or "", item.options or [])
        detail = None if ok else f"ANSWERABILITY: MCQ second-pass predicted '{pred_text}' != key"
        return True, ok, detail, provider_used

    kps = item.key_points or []
    ok, share = compare_short_key_points(pred_text, kps, threshold=SHORT_KEYPOINT_OVERLAP_THRESHOLD)
    detail = (
        None
        if ok
        else f"ANSWERABILITY: SHORT key-point overlap {share:.2f} < {SHORT_KEYPOINT_OVERLAP_THRESHOLD:.2f}"
    )
    return True, ok, detail, provider_used


async def triage_draft_items(
    session: AsyncSession,
    *,
    subject: str,
    llm_service: Optional[LLMService] = None,
    sidecar_path: Optional[Path] = None,
    max_items: Optional[int] = None,
    max_llm_calls: Optional[int] = None,
    dry_run: bool = False,
    seed: int = 42,
) -> Dict[str, Any]:
    """Run structural, quality, near-duplicate, and answerability triage on DRAFT items."""
    raw_subj = subject.strip()
    subj: Optional[Subject] = None
    try:
        subj_id = uuid.UUID(raw_subj)
        subj = (await session.execute(select(Subject).where(Subject.id == subj_id))).scalar_one_or_none()
    except ValueError:
        subj = (
            await session.execute(select(Subject).where(Subject.code == raw_subj.upper()))
        ).scalar_one_or_none()
    if subj is None:
        raise ValueError(f"Subject not found: {subject!r}")

    llm = llm_service or get_llm_service()
    eff_sidecar = Path(sidecar_path) if sidecar_path else default_sidecar_path(subj.code)
    existing_sidecar = load_triage_records(eff_sidecar)

    all_items = list(
        (
            await session.execute(
                select(QuestionBankItem)
                .where(
                    QuestionBankItem.subject_id == subj.id,
                    QuestionBankItem.status != "RETIRED",
                )
                .order_by(QuestionBankItem.created_at.asc(), QuestionBankItem.id.asc())
            )
        )
        .scalars()
        .all()
    )
    drafts = [it for it in all_items if it.status == "DRAFT"]
    rng = random.Random(seed)
    drafts_ordered = list(drafts)
    rng.shuffle(drafts_ordered)

    if max_items is not None:
        drafts_ordered = drafts_ordered[: max(0, int(max_items))]

    counts = {"AUTO_PASS": 0, "NEEDS_REVIEW": 0, "AUTO_REJECT": 0}
    llm_calls_used = 0
    providers_used: List[str] = []
    new_records: Dict[str, Dict[str, Any]] = dict(existing_sidecar)
    now_iso = datetime.now(timezone.utc).isoformat()

    for item in drafts_ordered:
        structural_reasons = check_item_structure(
            question_type=item.question_type,
            stem=item.stem,
            options=item.options,
            correct_answer=item.correct_answer,
            key_points=item.key_points,
        )

        # Reuse existing QuestionQualityGate without copying rules
        gate_type = "SHORT_ANSWER" if item.question_type in ("SHORT", "LONG") else item.question_type
        q_ok, q_reason = QuestionQualityGate.validate_question(
            question_text=item.stem,
            question_type=gate_type,
            options=item.options,
            correct_answer=item.correct_answer or "; ".join(item.key_points or []),
            subject_code=subj.code,
            subject_name=subj.name,
            module=item.module,
        )
        quality_reason = None if q_ok else (q_reason or "Failed QuestionQualityGate")

        other_items = [(o.content_hash, o.stem) for o in all_items if o.id != item.id]
        is_exact_dup, is_near_dup, sim, _ = find_near_duplicate(
            stem=item.stem,
            candidate_hash=item.content_hash,
            existing_items=other_items,
            threshold=NEAR_DUPLICATE_JACCARD_THRESHOLD,
        )

        # Answerability check via second LLM call ONLY if structural/quality/exact-dup passed and budget allows
        ans_checked = False
        ans_ok = False
        ans_detail: Optional[str] = None
        if not structural_reasons and not quality_reason and not is_exact_dup:
            if max_llm_calls is not None and llm_calls_used >= max(0, int(max_llm_calls)):
                ans_checked = False
                ans_ok = False
                ans_detail = "ANSWERABILITY: skipped due to --max-llm-calls cap"
            else:
                passage = await _load_cited_passage(session, item.citation)
                if passage:
                    llm_calls_used += 1
                    ans_checked, ans_ok, ans_detail, prov_used = await _check_answerability_with_llm(
                        llm=llm,
                        item=item,
                        passage=passage,
                    )
                    if prov_used and prov_used not in providers_used:
                        providers_used.append(prov_used)
                else:
                    ans_checked = False
                    ans_ok = False
                    ans_detail = "ANSWERABILITY: missing cited passage"

        outcome, reasons = classify_triage_outcome(
            structural_reasons=structural_reasons,
            quality_reason=quality_reason,
            is_exact_dup=is_exact_dup,
            is_near_dup=is_near_dup,
            near_dup_sim=sim,
            answerability_checked=ans_checked,
            answerability_ok=ans_ok,
            answerability_detail=ans_detail,
        )
        counts[outcome] += 1

        new_records[item.content_hash] = {
            "content_hash": item.content_hash,
            "item_id": str(item.id),
            "subject_id": str(subj.id),
            "subject_code": subj.code,
            "outcome": outcome,
            "reasons": reasons,
            "answerability_checked": ans_checked,
            "answerability_ok": ans_ok,
            "near_dup_similarity": round(sim, 4),
            "triaged_at": now_iso,
        }

    if not dry_run:
        save_triage_records(eff_sidecar, new_records)

    return {
        "subject_code": subj.code,
        "subject_id": str(subj.id),
        "processed": len(drafts_ordered),
        "llm_calls": llm_calls_used,
        "providers_used": providers_used,
        "counts": counts,
        "sidecar_path": str(eff_sidecar),
        "dry_run": dry_run,
    }
