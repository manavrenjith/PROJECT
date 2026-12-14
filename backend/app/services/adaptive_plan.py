"""Service integrating the pure M1 learner state builder and exam-aware scheduler."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import logging
from typing import Dict, List, Optional, Sequence, Tuple
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.config import Settings, get_settings
from app.db.models.answer_event import AnswerEvent
from app.db.models.concept import Concept
from app.db.models.recommendation_log import RecommendationLog
from app.db.models.subject import Subject
from app.db.models.user import User
from app.learner.events import AnswerObs
from app.learner.models.bkt_forget import (
    DEFAULT_PARAMS,
    DEFAULT_S_MIN,
    SECONDS_PER_DAY,
    BktForgetParams,
    BktForgetPredictor,
    m1_predict_entry,
)
from app.learner.replay import sort_student_events
from app.learner.rewards import DEFAULT_THRESHOLDS
from app.learner.scheduler import (
    DEFAULT_ACTIVITY_CATALOGUE,
    DEFAULT_EB_K_MAX,
    DEFAULT_HORIZON_DAYS,
    ConceptInfo,
    estimate_empirical_bayes_k,
    p_exam,
    plan_day,
    shrink_weights,
)
from app.schemas.adaptive import (
    AdaptiveConceptsResponse,
    AdaptivePlanItemResponse,
    AdaptivePlanResponse,
    ConceptViewItemResponse,
    ForgettingCurvePoint,
)
from app.services.adaptive_learning import adaptive_learning_service
from app.services.concepts import normalize_canonical_key
from app.services.exam_weights import ConceptWeightItem, ExamWeightsResult, compute_concept_weights

logger = logging.getLogger("app.services.adaptive_plan")

ADAPTIVE_PLAN_EXPERIMENT_NAME = "adaptive_study_plan_v1"
PARAMETERS_VERSION = "m1_default_v1+p5e_eb_v1"
LOW_CONFIDENCE_MIN_PAPERS = 3
LOW_CONFIDENCE_MIN_TAGGED_ITEMS = 10


class SubjectNotFoundError(LookupError):
    """Raised when the requested subject_id does not exist."""


@dataclass(frozen=True)
class ConceptStateRecord:
    """Replayed M1 learner state plus event count for a single concept key."""

    concept_key: str
    m: float
    S: float
    t_last: float
    n_events: int

    @property
    def state_tuple(self) -> Tuple[float, float, float]:
        return (self.m, self.S, self.t_last)


def format_concept_key(subject_id: Optional[uuid.UUID], canonical_key: Optional[str]) -> str:
    """Format concept keys identically to ``app.learner.db.load_answer_observations``."""
    if canonical_key:
        return f"{subject_id}:{canonical_key}"
    return f"{subject_id or 'none'}:__unmapped__"


def _utc_timestamp(dt: datetime) -> float:
    aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    return float(aware.timestamp())


def build_concept_states_from_obs(
    events: Sequence[AnswerObs],
    *,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
) -> Dict[str, ConceptStateRecord]:
    """Pure M1 replay matching ``app.learner.replay`` over ordered ``AnswerObs``."""
    ordered = sort_student_events(events)
    predictor = BktForgetPredictor(params=params, s_min=s_min)
    state = predictor.new_state()
    counts: Dict[str, int] = {}

    for obs in ordered:
        state = predictor.update(state, obs)
        counts[obs.concept] = counts.get(obs.concept, 0) + 1

    return {
        ckey: ConceptStateRecord(
            concept_key=ckey,
            m=vals[0],
            S=vals[1],
            t_last=vals[2],
            n_events=counts[ckey],
        )
        for ckey, vals in state.items()
    }


def apply_adaptive_plan_shrinkage(
    base_weights: Sequence[float],
    item_counts: Sequence[int],
    *,
    total_papers: int,
    tagged_items: int,
    mode: str = "empirical_bayes",
    max_k: float = DEFAULT_EB_K_MAX,
    low_conf_min_k: float = 16.0,
) -> Tuple[List[float], str, float]:
    """Assess PYQ weight quality and shrink weights toward uniform when noisy or sparse.

    Rules:
      - If ``total_papers == 0``, ``base_weights`` is empty, or total marks <= 0:
        returns ``weights_confidence = "none"``.
      - If ``total_papers < 3`` or ``tagged_items < 10``:
        marks ``weights_confidence = "low"`` and applies stronger shrinkage toward uniform:
        ``k_eff = min(max_k, max(2 * k_base, float(tagged_items), low_conf_min_k))``.
      - Otherwise marks ``weights_confidence = "high"`` and uses ``k_eff = k_base``,
        where ``k_base`` comes from P5e's empirical-Bayes dispersion estimator (default)
        or ``max_k`` when ``mode == "fixed"``.
    """
    n = len(base_weights)
    if n == 0 or total_papers <= 0 or sum(base_weights) <= 0.0:
        return [0.0] * n, "none", 0.0

    is_low = (total_papers < LOW_CONFIDENCE_MIN_PAPERS) or (
        tagged_items < LOW_CONFIDENCE_MIN_TAGGED_ITEMS
    )
    confidence = "low" if is_low else "high"

    k_bound = max(0.0, float(max_k))
    if mode == "fixed":
        k_base = k_bound
    else:
        k_base = estimate_empirical_bayes_k(
            [float(c) for c in item_counts],
            k_min=0.0,
            k_max=k_bound,
        )

    if is_low:
        k_eff = min(
            k_bound,
            max(k_base * 2.0, float(tagged_items), max(0.0, float(low_conf_min_k))),
        )
    else:
        k_eff = k_base

    total_marks = float(sum(base_weights))
    total_items_f = float(sum(max(0, c) for c in item_counts))
    if total_items_f > 0.0:
        avg_marks_per_item = total_marks / total_items_f
        eff_counts = [
            (float(w) / avg_marks_per_item) if avg_marks_per_item > 0.0 else 0.0
            for w in base_weights
        ]
    else:
        eff_counts = [float(w) for w in base_weights]

    shrunk = shrink_weights(eff_counts, k_eff, total_marks=total_marks)
    return shrunk, confidence, k_eff


def format_item_reason(
    *,
    display_name: str,
    activity_name: str,
    minutes: float,
    expected_marks_gained: float,
    p_exam_before: float,
    p_exam_after: float,
    predicted_recall_now: float,
    days_since_last_practice: Optional[float],
    weight: float,
    evidence_count: int,
    weight_papers_count: int,
    weight_items_count: int,
) -> str:
    """Deterministically generate a single-sentence plain-language reason from plan numbers."""
    act_label = activity_name.replace("_", " ").lower()
    article = "an" if round(minutes) in (8, 11, 18) else "a"
    p_bef_pct = round(p_exam_before * 100.0)
    p_aft_pct = round(p_exam_after * 100.0)
    rec_pct = round(predicted_recall_now * 100.0)

    if days_since_last_practice is None:
        return (
            f"{display_name} has no prior practice (weight {weight:.1f} marks from "
            f"{weight_papers_count} papers/{weight_items_count} items); {article} {minutes:.0f}-minute "
            f"{act_label} lifts predicted exam recall from {p_bef_pct}% to {p_aft_pct}% "
            f"(+{expected_marks_gained:.2f} expected marks)."
        )

    return (
        f"{display_name} was last practiced {days_since_last_practice:.1f} days ago with "
        f"{rec_pct}% recall now ({evidence_count} events; weight {weight:.1f} marks from "
        f"{weight_papers_count} papers/{weight_items_count} items); {article} {minutes:.0f}-minute "
        f"{act_label} lifts exam recall from {p_bef_pct}% to {p_aft_pct}% "
        f"(+{expected_marks_gained:.2f} expected marks)."
    )


async def load_student_subject_state(
    session: AsyncSession,
    user_id: uuid.UUID,
    subject_id: uuid.UUID,
    *,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
) -> Tuple[Dict[str, ConceptStateRecord], int]:
    """Load a student's subject answer_events ordered by time and replay them through M1."""
    stmt = (
        select(AnswerEvent, Concept)
        .outerjoin(Concept, AnswerEvent.concept_id == Concept.id)
        .where(
            AnswerEvent.user_id == user_id,
            AnswerEvent.subject_id == subject_id,
        )
        .order_by(AnswerEvent.created_at.asc(), AnswerEvent.id.asc())
    )
    rows = (await session.execute(stmt)).all()

    obs_list: List[AnswerObs] = []
    student_label = str(user_id)
    for ae, concept in rows:
        ckey = format_concept_key(
            concept.subject_id if concept is not None else ae.subject_id,
            concept.canonical_key if concept is not None else None,
        )
        obs_list.append(
            AnswerObs(
                student=student_label,
                concept=ckey,
                t=_utc_timestamp(ae.created_at),
                score=max(0.0, min(1.0, float(ae.score))),
                correct=bool(ae.is_correct),
                hints_used=max(0, int(ae.hints_used)),
                source=str(ae.source),
                grader=str(ae.grader),
            )
        )

    states = build_concept_states_from_obs(obs_list, params=params, s_min=s_min)
    return states, len(rows)


