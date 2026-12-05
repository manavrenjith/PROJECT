"""Mastery-based gamification service (flag-gated by ENABLE_MASTERY_GAMIFICATION).

Provides:
- ``on_answer_logged``: non-blocking, savepoint-isolated hook awarding idempotent
  ``MASTERY`` XP (with daily cap) and evaluating evidence-based mastery badges.
- ``get_mastery_summary``: subject-level projected exam score with reliability
  guards, review-day streak/freezes, calibration, and recent mastery badges.
"""

from datetime import date, datetime, time, timedelta, timezone
import logging
from typing import Dict, List, Optional, Sequence, Tuple
import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.config import Settings, get_settings
from app.db.models.answer_event import AnswerEvent
from app.db.models.badge import Badge, StudentBadge
from app.db.models.concept import Concept
from app.db.models.point_transaction import PointTransaction
from app.db.models.subject import Subject
from app.learner.events import AnswerObs
from app.learner.models.bkt_forget import (
    DEFAULT_PARAMS,
    DEFAULT_S_MIN,
    SECONDS_PER_DAY,
    m1_step_entry,
)
from app.learner.rewards import (
    BADGE_CALIBRATED,
    BADGE_COMEBACK,
    BADGE_CONCEPT_MASTERED,
    BADGE_MODULE_READY,
    DEFAULT_THRESHOLDS,
    RatedAnswer,
    RewardThresholds,
    apply_daily_xp_cap,
    calibration,
    compute_review_streak_from_events,
    count_mastered_concepts,
    evaluate_mastery_badges,
    mastery_xp,
    projected_score,
)
from app.learner.scheduler import DEFAULT_HORIZON_DAYS, ConceptInfo
from app.schemas.adaptive import (
    MasteryBadgeResponse,
    MasteryCalibrationResponse,
    MasteryModuleBreakdownResponse,
    MasteryStreakResponse,
    MasterySummaryResponse,
)
from app.services.adaptive_plan import (
    SubjectNotFoundError,
    apply_adaptive_plan_shrinkage,
    build_concept_states_from_obs,
    format_concept_key,
    load_student_subject_state,
)
from app.services.exam_weights import ConceptWeightItem, compute_concept_weights
from app.services.gamification import get_gamification_service

logger = logging.getLogger("app.services.mastery_gamification")

MASTERY_POINT_CATEGORY = "MASTERY"

MASTERY_BADGES: Tuple[Dict[str, str], ...] = (
    {
        "id": BADGE_CONCEPT_MASTERED,
        "name": "Concept Mastered",
        "description": "Reached m >= 0.90 and predicted recall >= 0.80 with at least 5 logged answers on a concept.",
        "rarity": "RARE",
        "icon": "Award",
    },
    {
        "id": BADGE_COMEBACK,
        "name": "Comeback",
        "description": "Recovered a previously practiced concept from below 50% recall back to 80%+ recall.",
        "rarity": "EPIC",
        "icon": "TrendingUp",
    },
    {
        "id": BADGE_CALIBRATED,
        "name": "Well Calibrated",
        "description": "Achieved strong confidence calibration over your last 20 rated answers.",
        "rarity": "RARE",
        "icon": "Target",
    },
    {
        "id": BADGE_MODULE_READY,
        "name": "Module Ready",
        "description": "Reached at least 70% of projected available marks in a syllabus module.",
        "rarity": "EPIC",
        "icon": "CheckCircle2",
    },
)
MASTERY_BADGE_IDS = {b["id"] for b in MASTERY_BADGES}


