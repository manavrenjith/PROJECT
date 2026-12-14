# Adaptive Study Plan Integration (`app.services.adaptive_plan`)

This document describes the gated, single-student exam-aware study plan integration connecting stored `answer_events` and reviewed PYQ concept weights (`exam_weights`) to the pure M1 learner state builder and greedy scheduler (`app.learner.scheduler`).

---

## 1. Data Flow (`answer_events` → Plan → `recommendation_log`)

1. **Load student answer history**: `load_student_subject_state` queries `answer_events` outer-joined with `concepts` for `(user_id, subject_id)`, ordered deterministically by `(created_at ASC, id ASC)`.
2. **Concept key & event normalization**: Each row is converted to `AnswerObs` using the exact same concept key convention as `app/learner/db.py` (`{subject_id}:{canonical_key}` or `{subject_id}:__unmapped__`), score clamped to `[0.0, 1.0]`, `correct = bool(is_correct)`, `hints_used = max(0, int(hints_used))`, and UTC epoch timestamp.
3. **Pure M1 replay**: `build_concept_states_from_obs` sorts with `app.learner.replay.sort_student_events` and replays events sequentially through `BktForgetPredictor` (`DEFAULT_PARAMS`, `DEFAULT_S_MIN`) to yield per-concept `(m, S, t_last, n_events)`. Concepts with zero prior events fall back to the M1 prior (`p_init`, `S0`, `days_since_last_practice = None`) inside `plan_day`. See [LEARNER_MODEL.md](file:///d:/adaptive%20tutor%204th%20year/PROJECT/docs/LEARNER_MODEL.md) for the exact M1 equations.
4. **Exam weights & empirical-Bayes shrinkage**: `compute_concept_weights` (`app.services.exam_weights`) provides module-smoothed expected marks per paper (`expected_marks`), distinct paper counts (`n_papers_observed`), and tagged item counts (`n_items`) from reviewed `pyq_items`.
   - `apply_adaptive_plan_shrinkage` applies `P5e`'s empirical-Bayes Dirichlet-multinomial shrinkage strength `k_hat` bounded to `[0, ADAPTIVE_PLAN_SHRINKAGE_MAX_K]` (see [SCHEDULER.md](file:///d:/adaptive%20tutor%204th%20year/PROJECT/docs/SCHEDULER.md)) and preserves total expected marks.
   - **Low-confidence rule**: If `total_papers < 3` or `tagged_items < 10`, `weights_confidence` is marked `"low"` and stronger shrinkage toward uniform is applied:
     `k_eff = min(ADAPTIVE_PLAN_SHRINKAGE_MAX_K, max(2 * k_hat, float(tagged_items), ADAPTIVE_PLAN_LOW_CONFIDENCE_MIN_K))`.
5. **Exam date & horizon**: Student profiles and curriculum tables do not currently store exam dates. When the optional `exam_date` query parameter is omitted, the scheduler uses its `21`-day default horizon (`assumed_exam_date = true`).
6. **Greedy scheduling & deterministic explanation**: `plan_day` maximizes expected exam marks gained per minute of `minutes_budget` (see [SCHEDULER.md](file:///d:/adaptive%20tutor%204th%20year/PROJECT/docs/SCHEDULER.md)), truncated to `ADAPTIVE_PLAN_MAX_ITEMS`. Each item's `reason` is formatted deterministically from its numerical state (`days_since_last_practice`, `predicted_recall_now`, `evidence_count`, `weight`, `weight_papers_count`, `weight_items_count`, `p_exam_before`, `p_exam_after`, `expected_marks_gained`, `minutes`) — never by an LLM.
7. **Non-blocking audit logging**: Every generated plan writes one row to `recommendation_log` inside a savepoint (`log_recommendation`), logging and swallowing any write error so caller responses never fail. No writes are performed on any existing table.

---

## 2. Fallback Rules & Why They Exist

The scheduler is **not** presented as reliable when evidence or exam-weight coverage is missing:

| Condition | `reliability` | `fallback_used` | `policy_name` | Behaviour |
|---|---|---|---|---|
| `arm == "control"` | `"ok"` / `"insufficient_evidence"` / `"no_weights"` | `true` | `"fallback"` | Wraps existing `AdaptiveLearningService.get_recommendations` |
| No reviewed PYQs or zero total marks | `"no_weights"` (`weights_confidence="none"`) | `true` | `"fallback"` | Wraps existing `AdaptiveLearningService.get_recommendations` |
| `student_events_count < ADAPTIVE_PLAN_MIN_EVENTS` (default `20`) | `"insufficient_evidence"` | `true` | `"fallback"` | Wraps existing `AdaptiveLearningService.get_recommendations` |
| `arm == "treatment"` with usable weights and `>= 20` events | `"ok"` | `false` | `"scheduler"` | Runs M1 + `plan_day` scheduler |

Why: Below ~20 observations in a subject, per-concept M1 states are dominated by the generic prior, and without reviewed PYQ weights the scheduler reduces to ungrounded uniform guesses. Falling back ensures cold-start users receive the existing deterministic curriculum recommender instead of overconfident mark-gain estimates.

---

## 3. Configuration Flags (`app/core/config.py`)

| Flag | Default | Purpose |
|---|---|---|
| `ENABLE_ADAPTIVE_PLAN` | `False` | Master feature flag; endpoint returns `404` when `False` |
| `ADAPTIVE_PLAN_MIN_EVENTS` | `20` | Minimum subject `answer_events` before scheduler output is considered reliable |
| `ADAPTIVE_PLAN_DEFAULT_MINUTES` | `45` | Default study budget in minutes when `minutes` query param is omitted |
| `ADAPTIVE_PLAN_MAX_ITEMS` | `8` | Maximum items returned in a single plan |
| `ADAPTIVE_PLAN_SHRINKAGE_MODE` | `"empirical_bayes"` | `"empirical_bayes"` (`P5e` dispersion rule) or `"fixed"` |
| `ADAPTIVE_PLAN_SHRINKAGE_MAX_K` | `64.0` | Upper bound on empirical-Bayes `k` (or fixed `k` when mode is `"fixed"`) |
| `ADAPTIVE_PLAN_LOW_CONFIDENCE_MIN_K` | `16.0` | Minimum shrinkage pseudo-count when `weights_confidence == "low"` |

---

## 4. Endpoint Contract & Experiment Arm Behaviour

- **Route**: `GET /api/v1/adaptive/plan` (mounted under the existing `/api/v1/adaptive` router with `Depends(get_current_user)`).
- **Query params**:
  - `subject_id` (required `UUID`)
  - `minutes` (optional `float`, `(0, 360]`, defaults to `ADAPTIVE_PLAN_DEFAULT_MINUTES`)
  - `exam_date` (optional `YYYY-MM-DD`, defaults to 21-day horizon with `assumed_exam_date = true`)
- **Flag & Experiment Arm Behaviour**:
  - When `ENABLE_ADAPTIVE_PLAN` is `False`: returns `404 Not Found` immediately (no `recommendation_log` write, no `experiment_assignments` write).
  - When `ENABLE_ADAPTIVE_PLAN` is `True`: calls `experiments.get_effective_arm(..., experiment="adaptive_study_plan_v1", default_arm="treatment")`:
    - When `ENABLE_ADAPTIVE_EXPERIMENTS` is `False`: `default_arm="treatment"` applies to every caller.
    - When `ENABLE_ADAPTIVE_EXPERIMENTS` is `True`: `"control"` returns the wrapped legacy `AdaptiveLearningService` recommendations; `"treatment"` runs the exam-aware scheduler (subject to the reliability fallback rules above).

### Example Response (`200 OK`)

```json
{
  "subject_id": "11111111-1111-1111-1111-111111111111",
  "subject_code": "CST401",
  "subject_name": "Artificial Intelligence",
  "minutes_budget": 45.0,
  "minutes_used": 16.0,
  "total_expected_marks_gained": 2.418,
  "exam_date": "2026-12-26",
  "assumed_exam_date": true,
  "weights_confidence": "high",
  "weights_papers_count": 3,
  "weights_tagged_items_count": 15,
  "student_events_count": 24,
  "reliability": "ok",
  "fallback_used": false,
  "arm": "treatment",
  "policy_name": "scheduler",
  "parameters_version": "m1_default_v1+p5e_eb_v1",
  "reason": null,
  "items": [
    {
      "concept_id": "22222222-2222-2222-2222-222222222222",
      "concept_key": "11111111-1111-1111-1111-111111111111:a star search",
      "display_name": "A Star Search",
      "module": "Module 2",
      "activity_name": "QUIZ_4",
      "minutes": 8.0,
      "expected_marks_gained": 1.352,
      "p_exam_before": 0.412,
      "p_exam_after": 0.5472,
      "predicted_recall_now": 0.581,
      "days_since_last_practice": 6.0,
      "weight": 10.0,
      "evidence_count": 5,
      "weight_papers_count": 3,
      "weight_items_count": 4,
      "reason": "A Star Search was last practiced 6.0 days ago with 58% recall now (5 events; weight 10.0 marks from 3 papers/4 items); a 8-minute quiz 4 lifts exam recall from 41% to 55% (+1.35 expected marks)."
    }
  ]
}
```

---

## 5. Recommendation Logging & Outcome Linkage

Table `recommendation_log` records one row per generated plan with **only**:
`id`, `user_id`, `subject_id`, `generated_at`, `arm`, `policy_name` (`scheduler` | `fallback`), `reliability`, `weights_confidence`, `assumed_exam_date`, `parameters_version`, and `plan_json`.

`answer_events` and all existing request/response shapes are untouched. Linking logged recommendations to subsequent student practice outcomes is performed **post-hoc in offline analysis** by matching `(user_id, subject_id)` and concept keys across time windows `[generated_at, generated_at + Δt]`.

---

## 6. Per-Concept View Endpoint (`GET /api/v1/adaptive/concepts`)

Gated by the same `ENABLE_ADAPTIVE_PLAN` flag (`404` when off; read-only, writes zero rows to `recommendation_log` or any table).

### Request
`GET /api/v1/adaptive/concepts?subject_id=<uuid>&exam_date=YYYY-MM-DD` (`exam_date` optional; defaults to `today + 21 days`).

### Example Response

```json
{
  "subject_id": "11111111-1111-1111-1111-111111111111",
  "subject_code": "CST401",
  "subject_name": "Artificial Intelligence",
  "exam_date": "2026-12-27",
  "assumed_exam_date": true,
  "horizon_days": 21,
  "review_threshold": 0.8,
  "reliability": "ok",
  "weights_confidence": "high",
  "weights_papers_count": 3,
  "weights_tagged_items_count": 16,
  "student_events_count": 24,
  "concepts": [
    {
      "concept_id": "22222222-2222-2222-2222-222222222222",
      "concept_key": "11111111-1111-1111-1111-111111111111:a star search",
      "display_name": "A Star Search",
      "module": "Module 2",
      "weight": 10.0,
      "evidence_count": 5,
      "last_practiced_at": "2026-12-03T10:00:00Z",
      "predicted_recall_now": 0.8421,
      "p_exam": 0.7104,
      "has_history": true,
      "forgetting_curve": [
        {"day_offset": 0, "recall": 0.8421},
        {"day_offset": 1, "recall": 0.8295}
      ],
      "review_due_in_days": 3.45
    }
  ]
}
```

---

## 7. Explicitly Not Done Yet

- **No fitted per-student or pooled M1 parameters**: Uses `DEFAULT_PARAMS` from `app.learner.models.bkt_forget`.
- **No question-bank item serving**: Items name activity templates (`QUICK_REVIEW_2`, `QUIZ_3`, `QUIZ_4`), not concrete `question_bank_items`.
- **No frontend UI**: Backend-only gated API.
- **No online outcome linkage**: `answer_events` does not carry a `recommendation_log_id` foreign key.