async def _build_fallback_items(
    session: AsyncSession,
    user_id: uuid.UUID,
    subject: Subject,
    concepts_by_key: Dict[str, Concept],
    states: Dict[str, ConceptStateRecord],
    weight_by_cid: Dict[uuid.UUID, ConceptWeightItem],
    *,
    fallback_reason: str,
    max_items: int,
) -> List[AdaptivePlanItemResponse]:
    """Wrap existing AdaptiveLearningService recommendations into AdaptivePlanItemResponse."""
    user_stmt = (
        select(User)
        .where(User.id == user_id)
        .options(joinedload(User.profile))
    )
    user_obj = (await session.execute(user_stmt)).unique().scalar_one_or_none()
    if user_obj is None:
        return []

    recs_res = await adaptive_learning_service.get_recommendations(
        user=user_obj,
        db=session,
        limit=max_items,
    )
    subject_recs = [
        r
        for r in recs_res.items
        if (r.subject_id == subject.id)
        or (r.subject_code and r.subject_code.upper() == subject.code.upper())
    ]
    chosen_recs = subject_recs if subject_recs else recs_res.items

    wrapped: List[AdaptivePlanItemResponse] = []
    for rec in chosen_recs[:max_items]:
        topic_str = (rec.topic or subject.name).strip()
        canon = normalize_canonical_key(topic_str)
        ckey = format_concept_key(subject.id, canon) if canon else None
        matched_concept = concepts_by_key.get(ckey) if ckey else None
        st_rec = states.get(ckey) if ckey else None
        w_item = weight_by_cid.get(matched_concept.id) if matched_concept else None

        wrapped.append(
            AdaptivePlanItemResponse(
                concept_id=matched_concept.id if matched_concept else None,
                concept_key=ckey,
                display_name=topic_str,
                module=rec.module,
                activity_name=rec.suggested_activity,
                minutes=float(rec.estimated_minutes),
                expected_marks_gained=0.0,
                p_exam_before=None,
                p_exam_after=None,
                predicted_recall_now=None,
                days_since_last_practice=None,
                weight=float(w_item.expected_marks) if w_item else 0.0,
                evidence_count=st_rec.n_events if st_rec else 0,
                weight_papers_count=w_item.n_papers_observed if w_item else 0,
                weight_items_count=w_item.n_items if w_item else 0,
                reason=f"{rec.reason} ({fallback_reason})",
            )
        )
    return wrapped