def _utc_dt(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _utc_ts(dt: datetime) -> float:
    return float(_utc_dt(dt).timestamp())


def _to_answer_obs(
    ae: AnswerEvent,
    user_id: uuid.UUID,
    canonical_key: Optional[str],
    subj_id: Optional[uuid.UUID],
) -> AnswerObs:
    ckey = format_concept_key(subj_id, canonical_key)
    return AnswerObs(
        student=str(user_id),
        concept=ckey,
        t=_utc_ts(ae.created_at),
        score=max(0.0, min(1.0, float(ae.score))),
        correct=bool(ae.is_correct),
        hints_used=max(0, int(ae.hints_used)),
        source=str(ae.source),
        grader=str(ae.grader),
    )


def _build_thresholds(cfg: Settings) -> RewardThresholds:
    return RewardThresholds(
        daily_xp_cap=max(0, int(cfg.MASTERY_DAILY_XP_CAP)),
        calibration_min_ratings=max(1, int(cfg.MASTERY_CALIBRATION_WINDOW)),
        calibrated_score_threshold=float(cfg.MASTERY_CALIBRATED_THRESHOLD),
    )


async def _ensure_mastery_badges_seeded(session: AsyncSession) -> None:
    """Idempotently seed mastery badge definitions without touching legacy badge catalogue."""
    existing_ids = set(
        (
            await session.execute(
                select(Badge.id).where(Badge.id.in_(list(MASTERY_BADGE_IDS)))
            )
        )
        .scalars()
        .all()
    )
    if len(existing_ids) == len(MASTERY_BADGES):
        return

    now = datetime.now(timezone.utc)
    for b in MASTERY_BADGES:
        if b["id"] in existing_ids:
            continue
        async with session.begin_nested():
            try:
                session.add(
                    Badge(
                        id=b["id"],
                        name=b["name"],
                        description=b["description"],
                        category=MASTERY_POINT_CATEGORY,
                        rarity=b["rarity"],
                        icon=b["icon"],
                        bonus_points=0,
                        criteria_json={"evidence_based": True},
                        created_at=now,
                    )
                )
                await session.flush()
            except IntegrityError:
                pass


async def _unlock_badge_idempotently(
    session: AsyncSession,
    user_id: uuid.UUID,
    badge_id: str,
) -> bool:
    """Insert a StudentBadge row safely without raising on duplicates."""
    existing = (
        await session.execute(
            select(StudentBadge.id).where(
                StudentBadge.user_id == user_id,
                StudentBadge.badge_id == badge_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return False

    bind = session.get_bind()
    dialect = bind.dialect.name if bind is not None else ""
    now = datetime.now(timezone.utc)

    if dialect in ("sqlite", "postgresql"):
        insert_fn = sqlite.insert if dialect == "sqlite" else postgresql.insert
        stmt = (
            insert_fn(StudentBadge)
            .values(
                id=uuid.uuid4(),
                user_id=user_id,
                badge_id=badge_id,
                unlocked_at=now,
                progress_pct=100.0,
            )
            .on_conflict_do_nothing(index_elements=["user_id", "badge_id"])
        )
        res = await session.execute(stmt)
        return (res.rowcount or 0) > 0

    try:
        async with session.begin_nested():
            session.add(
                StudentBadge(
                    user_id=user_id,
                    badge_id=badge_id,
                    unlocked_at=now,
                    progress_pct=100.0,
                )
            )
            await session.flush()
        return True
    except IntegrityError:
        return False


async def _load_subject_concept_weights(
    session: AsyncSession,
    subject_id: uuid.UUID,
    cfg: Settings,
) -> Tuple[List[ConceptInfo], Dict[str, float], str, bool, int, int]:
    """Load concepts + shrunk PYQ weights for a subject, matching adaptive_plan rules."""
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
    weights_res = await compute_concept_weights(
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
    merged_meta: Dict[str, Tuple[Optional[str], float, int]] = {}

    for c in subj_concepts:
        ckey = format_concept_key(subject_id, c.canonical_key)
        w_item = weight_by_cid.get(c.id)
        merged_keys.append(ckey)
        merged_meta[ckey] = (
            (w_item.module if w_item else c.module),
            float(w_item.expected_marks) if w_item else 0.0,
            int(w_item.n_items) if w_item else 0,
        )

    for w_item in weights_res.concepts:
        ckey = format_concept_key(subject_id, w_item.canonical_key)
        if ckey not in merged_meta:
            merged_keys.append(ckey)
            merged_meta[ckey] = (
                w_item.module,
                float(w_item.expected_marks),
                int(w_item.n_items),
            )

    if has_usable_weights and merged_keys:
        raw_base = [merged_meta[k][1] for k in merged_keys]
        raw_counts = [merged_meta[k][2] for k in merged_keys]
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
        uniform_w = min(10.0, 100.0 / float(len(merged_keys))) if merged_keys else 2.5
        shrunk_by_key = {k: uniform_w for k in merged_keys}

    concept_infos = [
        ConceptInfo(
            concept_id=ckey,
            module=merged_meta[ckey][0],
            weight=shrunk_by_key[ckey],
        )
        for ckey in merged_keys
    ]
    return (
        concept_infos,
        shrunk_by_key,
        weights_confidence,
        has_usable_weights,
        weights_res.total_papers,
        tagged_items_count,
    )


async def _get_mastery_xp_today(
    session: AsyncSession,
    user_id: uuid.UUID,
    day_utc: date,
) -> int:
    day_start = datetime.combine(day_utc, time(0, 0, 0, tzinfo=timezone.utc))
    day_end = day_start + timedelta(days=1)
    stmt = select(func.coalesce(func.sum(PointTransaction.points), 0)).where(
        PointTransaction.user_id == user_id,
        PointTransaction.category == MASTERY_POINT_CATEGORY,
        PointTransaction.created_at >= day_start,
        PointTransaction.created_at < day_end,
    )
    val = (await session.execute(stmt)).scalar_one()
    return max(0, int(val or 0))


async def on_answer_logged(
    session: AsyncSession,
    user_id: uuid.UUID,
    answer_event: AnswerEvent,
    *,
    settings: Optional[Settings] = None,
) -> Optional[int]:
    """Award idempotent, daily-capped mastery XP and evaluate mastery badges.

    Safe to call inside any answer submission transaction: gated by
    ``ENABLE_MASTERY_GAMIFICATION`` (default False), savepoint-isolated, and
    swallows/logs any exception so answer submission never fails.
    """
    cfg = settings or get_settings()
    if not cfg.ENABLE_MASTERY_GAMIFICATION:
        return None

    try:
        async with session.begin_nested():
            if answer_event in session.new or answer_event.id is None:
                await session.flush()

            thresholds = _build_thresholds(cfg)
            ev_dt = _utc_dt(answer_event.created_at)
            t_now = float(ev_dt.timestamp())
            t_exam = t_now + float(DEFAULT_HORIZON_DAYS) * SECONDS_PER_DAY

            awarded_xp = 0
            subject_id = answer_event.subject_id
            concept_id = answer_event.concept_id

            concept_infos: List[ConceptInfo] = []
            shrunk_by_key: Dict[str, float] = {}
            if subject_id is not None:
                (
                    concept_infos,
                    shrunk_by_key,
                    _,
                    has_usable_weights,
                    _,
                    _,
                ) = await _load_subject_concept_weights(session, subject_id, cfg)
            else:
                has_usable_weights = False

            if concept_id is not None:
                concept_obj = (
                    await session.execute(
                        select(Concept).where(Concept.id == concept_id)
                    )
                ).scalar_one_or_none()
                ckey = format_concept_key(
                    concept_obj.subject_id if concept_obj is not None else subject_id,
                    concept_obj.canonical_key if concept_obj is not None else None,
                )

                # Load all events for this user & concept ordered chronologically
                c_rows = (
                    await session.execute(
                        select(AnswerEvent)
                        .where(
                            AnswerEvent.user_id == user_id,
                            AnswerEvent.concept_id == concept_id,
                        )
                        .order_by(AnswerEvent.created_at.asc(), AnswerEvent.id.asc())
                    )
                ).scalars().all()

                prior_obs: List[AnswerObs] = []
                for row in c_rows:
                    if row.id == answer_event.id:
                        break
                    prior_obs.append(
                        _to_answer_obs(
                            row,
                            user_id,
                            concept_obj.canonical_key if concept_obj is not None else None,
                            concept_obj.subject_id if concept_obj is not None else subject_id,
                        )
                    )

                prior_states = build_concept_states_from_obs(
                    prior_obs, params=DEFAULT_PARAMS, s_min=DEFAULT_S_MIN
                )
                before_rec = prior_states.get(ckey)
                before_state = before_rec.state_tuple if before_rec is not None else None

                after_state = m1_step_entry(
                    before_state,
                    t_now,
                    max(0.0, min(1.0, float(answer_event.score))),
                    max(0, int(answer_event.hints_used)),
                    params=DEFAULT_PARAMS,
                    s_min=DEFAULT_S_MIN,
                )

                weight = shrunk_by_key.get(ckey, 2.5)
                candidate_xp = mastery_xp(
                    before_state,
                    after_state,
                    weight,
                    max(0, int(answer_event.hints_used)),
                    t_now,
                    t_exam,
                    is_correct=bool(answer_event.is_correct),
                    params=DEFAULT_PARAMS,
                    s_min=DEFAULT_S_MIN,
                    scale=thresholds.mastery_xp_scale,
                )

                awarded_today = await _get_mastery_xp_today(session, user_id, ev_dt.date())
                capped_xp = apply_daily_xp_cap(
                    candidate_xp, awarded_today, daily_cap=thresholds.daily_xp_cap
                )

                if capped_xp > 0:
                    gam_svc = get_gamification_service()
                    topic_label = concept_obj.topic if concept_obj is not None else "concept"
                    awarded_xp, _ = await gam_svc.record_points(
                        user_id=user_id,
                        category=MASTERY_POINT_CATEGORY,
                        points=capped_xp,
                        reference_id=answer_event.id,
                        description=f"Mastery XP for {topic_label}",
                        db=session,
                    )

            # Evaluate pure mastery badges
            await _ensure_mastery_badges_seeded(session)

            subj_states_raw: Dict[str, Tuple[float, float, float]] = {}
            subj_counts: Dict[str, int] = {}
            events_by_concept: Dict[str, List[AnswerObs]] = {}
            module_breakdown = {}

            if subject_id is not None:
                subj_rows = (
                    await session.execute(
                        select(AnswerEvent, Concept)
                        .outerjoin(Concept, AnswerEvent.concept_id == Concept.id)
                        .where(
                            AnswerEvent.user_id == user_id,
                            AnswerEvent.subject_id == subject_id,
                        )
                        .order_by(AnswerEvent.created_at.asc(), AnswerEvent.id.asc())
                    )
                ).all()
                all_obs: List[AnswerObs] = []
                for ae_row, c_row in subj_rows:
                    obs = _to_answer_obs(
                        ae_row,
                        user_id,
                        c_row.canonical_key if c_row is not None else None,
                        c_row.subject_id if c_row is not None else ae_row.subject_id,
                    )
                    all_obs.append(obs)
                    events_by_concept.setdefault(obs.concept, []).append(obs)

                states_rec = build_concept_states_from_obs(
                    all_obs, params=DEFAULT_PARAMS, s_min=DEFAULT_S_MIN
                )
                subj_states_raw = {k: v.state_tuple for k, v in states_rec.items()}
                subj_counts = {k: v.n_events for k, v in states_rec.items()}
                if has_usable_weights and concept_infos:
                    _, module_breakdown = projected_score(
                        subj_states_raw,
                        concept_infos,
                        t_now,
                        t_exam,
                        params=DEFAULT_PARAMS,
                        s_min=DEFAULT_S_MIN,
                    )

            rated_rows = (
                await session.execute(
                    select(AnswerEvent)
                    .where(
                        AnswerEvent.user_id == user_id,
                        AnswerEvent.confidence.isnot(None),
                    )
                    .order_by(AnswerEvent.created_at.asc(), AnswerEvent.id.asc())
                )
            ).scalars().all()
            rated_answers = [
                RatedAnswer(
                    confidence=r.confidence,
                    is_correct=bool(r.is_correct),
                    t=_utc_ts(r.created_at),
                )
                for r in rated_rows
            ]

            earned_badge_ids = evaluate_mastery_badges(
                states=subj_states_raw,
                event_counts=subj_counts,
                events_by_concept=events_by_concept,
                module_breakdown=module_breakdown,
                rated_events=rated_answers,
                t_now=t_now,
                params=DEFAULT_PARAMS,
                s_min=DEFAULT_S_MIN,
                thresholds=thresholds,
            )
            for b_id in earned_badge_ids:
                await _unlock_badge_idempotently(session, user_id, b_id)

            return awarded_xp
    except Exception as exc:
        logger.warning(
            "Mastery gamification hook failed for user=%s event=%s: %s",
            user_id,
            getattr(answer_event, "id", None),
            exc,
            exc_info=True,
        )
        return None


async def get_mastery_summary(
    session: AsyncSession,
    user_id: uuid.UUID,
    subject_id: uuid.UUID,
    *,
    exam_date: Optional[date] = None,
    now: Optional[datetime] = None,
    settings: Optional[Settings] = None,
) -> MasterySummaryResponse:
    """Build the subject mastery summary with projected exam score and reliability guards."""
    cfg = settings or get_settings()
    thresholds = _build_thresholds(cfg)

    subj = (
        await session.execute(select(Subject).where(Subject.id == subject_id))
    ).scalar_one_or_none()
    if subj is None:
        raise SubjectNotFoundError(f"Subject {subject_id} not found")

    now_dt = _utc_dt(now or datetime.now(timezone.utc))
    t_now = float(now_dt.timestamp())

    if exam_date is None:
        assumed_exam = True
        eff_exam_date = (now_dt + timedelta(days=int(DEFAULT_HORIZON_DAYS))).date()
        t_exam = t_now + float(DEFAULT_HORIZON_DAYS) * SECONDS_PER_DAY
    else:
        assumed_exam = False
        eff_exam_date = exam_date
        exam_dt = datetime.combine(exam_date, time(23, 59, 59, tzinfo=timezone.utc))
        t_exam = float(exam_dt.timestamp())

    states_rec, student_events_count = await load_student_subject_state(
        session, user_id, subject_id
    )
    raw_states = {ckey: rec.state_tuple for ckey, rec in states_rec.items()}
    event_counts = {ckey: rec.n_events for ckey, rec in states_rec.items()}

    (
        concept_infos,
        _,
        weights_confidence,
        has_usable_weights,
        weights_papers_count,
        tagged_items_count,
    ) = await _load_subject_concept_weights(session, subject_id, cfg)

    min_events = max(0, int(cfg.ADAPTIVE_PLAN_MIN_EVENTS))
    if not has_usable_weights:
        reliability = "no_weights"
    elif student_events_count < min_events:
        reliability = "insufficient_evidence"
    else:
        reliability = "ok"

    projected_val: Optional[float] = None
    available_val: Optional[float] = None
    projected_share_val: Optional[float] = None
    per_module_items: List[MasteryModuleBreakdownResponse] = []

    if reliability == "no_weights":
        uncertainty_note = (
            "No reviewed PYQ concept weights are available for this subject yet, "
            "so a weighted projected exam score cannot be computed."
        )
    elif reliability == "insufficient_evidence":
        uncertainty_note = (
            f"Only {student_events_count} answer events recorded in this subject "
            f"(minimum {min_events} required for a reliable projected exam score). "
            "Keep practicing to unlock your projection."
        )
    else:
        total_proj, mod_map = projected_score(
            raw_states,
            concept_infos,
            t_now,
            t_exam,
            params=DEFAULT_PARAMS,
            s_min=DEFAULT_S_MIN,
        )
        total_avail = sum(ci.weight for ci in concept_infos)
        projected_val = round(total_proj, 2)
        available_val = round(total_avail, 2)
        projected_share_val = round(total_proj / total_avail, 4) if total_avail > 0.0 else 0.0
        per_module_items = [
            MasteryModuleBreakdownResponse(
                module=mod.module,
                projected_marks=round(mod.projected_marks, 2),
                available_marks=round(mod.available_marks, 2),
                share=round(mod.share, 4),
                concept_count=mod.concept_count,
            )
            for mod in sorted(mod_map.values(), key=lambda m: m.module)
        ]
        if weights_confidence == "low":
            uncertainty_note = (
                f"Projected score is an M1 recall estimate using {weights_papers_count} reviewed PYQ papers "
                f"({tagged_items_count} tagged items); PYQ weight confidence is low so shrinkage toward uniform was applied."
            )
        else:
            uncertainty_note = (
                f"Projected score is an M1 recall estimate across {len(concept_infos)} syllabus concepts "
                f"weighted by {weights_papers_count} reviewed PYQ papers ({student_events_count} logged answers)."
            )

    # Streak & calibration across the student's AnswerEvents
    user_event_rows = (
        await session.execute(
            select(AnswerEvent, Concept)
            .outerjoin(Concept, AnswerEvent.concept_id == Concept.id)
            .where(AnswerEvent.user_id == user_id)
            .order_by(AnswerEvent.created_at.asc(), AnswerEvent.id.asc())
        )
    ).all()

    user_obs: List[AnswerObs] = []
    rated_answers: List[RatedAnswer] = []
    for ae_row, c_row in user_event_rows:
        user_obs.append(
            _to_answer_obs(
                ae_row,
                user_id,
                c_row.canonical_key if c_row is not None else None,
                c_row.subject_id if c_row is not None else ae_row.subject_id,
            )
        )
        if ae_row.confidence is not None:
            rated_answers.append(
                RatedAnswer(
                    confidence=ae_row.confidence,
                    is_correct=bool(ae_row.is_correct),
                    t=_utc_ts(ae_row.created_at),
                )
            )

    streak_st = compute_review_streak_from_events(
        user_obs,
        as_of_date=now_dt.date(),
        recall_threshold=thresholds.review_recall_threshold,
        freeze_interval=thresholds.streak_freeze_interval_days,
        max_freezes=thresholds.streak_freeze_cap,
        params=DEFAULT_PARAMS,
        s_min=DEFAULT_S_MIN,
    )

    mastered_count = count_mastered_concepts(
        raw_states,
        event_counts,
        t_now,
        params=DEFAULT_PARAMS,
        s_min=DEFAULT_S_MIN,
        thresholds=thresholds,
    )

    cal_score = calibration(
        rated_answers,
        n=thresholds.calibration_min_ratings,
        confidence_scale="1_to_5",
    )
    cal_resp: Optional[MasteryCalibrationResponse] = None
    if cal_score is not None:
        cal_resp = MasteryCalibrationResponse(
            score=round(cal_score, 4),
            rated_count=len(rated_answers),
            window_size=thresholds.calibration_min_ratings,
            is_calibrated=cal_score >= thresholds.calibrated_score_threshold,
        )

    mastery_xp_total = max(
        0,
        int(
            (
                await session.execute(
                    select(func.coalesce(func.sum(PointTransaction.points), 0)).where(
                        PointTransaction.user_id == user_id,
                        PointTransaction.category == MASTERY_POINT_CATEGORY,
                    )
                )
            ).scalar_one()
            or 0
        ),
    )
    mastery_xp_today = await _get_mastery_xp_today(session, user_id, now_dt.date())

    badge_rows = (
        await session.execute(
            select(StudentBadge)
            .options(joinedload(StudentBadge.badge))
            .where(StudentBadge.user_id == user_id)
            .order_by(StudentBadge.unlocked_at.desc())
            .limit(10)
        )
    ).scalars().all()
    recent_badges = [
        MasteryBadgeResponse(
            id=sb.badge_id,
            name=sb.badge.name if sb.badge else sb.badge_id,
            description=sb.badge.description if sb.badge else "",
            rarity=sb.badge.rarity if sb.badge else "COMMON",
            unlocked_at=sb.unlocked_at,
        )
        for sb in badge_rows
    ]

    return MasterySummaryResponse(
        subject_id=subj.id,
        subject_code=subj.code,
        subject_name=subj.name,
        exam_date=eff_exam_date,
        assumed_exam_date=assumed_exam,
        reliability=reliability,
        weights_confidence=weights_confidence,
        student_events_count=student_events_count,
        min_events_required=min_events,
        projected_score=projected_val,
        available_marks=available_val,
        projected_share=projected_share_val,
        per_module=per_module_items,
        uncertainty_note=uncertainty_note,
        streak=MasteryStreakResponse(
            current_streak=streak_st.current_streak,
            freezes_available=streak_st.freezes_available,
            freezes_earned=streak_st.freezes_earned,
            freezes_used=streak_st.freezes_used,
            total_review_days=streak_st.total_review_days,
        ),
        mastered_concepts_count=mastered_count,
        mastery_xp_total=mastery_xp_total,
        mastery_xp_today=mastery_xp_today,
        daily_xp_cap=thresholds.daily_xp_cap,
        recent_badges=recent_badges,
        calibration=cal_resp,
        rated_answers_count=len(rated_answers),
        calibration_min_rated=thresholds.calibration_min_ratings,
    )
