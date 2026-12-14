"""Reviewed question bank service: normalisation, idempotent capture, review/freeze guards, and selection."""

import hashlib
import json
import logging
import random
import re
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.models.answer_event import AnswerEvent
from app.db.models.question_bank_item import QuestionBankItem

logger = logging.getLogger("app.services.question_bank")

VALID_SOURCES = {"PYQ", "LLM_DRAFT", "MANUAL"}
VALID_QUESTION_TYPES = {"MCQ", "SHORT", "LONG"}
VALID_STATUSES = {"DRAFT", "REVIEWED", "RETIRED"}
AUTO_TRIAGE_REVIEWER_NAME = "auto-triage-v1"


class FrozenItemError(ValueError):
    """Raised when attempting to modify or unfreeze a frozen/held-out question bank item."""


class AutoReviewedHeldOutError(ValueError):
    """Raised when an auto-triaged item is submitted for held-out freezing or held-out selection."""


class DuplicateItemError(ValueError):
    """Raised when an edit or insert collides with an existing content_hash in the same subject."""


def _clean_text(value: Optional[str]) -> str:
    text_val = (value or "").strip().lower()
    text_val = re.sub(r"\s+", " ", text_val)
    text_val = re.sub(r"\s+([?.!,;:])", r"\1", text_val)
    return text_val


def normalize_question_type(raw_type: Optional[str]) -> str:
    """Map service-level question types into canonical {MCQ, SHORT, LONG}."""
    qt = (raw_type or "MCQ").strip().upper()
    if qt in ("MCQ", "TRUE_FALSE", "TF"):
        return "MCQ"
    if qt in ("SHORT", "SHORT_ANSWER"):
        return "SHORT"
    if qt in ("LONG", "LONG_ANSWER", "ESSAY", "DESCRIPTIVE"):
        return "LONG"
    raise ValueError(f"Unsupported question_type: {raw_type!r}")


def normalize_options(
    options: Optional[Sequence[Any]],
    question_type: str,
    raw_question_type: Optional[str] = None,
) -> Optional[List[str]]:
    """Canonicalize options for MCQ items (mapping TRUE_FALSE -> ['True', 'False'])."""
    canon_type = normalize_question_type(question_type)
    if canon_type != "MCQ":
        return None
    raw_qt = (raw_question_type or question_type or "").strip().upper()
    cleaned: List[str] = []
    if options:
        for opt in options:
            if opt is None:
                continue
            s = re.sub(r"\s+", " ", str(opt).strip())
            if s:
                cleaned.append(s)
    if not cleaned and raw_qt in ("TRUE_FALSE", "TF"):
        cleaned = ["True", "False"]
    return cleaned or None


