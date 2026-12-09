"""End-to-end adaptive API smoke test against a running backend + DEV DB.

Requires a DEV database already seeded with ``scripts.seed_demo_student``.
All steps print ``PASS``, ``FAIL``, or ``SKIPPED`` with a clear reason.

Usage:
    cd backend
    python -m scripts.e2e_smoke --base-url http://127.0.0.1:8000 [--with-llm]
"""

import argparse
import asyncio
from dataclasses import dataclass
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Tuple
import uuid

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import Settings, get_settings  # noqa: E402
from app.db.models.answer_event import AnswerEvent  # noqa: E402
from app.db.models.point_transaction import PointTransaction  # noqa: E402
from app.db.models.quiz import QuizQuestion  # noqa: E402
from app.db.models.recommendation_log import RecommendationLog  # noqa: E402
from app.db.models.user import User  # noqa: E402
from app.services import mastery_gamification  # noqa: E402
from scripts.seed_demo_student import DEMO_USER_PASSWORD, assert_dev_database  # noqa: E402


@dataclass
class StepOutcome:
    name: str
    status: str  # "PASS" | "FAIL" | "SKIPPED"
    reason: str


def _has_llm_credentials(settings: Settings) -> bool:
    provider = (settings.LLM_PROVIDER or "").strip().lower()
    if provider == "gemini":
        return bool((settings.GEMINI_API_KEY or "").strip())
    if provider == "groq":
        return bool((settings.GROQ_API_KEY or "").strip())
    return bool((settings.GEMINI_API_KEY or "").strip() or (settings.GROQ_API_KEY or "").strip())


def _is_transient_rate_limit_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(tok in msg for tok in ("429", "rate limit", "rate_limit", "too many requests", "temporarily unavailable", "503"))


async def _with_rate_limit_backoff(
    fn,
    *,
    is_retryable_result=None,
    delays: tuple[float, ...] = (5.0, 12.0, 25.0),
):
    """Execute async smoke call with bounded backoff on 429/rate-limit (smoke-only)."""
    attempt = 0
    while True:
        try:
            res = await fn()
            if is_retryable_result is not None and is_retryable_result(res) and attempt < len(delays):
                await asyncio.sleep(delays[attempt])
                attempt += 1
                continue
            return res
        except Exception as exc:
            if _is_transient_rate_limit_error(exc) and attempt < len(delays):
                await asyncio.sleep(delays[attempt])
                attempt += 1
                continue
            raise


def _print_outcome(out: StepOutcome) -> None:
    print(f"[{out.status}] {out.name}: {out.reason}")


def _read_providers_from_uvicorn_log(
    log_path: Optional[Path],
    start_offset: int,
) -> Tuple[List[str], int]:
    """Read provider names logged in uvicorn stdout since start_offset."""
    if log_path is None or not log_path.exists():
        return [], start_offset
    data = log_path.read_text(encoding="utf-8", errors="replace")
    end_offset = len(data)
    slice_text = data[start_offset:]
    matches = re.findall(r"(?:LLM provider|provider)\s+'([a-zA-Z0-9_-]+)'", slice_text)
    if "falling back to MockLLMProvider" in slice_text and "mock" not in matches:
        matches.append("mock")
    seen: List[str] = []
    for m in matches:
        low = m.lower()
        if low not in seen:
            seen.append(low)
    return seen, end_offset