async def log_recommendation(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    subject_id: uuid.UUID,
    plan: AdaptivePlanResponse,
) -> Optional[RecommendationLog]:
    """Persist one recommendation_log row for a generated plan without ever raising."""
    try:
        async with session.begin_nested():
            row = RecommendationLog(
                user_id=user_id,
                subject_id=subject_id,
                generated_at=datetime.now(timezone.utc),
                arm=plan.arm,
                policy_name=plan.policy_name,
                reliability=plan.reliability,
                weights_confidence=plan.weights_confidence,
                assumed_exam_date=plan.assumed_exam_date,
                parameters_version=plan.parameters_version,
                plan_json=plan.model_dump(mode="json"),
            )
            session.add(row)
            await session.flush()
        await session.commit()
        return row
    except Exception as exc:
        logger.warning(
            "Failed to persist recommendation_log for user=%s subject=%s: %s",
            user_id,
            subject_id,
            exc,
            exc_info=True,
        )
        try:
            await session.rollback()
        except Exception:
            pass
        return None


async def build_plan(
    session: AsyncSession,
    user_id: uuid.UUID,
    subject_id: uuid.UUID,
    minutes: Optional[float] = None,
    exam_date: Optional[date] = None,
    *,
    arm: str = "treatment",
    now: Optional[datetime] = None,
    settings: Optional[Settings] = None,
    write_log: bool = True,
) -> AdaptivePlanResponse:
    """Build an explainable exam-aware study plan (or safe fallback) for one student & subject."""
    cfg = settings or get_settings()

    subj = (
        await session.execute(select(Subject).where(Subject.id == subject_id))
    ).scalar_one_or_none()
    if subj is None:
        raise SubjectNotFoundError(f"Subject {subject_id} not found")

    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    t_now = float(now_dt.timestamp())

    minutes_budget = (
        float(minutes) if minutes is not None else float(cfg.ADAPTIVE_PLAN_DEFAULT_MINUTES)
    )
    max_items = max(1, int(cfg.ADAPTIVE_PLAN_MAX_ITEMS))
    min_events = max(0, int(cfg.ADAPTIVE_PLAN_MIN_EVENTS))

    if exam_date is None:
        assumed_exam = True
        t_exam: Optional[float] = None
        eff_exam_date = (now_dt + timedelta(days=int(DEFAULT_HORIZON_DAYS))).date()
    else:
        assumed_exam = False
        eff_exam_date = exam_date
        exam_dt = datetime.combine(exam_date, time(23, 59, 59, tzinfo=timezone.utc))
        t_exam = float(exam_dt.timestamp())

    # 1. Load & replay student's answer_events for this subject
    states, student_events_count = await load_student_subject_state(
        session, user_id, subject_id
    )

    # 2. Load subject concepts and PYQ exam weights
    subj_concepts = list(
        (
            await session.execute(
                select(Concept)
                .where(Concept.subject_id == subject_id)
                .order_by(Concept.canonical_key.asc())
            )
        )
        .scalars()
        .all()
    )
    concepts_by_key: Dict[str, Concept] = {
        format_concept_key(subject_id, c.canonical_key): c for c in subj_concepts
    }
    concepts_by_id: Dict[uuid.UUID, Concept] = {c.id: c for c in subj_concepts}

    weights_res: ExamWeightsResult = await compute_concept_weights(
        session,
        subject_id,
        only_reviewed=True,
        settings=cfg,
    )
    weight_by_cid: Dict[uuid.UUID, ConceptWeightItem] = {
        w.concept_id: w for w in weights_res.concepts
    }
    tagged_items_count = sum(w.n_items for w in weights_res.concepts)
    has_usable_weights = (
        weights_res.total_papers > 0
        and len(weights_res.concepts) > 0
        and sum(w.expected_marks for w in weights_res.concepts) > 0.0
    )

    # Merge concepts from syllabus + exam_weights for shrinkage and scheduling
    merged_keys: List[str] = []
    merged_meta: Dict[str, Tuple[Optional[uuid.UUID], str, Optional[str], float, int, int]] = {}

    for c in subj_concepts:
        ckey = format_concept_key(subject_id, c.canonical_key)
        w_item = weight_by_cid.get(c.id)
        merged_keys.append(ckey)
        merged_meta[ckey] = (
            c.id,
            c.topic,
            (w_item.module if w_item else c.module),
            float(w_item.expected_marks) if w_item else 0.0,
            int(w_item.n_papers_observed) if w_item else 0,
            int(w_item.n_items) if w_item else 0,
        )

    for w_item in weights_res.concepts:
        ckey = format_concept_key(subject_id, w_item.canonical_key)
        if ckey not in merged_meta:
            merged_keys.append(ckey)
            merged_meta[ckey] = (
                w_item.concept_id,
                w_item.topic,
                w_item.module,
                float(w_item.expected_marks),
                int(w_item.n_papers_observed),
                int(w_item.n_items),
            )

    if has_usable_weights and merged_keys:
        raw_base = [merged_meta[k][3] for k in merged_keys]
        raw_counts = [merged_meta[k][5] for k in merged_keys]
        shrunk_vals, weights_confidence, _ = apply_adaptive_plan_shrinkage(
            raw_base,
            raw_counts,
            total_papers=weights_res.total_papers,
            tagged_items=tagged_items_count,
            mode=cfg.ADAPTIVE_PLAN_SHRINKAGE_MODE,
            max_k=cfg.ADAPTIVE_PLAN_SHRINKAGE_MAX_K,
            low_conf_min_k=cfg.ADAPTIVE_PLAN_LOW_CONFIDENCE_MIN_K,
        )
        shrunk_by_key = dict(zip(merged_keys, shrunk_vals))
    else:
        weights_confidence = "none"
        shrunk_by_key = {}

    if not has_usable_weights:
        reliability = "no_weights"
    elif student_events_count < min_events:
        reliability = "insufficient_evidence"
    else:
        reliability = "ok"

    # 3. Check control arm or reliability fallback rules
    fallback_reason: Optional[str] = None
    if arm == "control":
        fallback_reason = "Control experiment arm assigned; using existing adaptive recommender."
    elif reliability == "no_weights":
        fallback_reason = (
            "No usable reviewed PYQ concept weights for this subject; "
            "falling back to existing adaptive recommender."
        )
    elif reliability == "insufficient_evidence":
        fallback_reason = (
            f"Only {student_events_count} answer events recorded in this subject "
            f"(minimum {min_events} required for reliable scheduling); "
            "falling back to existing adaptive recommender."
        )

    if fallback_reason is not None:
        fallback_items = await _build_fallback_items(
            session,
            user_id,
            subj,
            concepts_by_key,
            states,
            weight_by_cid,
            fallback_reason=fallback_reason,
            max_items=max_items,
        )
        minutes_used = round(sum(it.minutes for it in fallback_items), 6)
        plan = AdaptivePlanResponse(
            subject_id=subj.id,
            subject_code=subj.code,
            subject_name=subj.name,
            minutes_budget=minutes_budget,
            minutes_used=minutes_used,
            total_expected_marks_gained=0.0,
            exam_date=eff_exam_date,
            assumed_exam_date=assumed_exam,
            weights_confidence=weights_confidence,
            weights_papers_count=weights_res.total_papers,
            weights_tagged_items_count=tagged_items_count,
            student_events_count=student_events_count,
            reliability=reliability,
            fallback_used=True,
            arm=arm,
            policy_name="fallback",
            parameters_version=PARAMETERS_VERSION,
            reason=fallback_reason,
            items=fallback_items,
        )
        if write_log:
            await log_recommendation(session, user_id=user_id, subject_id=subject_id, plan=plan)
        return plan

    # 4. Run pure exam-aware scheduler
    concept_infos = [
        ConceptInfo(
            concept_id=ckey,
            module=merged_meta[ckey][2],
            weight=shrunk_by_key[ckey],
        )
        for ckey in merged_keys
    ]
    raw_states = {ckey: rec.state_tuple for ckey, rec in states.items()}
    day_plan = plan_day(
        raw_states,
        concept_infos,
        activities=DEFAULT_ACTIVITY_CATALOGUE,
        t_now=t_now,
        t_exam=t_exam,
        minutes_budget=minutes_budget,
        params=DEFAULT_PARAMS,
        s_min=DEFAULT_S_MIN,
    )

    chosen = day_plan.items[:max_items]
    plan_items: List[AdaptivePlanItemResponse] = []
    for item in chosen:
        c_uuid, display_name, mod_label, _, n_papers_c, n_items_c = merged_meta[item.concept_id]
        st_rec = states.get(item.concept_id)
        ev_count = st_rec.n_events if st_rec else 0
        reason_str = format_item_reason(
            display_name=display_name,
            activity_name=item.activity_name,
            minutes=item.minutes,
            expected_marks_gained=item.expected_marks_gained,
            p_exam_before=item.p_exam_before,
            p_exam_after=item.p_exam_after,
            predicted_recall_now=item.predicted_recall_now,
            days_since_last_practice=item.days_since_last_practice,
            weight=item.weight,
            evidence_count=ev_count,
            weight_papers_count=n_papers_c,
            weight_items_count=n_items_c,
        )
        plan_items.append(
            AdaptivePlanItemResponse(
                concept_id=c_uuid or (concepts_by_id[c_uuid].id if c_uuid in concepts_by_id else None),
                concept_key=item.concept_id,
                display_name=display_name,
                module=mod_label,
                activity_name=item.activity_name,
                minutes=round(item.minutes, 6),
                expected_marks_gained=round(item.expected_marks_gained, 6),
                p_exam_before=round(item.p_exam_before, 6),
                p_exam_after=round(item.p_exam_after, 6),
                predicted_recall_now=round(item.predicted_recall_now, 6),
                days_since_last_practice=(
                    round(item.days_since_last_practice, 4)
                    if item.days_since_last_practice is not None
                    else None
                ),
                weight=round(item.weight, 6),
                evidence_count=ev_count,
                weight_papers_count=n_papers_c,
                weight_items_count=n_items_c,
                reason=reason_str,
            )
        )

    minutes_used = round(sum(it.minutes for it in plan_items), 6)
    total_gain = round(sum(it.expected_marks_gained for it in plan_items), 6)
    plan_reason = day_plan.reason
    if plan_reason is None and weights_confidence == "low":
        plan_reason = (
            f"Weights confidence is low ({weights_res.total_papers} papers, "
            f"{tagged_items_count} tagged items); stronger uniform shrinkage applied."
        )

    plan = AdaptivePlanResponse(
        subject_id=subj.id,
        subject_code=subj.code,
        subject_name=subj.name,
        minutes_budget=minutes_budget,
        minutes_used=minutes_used,
        total_expected_marks_gained=total_gain,
        exam_date=eff_exam_date,
        assumed_exam_date=assumed_exam,
        weights_confidence=weights_confidence,
        weights_papers_count=weights_res.total_papers,
        weights_tagged_items_count=tagged_items_count,
        student_events_count=student_events_count,
        reliability=reliability,
        fallback_used=False,
        arm=arm,
        policy_name="scheduler",
        parameters_version=PARAMETERS_VERSION,
        reason=plan_reason,
        items=plan_items,
    )
    if write_log:
        await log_recommendation(session, user_id=user_id, subject_id=subject_id, plan=plan)
    return plan