def normalise_and_hash(
    stem: str,
    options: Optional[Sequence[Any]],
    question_type: str,
) -> str:
    """Deterministic, whitespace- and case-insensitive SHA-256 content hash."""
    canon_type = normalize_question_type(question_type)
    norm_stem = _clean_text(stem)
    if canon_type == "MCQ":
        norm_opts = [_clean_text(str(o)) for o in (options or []) if o is not None and _clean_text(str(o))]
    else:
        norm_opts = None

    payload = json.dumps(
        {
            "question_type": canon_type,
            "stem": norm_stem,
            "options": norm_opts,
        },
        separators=(",", ":"),
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def hash_reviewer_id(reviewer_name: str, *, salt: Optional[str] = None, settings: Optional[Settings] = None) -> str:
    """One-way salted SHA-256 hash of a reviewer identifier (reusing LEARNER_HASH_SALT pattern)."""
    cleaned = (reviewer_name or "").strip().lower()
    if not cleaned:
        raise ValueError("reviewer_name must be non-empty")
    cfg = settings or get_settings()
    effective_salt = salt if salt is not None else cfg.LEARNER_HASH_SALT
    payload = f"{effective_salt}:reviewer:{cleaned}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def get_auto_triage_reviewer_hash(
    *,
    salt: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> str:
    """Return the salted hash corresponding to automated bulk-approval reviewer 'auto-triage-v1'."""
    return hash_reviewer_id(AUTO_TRIAGE_REVIEWER_NAME, salt=salt, settings=settings)


def is_auto_reviewed_item(
    item: Any,
    *,
    salt: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> bool:
    """Return True if a QuestionBankItem was approved by auto-triage rather than a human reviewer."""
    rev = getattr(item, "reviewed_by", None)
    if not rev:
        return False
    return rev == get_auto_triage_reviewer_hash(salt=salt, settings=settings)


def assert_human_reviewed_for_heldout(
    item: Any,
    *,
    salt: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> None:
    """Hard rule: held-out evaluation items MUST be human reviewed, never auto-approved."""
    if is_auto_reviewed_item(item, salt=salt, settings=settings):
        raise AutoReviewedHeldOutError(
            f"QuestionBankItem {getattr(item, 'id', '<unknown>')} was approved by "
            f"'{AUTO_TRIAGE_REVIEWER_NAME}' and cannot be used or frozen as a held-out item."
        )


def extract_bank_item_id(question_obj: Any) -> Optional[uuid.UUID]:
    """Safely extract optional QuestionBankItem UUID from a QuizQuestion or dict."""
    if question_obj is None:
        return None
    raw = getattr(question_obj, "bank_item_id", None)
    if raw is None:
        meta = (
            question_obj.get("metadata_json")
            if isinstance(question_obj, dict)
            else getattr(question_obj, "metadata_json", None)
        )
        if isinstance(meta, dict):
            raw = meta.get("bank_item_id")
    if raw is None or raw == "":
        return None
    if isinstance(raw, uuid.UUID):
        return raw
    try:
        return uuid.UUID(str(raw))
    except Exception:
        return None


def _coerce_correct_answer(raw_answer: Any) -> Optional[str]:
    if raw_answer is None:
        return None
    if isinstance(raw_answer, (dict, list)):
        return json.dumps(raw_answer, ensure_ascii=False, sort_keys=True)
    text_val = str(raw_answer).strip()
    return text_val if text_val else None


def _coerce_key_points(raw_kp: Any) -> Optional[List[str]]:
    if not raw_kp:
        return None
    if isinstance(raw_kp, str):
        stripped = raw_kp.strip()
        if not stripped:
            return None
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, list):
                raw_kp = parsed
            else:
                raw_kp = [line.strip() for line in re.split(r"[;\n]+", stripped) if line.strip()]
        except Exception:
            raw_kp = [line.strip() for line in re.split(r"[;\n]+", stripped) if line.strip()]
    if isinstance(raw_kp, Sequence):
        pts = [re.sub(r"\s+", " ", str(p).strip()) for p in raw_kp if p is not None and str(p).strip()]
        return pts or None
    return None


def _coerce_marks(raw_marks: Any) -> Optional[Decimal]:
    if raw_marks is None or raw_marks == "":
        return None
    val = Decimal(str(raw_marks))
    if val <= 0:
        return None
    return val.quantize(Decimal("0.01"))


async def capture_draft(
    session: AsyncSession,
    subject_id: uuid.UUID,
    concept_id: Optional[uuid.UUID],
    question_dict: Dict[str, Any],
    source: str = "LLM_DRAFT",
    citation: Optional[Dict[str, Any]] = None,
    *,
    module: Optional[str] = None,
    pyq_item_id: Optional[uuid.UUID] = None,
    marks: Any = None,
) -> Optional[uuid.UUID]:
    """Idempotently capture a question draft into question_bank_items (status DRAFT).

    Never raises into the caller: validation or database errors are logged and swallowed.
    Returns the new or existing QuestionBankItem.id, or None if skipped/failed.
    """
    try:
        if session is None or subject_id is None or not isinstance(question_dict, dict):
            return None

        norm_source = (source or "LLM_DRAFT").strip().upper()
        if norm_source not in VALID_SOURCES:
            logger.warning(f"Skipping question bank capture: invalid source {source!r}")
            return None

        raw_type = question_dict.get("question_type") or question_dict.get("type") or "MCQ"
        canon_type = normalize_question_type(str(raw_type))

        stem_raw = (
            question_dict.get("stem")
            or question_dict.get("question_text")
            or question_dict.get("question")
            or ""
        )
        stem = str(stem_raw).strip()
        if not stem:
            logger.warning("Skipping question bank capture: empty stem")
            return None

        raw_options = (
            question_dict.get("options")
            if "options" in question_dict
            else question_dict.get("options_json")
        )
        norm_opts = normalize_options(raw_options, canon_type, str(raw_type))
        correct_answer = _coerce_correct_answer(question_dict.get("correct_answer"))

        if canon_type == "MCQ" and (not norm_opts or len(norm_opts) < 2 or not correct_answer):
            logger.warning("Skipping question bank capture: MCQ missing options or correct_answer")
            return None

        key_points = _coerce_key_points(question_dict.get("key_points"))
        eff_marks = _coerce_marks(marks if marks is not None else question_dict.get("marks"))
        eff_module = module or question_dict.get("module")
        if eff_module is not None:
            eff_module = str(eff_module).strip() or None

        eff_citation: Optional[Dict[str, Any]] = citation
        if eff_citation is None:
            cand_cit: Dict[str, Any] = {}
            for key in ("document_id", "source_document_id", "page", "chunk_id", "source_chunk_id", "chunk_ids", "source_chunk_ids"):
                if question_dict.get(key) is not None:
                    cand_cit[key] = question_dict[key]
            eff_citation = cand_cit or None

        c_hash = normalise_and_hash(stem, norm_opts, canon_type)
        now = datetime.now(timezone.utc)

        async with session.begin_nested():
            existing_stmt = select(QuestionBankItem.id).where(
                QuestionBankItem.subject_id == subject_id,
                QuestionBankItem.content_hash == c_hash,
            )
            existing_id = (await session.execute(existing_stmt)).scalar_one_or_none()
            if existing_id is not None:
                return existing_id

            new_id = uuid.uuid4()
            bind = session.get_bind()
            dialect_name = bind.dialect.name if bind is not None else ""

            values = dict(
                id=new_id,
                subject_id=subject_id,
                concept_id=concept_id,
                module=eff_module,
                source=norm_source,
                pyq_item_id=pyq_item_id,
                question_type=canon_type,
                stem=stem,
                options=norm_opts,
                correct_answer=correct_answer,
                key_points=key_points,
                marks=eff_marks,
                citation=eff_citation,
                content_hash=c_hash,
                status="DRAFT",
                reviewed_by=None,
                reviewed_at=None,
                held_out=False,
                frozen_at=None,
                created_at=now,
                updated_at=now,
            )

            if dialect_name in ("sqlite", "postgresql"):
                insert_fn = sqlite.insert if dialect_name == "sqlite" else postgresql.insert
                stmt = (
                    insert_fn(QuestionBankItem)
                    .values(**values)
                    .on_conflict_do_nothing(index_elements=["subject_id", "content_hash"])
                )
                await session.execute(stmt)
                return (await session.execute(existing_stmt)).scalar_one_or_none()

            item = QuestionBankItem(**values)
            try:
                async with session.begin_nested():
                    session.add(item)
                    await session.flush()
                return item.id
            except IntegrityError:
                return (await session.execute(existing_stmt)).scalar_one_or_none()
    except Exception as exc:
        logger.warning(f"Question bank capture failed (swallowed): {exc}")
        return None


async def list_candidates(
    session: AsyncSession,
    subject_id: uuid.UUID,
    concept_id: Optional[uuid.UUID] = None,
    *,
    exclude_held_out: bool = True,
    only_reviewed: bool = True,
) -> List[QuestionBankItem]:
    """Return candidate question_bank_items matching filters in deterministic UUID order."""
    stmt = select(QuestionBankItem).where(QuestionBankItem.subject_id == subject_id)
    if concept_id is not None:
        stmt = stmt.where(QuestionBankItem.concept_id == concept_id)
    if only_reviewed:
        stmt = stmt.where(QuestionBankItem.status == "REVIEWED")
    else:
        stmt = stmt.where(QuestionBankItem.status != "RETIRED")
    if exclude_held_out:
        stmt = stmt.where(
            QuestionBankItem.held_out.is_(False),
            QuestionBankItem.frozen_at.is_(None),
        )
    stmt = stmt.order_by(QuestionBankItem.id.asc())
    return list((await session.execute(stmt)).scalars().all())


async def select_items(
    session: AsyncSession,
    subject_id: uuid.UUID,
    concept_id: Optional[uuid.UUID] = None,
    n: int = 5,
    user_id: Optional[uuid.UUID] = None,
    exclude_held_out: bool = True,
    only_reviewed: bool = True,
    recently_seen_days: int = 14,
    seed: int = 42,
) -> List[QuestionBankItem]:
    """Select up to n candidate bank items deterministically given seed.

    Prefers items the user has NOT seen within recently_seen_days (via answer_events.bank_item_id).
    Held-out frozen items are excluded whenever exclude_held_out=True (default).
    Not wired into any live request path in this foundation phase.
    """
    limit_n = max(0, int(n))
    if limit_n == 0:
        return []

    candidates = await list_candidates(
        session,
        subject_id=subject_id,
        concept_id=concept_id,
        exclude_held_out=exclude_held_out,
        only_reviewed=only_reviewed,
    )
    if not candidates:
        return []

    # Sort deterministically by UUID string before seeded permutation so DB row order never matters
    ordered = sorted(candidates, key=lambda item: str(item.id))

    recent_last_seen: Dict[uuid.UUID, datetime] = {}
    if user_id is not None and recently_seen_days > 0:
        cutoff = datetime.now(timezone.utc) - timedelta(days=int(recently_seen_days))
        cand_ids = [c.id for c in ordered]
        seen_stmt = select(AnswerEvent.bank_item_id, AnswerEvent.created_at).where(
            AnswerEvent.user_id == user_id,
            AnswerEvent.bank_item_id.in_(cand_ids),
        )
        rows = (await session.execute(seen_stmt)).all()
        for bank_item_id, seen_at in rows:
            if bank_item_id is None or seen_at is None:
                continue
            ts = seen_at if seen_at.tzinfo is not None else seen_at.replace(tzinfo=timezone.utc)
            if ts >= cutoff:
                prev = recent_last_seen.get(bank_item_id)
                if prev is None or ts > prev:
                    recent_last_seen[bank_item_id] = ts

    rng = random.Random(seed)
    unseen_recent = [item for item in ordered if item.id not in recent_last_seen]
    seen_recent = [item for item in ordered if item.id in recent_last_seen]

    rng.shuffle(unseen_recent)
    # Within recently-seen items, prefer oldest-seen first, tie-broken deterministically by seeded shuffle
    tie_ranks = {item.id: rng.random() for item in seen_recent}
    seen_recent.sort(key=lambda item: (recent_last_seen[item.id], tie_ranks[item.id]))

    return (unseen_recent + seen_recent)[:limit_n]


def ensure_mutable_item(item: QuestionBankItem) -> None:
    """Enforce freeze immutability: held-out / frozen items can never be edited or un-held-out."""
    if item.held_out or item.frozen_at is not None:
        raise FrozenItemError(
            f"QuestionBankItem {item.id} is frozen/held-out (frozen_at={item.frozen_at}) and immutable."
        )


async def update_bank_item(
    session: AsyncSession,
    item_id: uuid.UUID,
    *,
    stem: Optional[str] = None,
    options: Optional[Sequence[Any]] = None,
    options_provided: bool = False,
    correct_answer: Optional[str] = None,
    answer_provided: bool = False,
    key_points: Optional[Sequence[str]] = None,
    key_points_provided: bool = False,
    held_out: Optional[bool] = None,
    status: Optional[str] = None,
    reviewed_by_hash: Optional[str] = None,
) -> QuestionBankItem:
    """Update a mutable bank item, recomputing content_hash and enforcing freeze immutability."""
    item = (
        await session.execute(select(QuestionBankItem).where(QuestionBankItem.id == item_id))
    ).scalar_one_or_none()
    if item is None:
        raise ValueError(f"QuestionBankItem {item_id} not found")

    # Frozen items can never be edited or un-held-out
    ensure_mutable_item(item)
    if held_out is False and (item.held_out or item.frozen_at is not None):
        raise FrozenItemError(f"QuestionBankItem {item.id} cannot be un-held-out once frozen.")

    new_stem = item.stem if stem is None else stem.strip()
    if not new_stem:
        raise ValueError("Stem cannot be empty")

    if options_provided:
        new_options = normalize_options(options, item.question_type)
    else:
        new_options = item.options

    if answer_provided:
        new_answer = _coerce_correct_answer(correct_answer)
    else:
        new_answer = item.correct_answer

    if item.question_type == "MCQ" and (not new_options or len(new_options) < 2 or not new_answer):
        raise ValueError("MCQ items must retain at least 2 options and a non-empty correct_answer")

    new_hash = normalise_and_hash(new_stem, new_options, item.question_type)
    if new_hash != item.content_hash:
        dup_stmt = select(QuestionBankItem.id).where(
            QuestionBankItem.subject_id == item.subject_id,
            QuestionBankItem.content_hash == new_hash,
            QuestionBankItem.id != item.id,
        )
        dup_id = (await session.execute(dup_stmt)).scalar_one_or_none()
        if dup_id is not None:
            raise DuplicateItemError(
                f"Edited item collides with existing QuestionBankItem {dup_id} in subject {item.subject_id}"
            )

    now = datetime.now(timezone.utc)
    item.stem = new_stem
    item.options = new_options
    item.correct_answer = new_answer
    if key_points_provided:
        item.key_points = _coerce_key_points(key_points)
    item.content_hash = new_hash
    if status is not None:
        norm_status = status.strip().upper()
        if norm_status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {status!r}")
        item.status = norm_status
    if reviewed_by_hash is not None:
        item.reviewed_by = reviewed_by_hash
        item.reviewed_at = now
    item.updated_at = now
    await session.flush()
    return item


async def freeze_item(
    session: AsyncSession,
    item_id: uuid.UUID,
    *,
    frozen_at: Optional[datetime] = None,
    salt: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> QuestionBankItem:
    """Freeze a REVIEWED human-verified item into the held-out evaluation set (irreversible)."""
    item = (
        await session.execute(select(QuestionBankItem).where(QuestionBankItem.id == item_id))
    ).scalar_one_or_none()
    if item is None:
        raise ValueError(f"QuestionBankItem {item_id} not found")
    if item.held_out or item.frozen_at is not None:
        raise FrozenItemError(f"QuestionBankItem {item.id} is already frozen")
    if item.status != "REVIEWED":
        raise ValueError(f"Only REVIEWED items can be frozen as held-out (got {item.status})")
    assert_human_reviewed_for_heldout(item, salt=salt, settings=settings)

    ts = frozen_at or datetime.now(timezone.utc)
    item.held_out = True
    item.frozen_at = ts
    item.updated_at = ts
    await session.flush()
    return item


async def unfreeze_item(session: AsyncSession, item_id: uuid.UUID) -> QuestionBankItem:
    """Explicitly reject any attempt to un-hold-out or unfreeze an item."""
    item = (
        await session.execute(select(QuestionBankItem).where(QuestionBankItem.id == item_id))
    ).scalar_one_or_none()
    if item is None:
        raise ValueError(f"QuestionBankItem {item_id} not found")
    raise FrozenItemError(
        f"QuestionBankItem {item.id} cannot be un-held-out or unfrozen once marked held_out."
    )


async def apply_review_decision(
    session: AsyncSession,
    item_id: uuid.UUID,
    *,
    decision: str,
    reviewer_name: str,
    edited_stem: Optional[str] = None,
    edited_options: Optional[Sequence[Any]] = None,
    edited_options_provided: bool = False,
    edited_answer: Optional[str] = None,
    edited_answer_provided: bool = False,
    salt: Optional[str] = None,
) -> QuestionBankItem:
    """Apply {approve, edit, reject} decision to a QuestionBankItem."""
    norm_decision = (decision or "").strip().lower()
    if norm_decision not in ("approve", "edit", "reject"):
        raise ValueError(f"Invalid review decision: {decision!r} (expected approve, edit, or reject)")

    reviewer_hash = hash_reviewer_id(reviewer_name, salt=salt)
    item = (
        await session.execute(select(QuestionBankItem).where(QuestionBankItem.id == item_id))
    ).scalar_one_or_none()
    if item is None:
        raise ValueError(f"QuestionBankItem {item_id} not found")

    ensure_mutable_item(item)

    if norm_decision == "approve":
        return await update_bank_item(
            session,
            item_id,
            status="REVIEWED",
            reviewed_by_hash=reviewer_hash,
        )
    if norm_decision == "reject":
        return await update_bank_item(
            session,
            item_id,
            status="RETIRED",
            reviewed_by_hash=reviewer_hash,
        )
    # edit -> updates content fields, recomputes content_hash, checks duplicate, marks REVIEWED
    return await update_bank_item(
        session,
        item_id,
        stem=edited_stem if edited_stem is not None and edited_stem.strip() else None,
        options=edited_options,
        options_provided=edited_options_provided,
        correct_answer=edited_answer,
        answer_provided=edited_answer_provided,
        status="REVIEWED",
        reviewed_by_hash=reviewer_hash,
    )


async def freeze_heldout_set(
    session: AsyncSession,
    subject_id: uuid.UUID,
    *,
    per_concept_min: int = 1,
    seed: int = 42,
    salt: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> Tuple[List[QuestionBankItem], Dict[str, Any]]:
    """Deterministically freeze a stratified held-out set (by concept & module) from human REVIEWED items.

    Already-frozen items count toward per_concept_min and are never unfrozen.
    Auto-reviewed items ('auto-triage-v1') are strictly refused/excluded from held-out freezing.
    """
    target_per_concept = max(1, int(per_concept_min))
    stmt = (
        select(QuestionBankItem)
        .where(
            QuestionBankItem.subject_id == subject_id,
            QuestionBankItem.status == "REVIEWED",
        )
        .order_by(QuestionBankItem.id.asc())
    )
    reviewed_items = list((await session.execute(stmt)).scalars().all())
    if not reviewed_items:
        return [], {
            "total_reviewed": 0,
            "human_reviewed": 0,
            "excluded_auto_reviewed": 0,
            "already_frozen": 0,
            "newly_frozen": 0,
            "concepts": {},
        }

    human_reviewed_items = [
        it for it in reviewed_items if not is_auto_reviewed_item(it, salt=salt, settings=settings)
    ]
    excluded_auto_count = len(reviewed_items) - len(human_reviewed_items)

    rng = random.Random(seed)
    by_concept: Dict[str, List[QuestionBankItem]] = defaultdict(list)
    for item in human_reviewed_items:
        c_key = str(item.concept_id) if item.concept_id is not None else "__unassigned__"
        by_concept[c_key].append(item)

    newly_frozen: List[QuestionBankItem] = []
    already_frozen_count = 0
    per_concept_report: Dict[str, Dict[str, int]] = {}
    now = datetime.now(timezone.utc)

    for c_key in sorted(by_concept.keys()):
        c_items = by_concept[c_key]
        already = [it for it in c_items if it.held_out or it.frozen_at is not None]
        eligible = [it for it in c_items if not it.held_out and it.frozen_at is None]
        already_frozen_count += len(already)

        needed = max(0, target_per_concept - len(already))
        if needed == 0 or not eligible:
            per_concept_report[c_key] = {
                "total_reviewed": len(c_items),
                "already_frozen": len(already),
                "newly_frozen": 0,
                "shortfall": needed,
            }
            continue

        # Stratify across modules within this concept in deterministic round-robin order
        by_module: Dict[str, List[QuestionBankItem]] = defaultdict(list)
        for it in eligible:
            mod_key = (it.module or "__none__").strip()
            by_module[mod_key].append(it)
        mod_keys = sorted(by_module.keys())
        rng.shuffle(mod_keys)
        for mk in mod_keys:
            by_module[mk].sort(key=lambda x: str(x.id))
            rng.shuffle(by_module[mk])

        picked_for_concept: List[QuestionBankItem] = []
        while len(picked_for_concept) < needed:
            progressed = False
            for mk in mod_keys:
                if by_module[mk]:
                    picked_for_concept.append(by_module[mk].pop(0))
                    progressed = True
                    if len(picked_for_concept) >= needed:
                        break
            if not progressed:
                break

        for it in picked_for_concept:
            assert_human_reviewed_for_heldout(it, salt=salt, settings=settings)
            it.held_out = True
            it.frozen_at = now
            it.updated_at = now
            newly_frozen.append(it)

        per_concept_report[c_key] = {
            "total_reviewed": len(c_items),
            "already_frozen": len(already),
            "newly_frozen": len(picked_for_concept),
            "shortfall": max(0, needed - len(picked_for_concept)),
        }

    await session.flush()
    summary = {
        "total_reviewed": len(reviewed_items),
        "human_reviewed": len(human_reviewed_items),
        "excluded_auto_reviewed": excluded_auto_count,
        "already_frozen": already_frozen_count,
        "newly_frozen": len(newly_frozen),
        "concepts": per_concept_report,
    }
    return newly_frozen, summary