async def run_smoke(
    *,
    base_url: str,
    email: str,
    password: str,
    subject_code: str,
    with_llm: bool,
    database_url: Optional[str] = None,
    uvicorn_log: Optional[Path] = None,
) -> List[StepOutcome]:
    settings = get_settings()
    db_url = database_url or settings.DATABASE_URL
    assert_dev_database(db_url, i_know_this_is_dev=True, app_env=settings.APP_ENV)

    engine = create_async_engine(db_url, future=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    outcomes: List[StepOutcome] = []

    def record(name: str, status: str, reason: str) -> StepOutcome:
        out = StepOutcome(name=name, status=status, reason=reason)
        outcomes.append(out)
        _print_outcome(out)
        return out

    base = base_url.rstrip("/")

    async with httpx.AsyncClient(base_url=base, timeout=30.0) as client:
        # 1. Login
        token: Optional[str] = None
        user_id: Optional[uuid.UUID] = None
        try:
            r = await client.post(
                "/api/v1/auth/login",
                json={"username_or_email": email, "password": password},
            )
            if r.status_code != 200:
                record("login", "FAIL", f"HTTP {r.status_code}: {r.text}")
                await engine.dispose()
                return outcomes
            body = r.json()
            token = body.get("access_token")
            user_id = uuid.UUID(str(body["user"]["id"]))
            if not token:
                record("login", "FAIL", "Missing access_token in response")
                await engine.dispose()
                return outcomes
            record("login", "PASS", f"Authenticated as {email} (user_id={user_id})")
        except Exception as exc:
            record("login", "FAIL", f"Exception: {exc}")
            await engine.dispose()
            return outcomes

        headers = {"Authorization": f"Bearer {token}"}

        # 2. Features endpoint
        features: Dict[str, Any] = {}
        r_feat = await client.get("/api/v1/adaptive/features", headers=headers)
        expected_keys = {
            "adaptive_plan",
            "mastery_gamification",
            "hint_tutor",
            "concept_targeted_practice",
        }
        if r_feat.status_code != 200 or not expected_keys.issubset(r_feat.json().keys()):
            record("features", "FAIL", f"HTTP {r_feat.status_code}: {r_feat.text}")
            await engine.dispose()
            return outcomes
        features = r_feat.json()
        record("features", "PASS", f"Capabilities={features}")

        # Resolve target subject
        r_subj = await client.get("/api/v1/subjects", headers=headers)
        if r_subj.status_code != 200:
            record("subject_lookup", "FAIL", f"HTTP {r_subj.status_code}: {r_subj.text}")
            await engine.dispose()
            return outcomes
        subj_items = r_subj.json().get("items", [])
        target_subj = next(
            (s for s in subj_items if str(s.get("code", "")).upper() == subject_code.upper()),
            subj_items[0] if subj_items else None,
        )
        if not target_subj:
            record("subject_lookup", "FAIL", f"Subject {subject_code} not found")
            await engine.dispose()
            return outcomes
        subject_id = target_subj["id"]

        async def _count_rec_logs() -> int:
            async with session_factory() as s:
                return int(
                    (
                        await s.execute(
                            select(func.count(RecommendationLog.id)).where(
                                RecommendationLog.user_id == user_id
                            )
                        )
                    ).scalar_one()
                )

        rec_before = await _count_rec_logs()

        # 3. Plan endpoint (demo student MUST exercise scheduler + ok)
        r_plan = await client.get(
            "/api/v1/adaptive/plan",
            params={"subject_id": subject_id, "minutes": 45},
            headers=headers,
        )
        if r_plan.status_code != 200:
            record("plan", "FAIL", f"HTTP {r_plan.status_code}: {r_plan.text}")
        else:
            plan_data = r_plan.json()
            valid_shape = (
                plan_data.get("policy_name") == "scheduler"
                and plan_data.get("reliability") == "ok"
                and plan_data.get("fallback_used") is False
                and len(plan_data.get("items", [])) >= 1
            )
            rec_after = await _count_rec_logs()
            if not valid_shape:
                record(
                    "plan",
                    "FAIL",
                    f"Expected policy=scheduler & reliability=ok & >=1 item, got policy={plan_data.get('policy_name')} reliability={plan_data.get('reliability')} items={len(plan_data.get('items', []))}",
                )
            elif rec_after < rec_before + 1:
                record("plan", "FAIL", "Expected recommendation_log row for /plan call")
            else:
                first = plan_data["items"][0]
                record(
                    "plan",
                    "PASS",
                    f"policy={plan_data['policy_name']} reliability={plan_data['reliability']} items={len(plan_data['items'])} first_item='{first.get('display_name')}' (+{first.get('expected_marks_gained')} marks, {first.get('minutes')}m) rec_log_delta={rec_after - rec_before}",
                )

        # 4. Mastery endpoint (demo student MUST have reliability=ok & numeric projected_score)
        mastery_before: Optional[Dict[str, Any]] = None
        r_mast = await client.get(
            "/api/v1/adaptive/mastery",
            params={"subject_id": subject_id},
            headers=headers,
        )
        if r_mast.status_code != 200:
            record("mastery", "FAIL", f"HTTP {r_mast.status_code}: {r_mast.text}")
        else:
            mastery_before = r_mast.json()
            if (
                mastery_before.get("reliability") != "ok"
                or mastery_before.get("projected_score") is None
                or "streak" not in mastery_before
            ):
                record(
                    "mastery",
                    "FAIL",
                    f"Expected reliability=ok & numeric projected_score, got reliability={mastery_before.get('reliability')} projected={mastery_before.get('projected_score')}",
                )
            else:
                record(
                    "mastery",
                    "PASS",
                    f"reliability={mastery_before['reliability']} projected={mastery_before.get('projected_score')}/{mastery_before.get('available_marks')} xp_today={mastery_before.get('mastery_xp_today')}",
                )

        # 4b. Fresh zero-history user gets fallback with insufficient_evidence
        fresh_suffix = uuid.uuid4().hex[:8]
        fresh_email = f"fresh_{fresh_suffix}@example.com"
        fresh_pass = "FreshUserPass123!"
        r_reg = await client.post(
            "/api/v1/auth/register",
            json={
                "username": f"fresh_{fresh_suffix}",
                "email": fresh_email,
                "password": fresh_pass,
            },
        )
        if r_reg.status_code not in (200, 201):
            record("fresh_user_fallback", "FAIL", f"Register HTTP {r_reg.status_code}: {r_reg.text}")
        else:
            r_flogin = await client.post(
                "/api/v1/auth/login",
                json={"username_or_email": fresh_email, "password": fresh_pass},
            )
            if r_flogin.status_code != 200:
                record("fresh_user_fallback", "FAIL", f"Fresh login HTTP {r_flogin.status_code}")
            else:
                f_headers = {"Authorization": f"Bearer {r_flogin.json()['access_token']}"}
                r_fplan = await client.get(
                    "/api/v1/adaptive/plan",
                    params={"subject_id": subject_id, "minutes": 45},
                    headers=f_headers,
                )
                if r_fplan.status_code != 200:
                    record("fresh_user_fallback", "FAIL", f"Fresh /plan HTTP {r_fplan.status_code}")
                else:
                    fp = r_fplan.json()
                    if fp.get("policy_name") == "fallback" and fp.get("reliability") == "insufficient_evidence":
                        record(
                            "fresh_user_fallback",
                            "PASS",
                            f"Fresh user got policy={fp.get('policy_name')} reliability={fp.get('reliability')} fallback_used={fp.get('fallback_used')}",
                        )
                    else:
                        record(
                            "fresh_user_fallback",
                            "FAIL",
                            f"Expected fallback+insufficient_evidence, got policy={fp.get('policy_name')} reliability={fp.get('reliability')}",
                        )

        # 5. Concepts endpoint
        weakest_concept: Optional[Dict[str, Any]] = None
        r_conc = await client.get(
            "/api/v1/adaptive/concepts",
            params={"subject_id": subject_id},
            headers=headers,
        )
        if r_conc.status_code != 200:
            record("concepts", "FAIL", f"HTTP {r_conc.status_code}: {r_conc.text}")
        else:
            conc_data = r_conc.json()
            conc_list = conc_data.get("concepts", [])
            with_ids = [c for c in conc_list if c.get("concept_id")]
            if not conc_list:
                record("concepts", "FAIL", "Concepts list is empty")
            else:
                weakest_concept = min(
                    with_ids or conc_list, key=lambda c: float(c.get("predicted_recall_now", 1.0))
                )
                record(
                    "concepts",
                    "PASS",
                    f"count={len(conc_list)} weakest='{weakest_concept.get('display_name')}' recall={weakest_concept.get('predicted_recall_now'):.3f}",
                )

        # 6. LLM-dependent steps (only executed when --with-llm AND keys configured)
        if not with_llm:
            record("llm_targeted_practice_generate", "SKIPPED", "--with-llm flag not passed")
            record("llm_hint_ladder", "SKIPPED", "--with-llm flag not passed")
            record("llm_submit_and_mastery_verify", "SKIPPED", "--with-llm flag not passed")
            record("llm_draft_and_triage", "SKIPPED", "--with-llm flag not passed")
        elif not _has_llm_credentials(settings):
            record("llm_targeted_practice_generate", "SKIPPED", "LLM provider API key not configured")
            record("llm_hint_ladder", "SKIPPED", "LLM provider API key not configured")
            record("llm_submit_and_mastery_verify", "SKIPPED", "LLM provider API key not configured")
            record("llm_draft_and_triage", "SKIPPED", "LLM provider API key not configured")
        elif not weakest_concept or not weakest_concept.get("concept_id"):
            record("llm_targeted_practice_generate", "FAIL", "No weakest concept with concept_id found")
            record("llm_hint_ladder", "SKIPPED", "Skipped due to prior failure")
            record("llm_submit_and_mastery_verify", "SKIPPED", "Skipped due to prior failure")
            record("llm_draft_and_triage", "SKIPPED", "Skipped due to prior failure")
        else:
            # Candidate concepts ordered weakest-first; retry once on quality-gate 500 with next concept
            sorted_candidates = sorted(
                with_ids or conc_list, key=lambda c: float(c.get("predicted_recall_now", 1.0))
            )
            chosen_concept = sorted_candidates[0] if sorted_candidates else weakest_concept
            target_cid = uuid.UUID(str(chosen_concept["concept_id"]))
            target_cname = str(chosen_concept.get("display_name") or "")

            def _log_len() -> int:
                if uvicorn_log and uvicorn_log.exists():
                    return len(uvicorn_log.read_text(encoding="utf-8", errors="replace"))
                return 0

            gen_offset = _log_len()
            r_gen = await _with_rate_limit_backoff(
                lambda cid=target_cid, mod=chosen_concept.get("module"): client.post(
                    "/api/v1/exam-practice/generate",
                    json={
                        "subject_id": subject_id,
                        "mode": "MODULE_PRACTICE",
                        "module": mod,
                        "concept_id": str(cid),
                        "question_count": 5,
                    },
                    headers=headers,
                ),
                is_retryable_result=lambda resp: resp.status_code in (429, 503),
            )
            if (
                r_gen.status_code == 500
                and "quality standards" in r_gen.text.lower()
                and len(sorted_candidates) > 1
            ):
                chosen_concept = sorted_candidates[1]
                target_cid = uuid.UUID(str(chosen_concept["concept_id"]))
                target_cname = str(chosen_concept.get("display_name") or "")
                await asyncio.sleep(2.0)
                r_gen = await _with_rate_limit_backoff(
                    lambda cid=target_cid, mod=chosen_concept.get("module"): client.post(
                        "/api/v1/exam-practice/generate",
                        json={
                            "subject_id": subject_id,
                            "mode": "MODULE_PRACTICE",
                            "module": mod,
                            "concept_id": str(cid),
                            "question_count": 5,
                        },
                        headers=headers,
                    ),
                    is_retryable_result=lambda resp: resp.status_code in (429, 503),
                )

            gen_providers, _ = _read_providers_from_uvicorn_log(uvicorn_log, gen_offset)
            gen_provider_str = ",".join(gen_providers) if gen_providers else "unknown"

            if r_gen.status_code != 200:
                record("llm_targeted_practice_generate", "FAIL", f"HTTP {r_gen.status_code} (provider={gen_provider_str}): {r_gen.text}")
                record("llm_hint_ladder", "SKIPPED", "Generation failed")
                record("llm_submit_and_mastery_verify", "SKIPPED", "Generation failed")
                record("llm_draft_and_triage", "SKIPPED", "Generation failed")
            elif "mock" in gen_providers:
                record(
                    "llm_targeted_practice_generate",
                    "FAIL",
                    f"Answered by mock fallback instead of real LLM provider (providers={gen_provider_str})",
                )
                record("llm_hint_ladder", "SKIPPED", "Generation used mock fallback")
                record("llm_submit_and_mastery_verify", "SKIPPED", "Generation used mock fallback")
                record("llm_draft_and_triage", "SKIPPED", "Generation used mock fallback")
            else:
                practice = r_gen.json()
                ct_mode = practice.get("concept_targeting")
                questions = practice.get("questions", [])
                if not questions or ct_mode not in ("targeted", "fallback_module"):
                    record("llm_targeted_practice_generate", "FAIL", f"Invalid targeting/questions (provider={gen_provider_str}): {practice}")
                else:
                    record(
                        "llm_targeted_practice_generate",
                        "PASS",
                        f"practice_id={practice['id']} concept='{target_cname}' targeting={ct_mode} "
                        f"questions={len(questions)} provider={gen_provider_str}",
                    )

                    async with session_factory() as s:
                        events_before = int(
                            (
                                await s.execute(
                                    select(func.count(AnswerEvent.id)).where(
                                        AnswerEvent.user_id == user_id,
                                        AnswerEvent.concept_id == target_cid,
                                    )
                                )
                            ).scalar_one()
                        )
                        rec_before_llm = await _count_rec_logs()
                        q_ids = [uuid.UUID(str(q["id"])) for q in questions]
                        q_rows = list(
                            (await s.execute(select(QuizQuestion).where(QuizQuestion.id.in_(q_ids))))
                            .scalars()
                            .all()
                        )
                        ans_map = {q.id: q.correct_answer for q in q_rows}

                    # Level 1 and Level 2 grounded hint check via server-side question_ref (before grading)
                    await asyncio.sleep(2.0)
                    hint_offset = _log_len()
                    first_q_id = str(questions[0]["id"])
                    stored_ans = (ans_map.get(uuid.UUID(first_q_id)) or "").strip()
                    r_h1 = await _with_rate_limit_backoff(
                        lambda: client.post(
                            "/api/v1/tutor/hint",
                            json={
                                "question_ref": {"source": "exam_practice", "id": first_q_id},
                                "level": 1,
                            },
                            headers=headers,
                        ),
                        is_retryable_result=lambda resp: resp.status_code in (429, 503),
                    )
                    await asyncio.sleep(2.0)
                    r_h2 = await _with_rate_limit_backoff(
                        lambda: client.post(
                            "/api/v1/tutor/hint",
                            json={
                                "question_ref": {"source": "exam_practice", "id": first_q_id},
                                "level": 2,
                            },
                            headers=headers,
                        ),
                        is_retryable_result=lambda resp: resp.status_code in (429, 503),
                    )
                    hint_providers, _ = _read_providers_from_uvicorn_log(uvicorn_log, hint_offset)
                    hint_prov_str = ",".join(hint_providers) if hint_providers else "unknown"
                    if "mock" in hint_providers:
                        record(
                            "llm_hint_ladder",
                            "FAIL",
                            f"Answered by mock fallback instead of real LLM provider (providers={hint_prov_str})",
                        )
                    elif r_h1.status_code != 200 or r_h2.status_code != 200:
                        record(
                            "llm_hint_ladder",
                            "FAIL",
                            f"Hint HTTP statuses L1={r_h1.status_code}, L2={r_h2.status_code} (provider={hint_prov_str})",
                        )
                    else:
                        h1 = r_h1.json()
                        h2 = r_h2.json()
                        h1_text = str(h1.get("hint") or "")
                        leaked_ans = (
                            bool(stored_ans)
                            and len(stored_ans) >= 3
                            and stored_ans.lower() in h1_text.lower()
                        )
                        cits_h1 = h1.get("citations") or []
                        cits_h2 = h2.get("citations") or []
                        hint_ok = (
                            bool(h1.get("grounded"))
                            and bool(h2.get("grounded"))
                            and bool(h1.get("leakage_checked"))
                            and len(cits_h1) >= 1
                            and len(cits_h2) >= 1
                            and not leaked_ans
                        )
                        record(
                            "llm_hint_ladder",
                            "PASS" if hint_ok else "FAIL",
                            f"L1 citations={len(cits_h1)} leaked={leaked_ans} leakage_checked={h1.get('leakage_checked')}; "
                            f"L2 citations={len(cits_h2)} grounded=({h1.get('grounded')},{h2.get('grounded')}) provider={hint_prov_str}",
                        )

                    answers_payload = [
                        {
                            "question_id": str(q["id"]),
                            "answer": ans_map.get(uuid.UUID(str(q["id"])), "True"),
                            "confidence": 4,
                            "hints_used": 1,
                            "response_ms": 4200,
                        }
                        for q in questions
                    ]
                    r_sub = await client.post(
                        f"/api/v1/exam-practice/{practice['id']}/submit",
                        json={"answers": answers_payload},
                        headers=headers,
                    )
                    if r_sub.status_code != 200:
                        record("llm_submit_and_mastery_verify", "FAIL", f"Submit HTTP {r_sub.status_code}: {r_sub.text}")
                    else:
                        # Retry submit-side mastery hook on newly logged event to verify idempotency
                        async with session_factory() as s:
                            new_evts = list(
                                (
                                    await s.execute(
                                        select(AnswerEvent)
                                        .where(
                                            AnswerEvent.user_id == user_id,
                                            AnswerEvent.question_id.in_(q_ids),
                                        )
                                        .order_by(AnswerEvent.created_at.desc())
                                    )
                                )
                                .scalars()
                                .all()
                            )
                            concept_evts_after = int(
                                (
                                    await s.execute(
                                        select(func.count(AnswerEvent.id)).where(
                                            AnswerEvent.user_id == user_id,
                                            AnswerEvent.concept_id == target_cid,
                                        )
                                    )
                                ).scalar_one()
                            )
                            xp_awarded_first = 0
                            xp_awarded_retry = 0
                            if new_evts:
                                for ev in new_evts:
                                    tx_cnt = int(
                                        (
                                            await s.execute(
                                                select(func.count(PointTransaction.id)).where(
                                                    PointTransaction.user_id == user_id,
                                                    PointTransaction.category == "MASTERY",
                                                    PointTransaction.reference_id == ev.id,
                                                )
                                            )
                                        ).scalar_one()
                                    )
                                    assert tx_cnt <= 1, f"Duplicate MASTERY TX for event {ev.id}"
                                    xp_awarded_first += tx_cnt
                                # Retry hook to confirm idempotency
                                await mastery_gamification.on_answer_logged(
                                    s, user_id, new_evts[0], settings=settings
                                )
                                await s.commit()
                                tx_retry = int(
                                    (
                                        await s.execute(
                                            select(func.count(PointTransaction.id)).where(
                                                PointTransaction.user_id == user_id,
                                                PointTransaction.category == "MASTERY",
                                                PointTransaction.reference_id == new_evts[0].id,
                                            )
                                        )
                                    ).scalar_one()
                                )
                                xp_awarded_retry = tx_retry

                        r_mast2 = await client.get(
                            "/api/v1/adaptive/mastery",
                            params={"subject_id": subject_id},
                            headers=headers,
                        )
                        r_plan2 = await client.get(
                            "/api/v1/adaptive/plan",
                            params={"subject_id": subject_id, "minutes": 45},
                            headers=headers,
                        )
                        rec_after_llm = await _count_rec_logs()
                        proj_before = mastery_before.get("projected_score") if mastery_before else None
                        proj_after = r_mast2.json().get("projected_score") if r_mast2.status_code == 200 else None

                        checks_ok = (
                            r_mast2.status_code == 200
                            and r_plan2.status_code == 200
                            and concept_evts_after > events_before
                            and rec_after_llm >= rec_before_llm + 1
                            and xp_awarded_retry <= 1
                        )
                        status_str = "PASS" if checks_ok else "FAIL"
                        record(
                            "llm_submit_and_mastery_verify",
                            status_str,
                            f"concept_events {events_before}->{concept_evts_after}, mastery_tx_rows={xp_awarded_first} (retry={xp_awarded_retry}), rec_log {rec_before_llm}->{rec_after_llm}, projected {proj_before}->{proj_after}",
                        )

                    # Draft 3 bank items for the targeted concept (cap --max-llm-calls 10) & run triage
                    try:
                        from app.services.bank_triage import triage_draft_items
                        from scripts.bank_generate_drafts import generate_drafts_for_subject

                        await asyncio.sleep(2.0)
                        async with session_factory() as s:
                            draft_res = await _with_rate_limit_backoff(
                                lambda: generate_drafts_for_subject(
                                    s,
                                    subject=subject_code,
                                    concept_filter=target_cname,
                                    target_per_concept=3,
                                    max_items=3,
                                    max_llm_calls=10,
                                    seed=42,
                                )
                            )
                            await asyncio.sleep(2.0)
                            triage_res = await _with_rate_limit_backoff(
                                lambda: triage_draft_items(
                                    s,
                                    subject=subject_code,
                                    max_llm_calls=10,
                                    seed=42,
                                )
                            )
                            await s.commit()
                        all_provs = list(
                            dict.fromkeys(
                                (draft_res.get("providers_used") or [])
                                + (triage_res.get("providers_used") or [])
                            )
                        )
                        prov_str = ",".join(all_provs) if all_provs else "unknown"
                        if "mock" in [p.lower() for p in all_provs]:
                            record(
                                "llm_draft_and_triage",
                                "FAIL",
                                f"Answered by mock fallback instead of real LLM provider (providers={prov_str})",
                            )
                        else:
                            draft_ok = draft_res.get("total_captured", 0) >= 1 and sum(
                                (triage_res.get("counts") or {}).values()
                            ) >= 1
                            record(
                                "llm_draft_and_triage",
                                "PASS" if draft_ok else "FAIL",
                                f"concept='{target_cname}' drafts_created={draft_res.get('total_captured')} "
                                f"triage_counts={triage_res.get('counts')} provider={prov_str}",
                            )
                    except Exception as draft_exc:
                        record("llm_draft_and_triage", "FAIL", f"Exception: {draft_exc}")

    await engine.dispose()
    return outcomes


def main() -> int:
    parser = argparse.ArgumentParser(description="E2E smoke check against running PADAM backend + DEV DB.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Running backend base URL.")
    parser.add_argument("--email", default="demo_student_1@demo.padam.invalid", help="Demo account email.")
    parser.add_argument("--password", default=DEMO_USER_PASSWORD, help="Demo account password.")
    parser.add_argument("--subject-code", default="DEMO101", help="Target subject code (default DEMO101).")
    parser.add_argument("--with-llm", action="store_true", help="Run LLM generation + submit checks (when keys set).")
    parser.add_argument("--database-url", default=None, help="Optional override DB URL for assertions.")
    parser.add_argument("--uvicorn-log", default=None, help="Optional uvicorn stdout log path to verify real LLM provider (no mock fallback).")
    args = parser.parse_args()

    try:
        outcomes = asyncio.run(
            run_smoke(
                base_url=args.base_url,
                email=args.email,
                password=args.password,
                subject_code=args.subject_code,
                with_llm=args.with_llm,
                database_url=args.database_url,
                uvicorn_log=Path(args.uvicorn_log) if args.uvicorn_log else None,
            )
        )
    except RuntimeError as exc:
        print(f"SAFETY REFUSAL: {exc}", file=sys.stderr)
        return 1

    failures = [o for o in outcomes if o.status == "FAIL"]
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