def _compute_review_due_in_days(
    state: Optional[Tuple[float, float, float]],
    t_now: float,
    horizon_days: int,
    threshold: float,
) -> Optional[float]:
    """Days until M1 predicted recall drops below ``threshold``, 0 if already below, or None if beyond horizon."""
    recall_now = m1_predict_entry(state, t_now, DEFAULT_PARAMS, DEFAULT_S_MIN)
    if recall_now < threshold:
        return 0.0
    if horizon_days <= 0:
        return None
    t_horizon = t_now + float(horizon_days) * SECONDS_PER_DAY
    if m1_predict_entry(state, t_horizon, DEFAULT_PARAMS, DEFAULT_S_MIN) >= threshold:
        return None

    lo = 0.0
    hi = float(horizon_days)
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if m1_predict_entry(state, t_now + mid * SECONDS_PER_DAY, DEFAULT_PARAMS, DEFAULT_S_MIN) < threshold:
            hi = mid
        else:
            lo = mid
    return round(hi, 2)


async def build_concepts_view(
    session: AsyncSession,
    user_id: uuid.UUID,
    subject_id: uuid.UUID,
    exam_date: Optional[date] = None,
    *,
    now: Optional[datetime] = None,
    settings: Optional[Settings] = None,
) -> AdaptiveConceptsResponse:
    """Build read-only per-concept state, exam weights, and forgetting curves (zero DB writes)."""
    cfg = settings or get_settings()

    subj = (
        await session.execute(select(Subject).where(Subject.id == subject_id))
    ).scalar_one_or_none()
    if subj is None:
        raise SubjectNotFoundError(f"Subject {subject_id} not found")

    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    t_now = float(now_dt.timestamp())

    if exam_date is None:
        assumed_exam = True
        eff_exam_date = (now_dt + timedelta(days=int(DEFAULT_HORIZON_DAYS))).date()
        t_exam = t_now + float(DEFAULT_HORIZON_DAYS) * SECONDS_PER_DAY
        curve_horizon_days = int(DEFAULT_HORIZON_DAYS)
    else:
        assumed_exam = False
        eff_exam_date = exam_date
        exam_dt = datetime.combine(exam_date, time(23, 59, 59, tzinfo=timezone.utc))
        t_exam = float(exam_dt.timestamp())
        days_until_exam = max(0, (exam_date - now_dt.date()).days)
        curve_horizon_days = min(int(DEFAULT_HORIZON_DAYS), days_until_exam)

    states, student_events_count = await load_student_subject_state(
        session, user_id, subject_id
    )
    subj_concepts = list(
        (
            await session.execute(
                select(Concept)
                .where(Concept.subject_id == subject_id)
                .order_by(Concept.canonical_key.asc())
            )
        )
        .scalars()
        .all()
    )
    weights_res: ExamWeightsResult = await compute_concept_weights(
        session,
        subject_id,
        only_reviewed=True,
        settings=cfg,
    )
    weight_by_cid: Dict[uuid.UUID, ConceptWeightItem] = {
        w.concept_id: w for w in weights_res.concepts
    }
    tagged_items_count = sum(w.n_items for w in weights_res.concepts)
    has_usable_weights = (
        weights_res.total_papers > 0
        and len(weights_res.concepts) > 0
        and sum(w.expected_marks for w in weights_res.concepts) > 0.0
    )

    merged_keys: List[str] = []
    merged_meta: Dict[str, Tuple[Optional[uuid.UUID], str, Optional[str], float, int]] = {}
    for c in subj_concepts:
        ckey = format_concept_key(subject_id, c.canonical_key)
        w_item = weight_by_cid.get(c.id)
        merged_keys.append(ckey)
        merged_meta[ckey] = (
            c.id,
            c.topic,
            (w_item.module if w_item else c.module),
            float(w_item.expected_marks) if w_item else 0.0,
            int(w_item.n_items) if w_item else 0,
        )
    for w_item in weights_res.concepts:
        ckey = format_concept_key(subject_id, w_item.canonical_key)
        if ckey not in merged_meta:
            merged_keys.append(ckey)
            merged_meta[ckey] = (
                w_item.concept_id,
                w_item.topic,
                w_item.module,
                float(w_item.expected_marks),
                int(w_item.n_items),
            )

    if has_usable_weights and merged_keys:
        raw_base = [merged_meta[k][3] for k in merged_keys]
        raw_counts = [merged_meta[k][4] for k in merged_keys]
        shrunk_vals, weights_confidence, _ = apply_adaptive_plan_shrinkage(
            raw_base,
            raw_counts,
            total_papers=weights_res.total_papers,
            tagged_items=tagged_items_count,
            mode=cfg.ADAPTIVE_PLAN_SHRINKAGE_MODE,
            max_k=cfg.ADAPTIVE_PLAN_SHRINKAGE_MAX_K,
            low_conf_min_k=cfg.ADAPTIVE_PLAN_LOW_CONFIDENCE_MIN_K,
        )
        shrunk_by_key = dict(zip(merged_keys, shrunk_vals))
    else:
        weights_confidence = "none"
        shrunk_by_key = {}

    min_events = max(0, int(cfg.ADAPTIVE_PLAN_MIN_EVENTS))
    if not has_usable_weights:
        reliability = "no_weights"
    elif student_events_count < min_events:
        reliability = "insufficient_evidence"
    else:
        reliability = "ok"

    review_threshold = DEFAULT_THRESHOLDS.review_recall_threshold
    concept_items: List[ConceptViewItemResponse] = []
    for ckey in merged_keys:
        c_uuid, display_name, mod_label, _, _ = merged_meta[ckey]
        st_rec = states.get(ckey)
        st_tuple = st_rec.state_tuple if st_rec is not None else None
        has_history = st_rec is not None and st_rec.n_events > 0
        evidence_count = st_rec.n_events if st_rec is not None else 0
        last_practiced_at = (
            datetime.fromtimestamp(st_rec.t_last, tz=timezone.utc)
            if st_rec is not None
            else None
        )

        rec_now = m1_predict_entry(st_tuple, t_now, DEFAULT_PARAMS, DEFAULT_S_MIN)
        p_ex = p_exam(st_tuple, t_now, t_exam, params=DEFAULT_PARAMS, s_min=DEFAULT_S_MIN)
        curve = [
            ForgettingCurvePoint(
                day_offset=d,
                recall=round(
                    m1_predict_entry(
                        st_tuple,
                        t_now + float(d) * SECONDS_PER_DAY,
                        DEFAULT_PARAMS,
                        DEFAULT_S_MIN,
                    ),
                    6,
                ),
            )
            for d in range(0, curve_horizon_days + 1)
        ]
        due_days = _compute_review_due_in_days(
            st_tuple, t_now, curve_horizon_days, review_threshold
        )

        concept_items.append(
            ConceptViewItemResponse(
                concept_id=c_uuid,
                concept_key=ckey,
                display_name=display_name,
                module=mod_label,
                weight=round(shrunk_by_key.get(ckey, 0.0), 6),
                evidence_count=evidence_count,
                last_practiced_at=last_practiced_at,
                predicted_recall_now=round(rec_now, 6),
                p_exam=round(p_ex, 6),
                has_history=has_history,
                forgetting_curve=curve,
                review_due_in_days=due_days,
            )
        )

    return AdaptiveConceptsResponse(
        subject_id=subj.id,
        subject_code=subj.code,
        subject_name=subj.name,
        exam_date=eff_exam_date,
        assumed_exam_date=assumed_exam,
        horizon_days=curve_horizon_days,
        review_threshold=review_threshold,
        reliability=reliability,
        weights_confidence=weights_confidence,
        weights_papers_count=weights_res.total_papers,
        weights_tagged_items_count=tagged_items_count,
        student_events_count=student_events_count,
        concepts=concept_items,
    )
