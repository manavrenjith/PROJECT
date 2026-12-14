# Mastery-Based Gamification (`ENABLE_MASTERY_GAMIFICATION`)

> **Status**: Flag-gated (`ENABLE_MASTERY_GAMIFICATION`, default `False`).  
> Existing points, badges, and streaks in `GamificationService` remain unchanged. Mastery gamification is an additive layer built on the M1 learner model (`app.learner.models.bkt_forget`) and the exam-aware scheduler (`app.learner.scheduler`).

---

## 1. Core Principle & Thresholds (`app/learner/rewards.py`)

Rewards track **projected exam score** ($\sum_c w_c \cdot p_{\text{exam}}(c)$) rather than raw click volume. All thresholds live in `RewardThresholds` (`backend/app/learner/rewards.py`):

| Setting / Rule | Default | Description |
|---|---:|---|
| `mastery_xp_scale` | `10.0` | Multiplier converting `weight * delta_p_exam` into integer `MASTERY` XP |
| `daily_xp_cap` (`MASTERY_DAILY_XP_CAP`) | `100` | Maximum `MASTERY` XP awarded per UTC day |
| `review_recall_threshold` | `0.80` | A UTC day is a review day if $\ge 1$ question targeted a concept with predicted recall $< 0.80$ |
| `streak_freeze_interval_days` | `7` | One streak freeze earned per 7 review days |
| `streak_freeze_cap` | `2` | Maximum banked streak freezes held at once |
| `calibration_min_ratings` (`MASTERY_CALIBRATION_WINDOW`) | `20` | Minimum confidence-rated answers (1–5) required before reporting Brier calibration |
| `calibrated_score_threshold` (`MASTERY_CALIBRATED_THRESHOLD`) | `0.80` | Minimum $1 - \text{Brier}$ score over the last 20 rated answers for `CALIBRATED` |
| `CONCEPT_MASTERED` | `m >= 0.90`, `recall >= 0.80`, `n >= 5` | Concept-level mastery evidence threshold |
| `COMEBACK` | `recall < 0.50` -> `>= 0.80` | Post-practice recall dip below 50% recovered to $\ge 80\%$ |
| `MODULE_READY` | `module_share >= 0.70` | Module projected marks $\ge 70\%$ of module available marks |

---

## 2. API Contract: `GET /api/v1/adaptive/mastery`

- **Auth**: Bearer JWT (`get_current_user`).
- **Feature Flag**: Returns `404 Not Found` (`"Mastery gamification is not enabled"`) when `ENABLE_MASTERY_GAMIFICATION=False`.
- **Query Parameters**:
  - `subject_id` (UUID, required): Target subject ID.
  - `exam_date` (YYYY-MM-DD, optional): Target exam date; defaults to `today + 21 days`.
- **Reliability Rules**: Reuses `adaptive_plan` thresholds (`ADAPTIVE_PLAN_MIN_EVENTS = 20` and reviewed PYQ weights check). When `reliability != "ok"` (`"insufficient_evidence"` or `"no_weights"`), `projected_score`, `available_marks`, `projected_share` are `null`, `per_module` is `[]`, and `uncertainty_note` explains why a precise projected score is withheld.

### Example Response (`reliability == "ok"`)

```json
{
  "subject_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "subject_code": "CST401",
  "subject_name": "Artificial Intelligence",
  "exam_date": "2026-12-26",
  "assumed_exam_date": true,
  "reliability": "ok",
  "weights_confidence": "high",
  "student_events_count": 28,
  "min_events_required": 20,
  "projected_score": 68.45,
  "available_marks": 100.0,
  "projected_share": 0.6845,
  "per_module": [
    {
      "module": "Module 1",
      "projected_marks": 16.2,
      "available_marks": 20.0,
      "share": 0.81,
      "concept_count": 4
    },
    {
      "module": "Module 2",
      "projected_marks": 12.1,
      "available_marks": 20.0,
      "share": 0.605,
      "concept_count": 4
    }
  ],
  "uncertainty_note": "Projected score is an M1 recall estimate across 20 syllabus concepts weighted by 4 reviewed PYQ papers (28 logged answers).",
  "streak": {
    "current_streak": 4,
    "freezes_available": 0,
    "freezes_earned": 0,
    "freezes_used": 0,
    "total_review_days": 4
  },
  "mastered_concepts_count": 3,
  "mastery_xp_total": 142,
  "mastery_xp_today": 24,
  "daily_xp_cap": 100,
  "recent_badges": [
    {
      "id": "CONCEPT_MASTERED",
      "name": "Concept Mastered",
      "description": "Reached m >= 0.90 and predicted recall >= 0.80 with at least 5 logged answers on a concept.",
      "rarity": "RARE",
      "unlocked_at": "2026-12-05T14:30:00Z"
    }
  ],
  "calibration": {
    "score": 0.875,
    "rated_count": 20,
    "window_size": 20,
    "is_calibrated": true
  },
  "rated_answers_count": 20,
  "calibration_min_rated": 20
}
```

---

## 3. Anti-Farming Simulation (`simulate_anti_farming`)

### Pre-Stated Expectation (Written Prior to Running Simulation)

For the same total number of answers (`50` answers across `5` days, `10` answers/day, `12` concepts, identical initial M1 states and seed `123`), we expect:
1. **`scheduler_due`** (spread across due/high-value concepts per `plan_day`, `hints_used = 0`) will achieve the **highest** projected-score gain and the **highest** mastery XP (both capped and uncapped).
2. **`repeat_easy`** (repeatedly answering the already-mastered concept `c_00` at `m = 0.90, S = 14d`) will earn **clearly less XP** (near zero after initial saturation) and produce a **clearly smaller** projected-score gain than `scheduler_due`.
3. **`max_hints`** (answering scheduled concepts with `hints_used = 3` every time) will earn **clearly less XP** than `scheduler_due` (damped both by M1's `w_h = 0.5` likelihood tempering and `w_h ** hints_used` credit reduction) and produce a smaller projected-score gain.

### Observed Simulation Results

Run via `app.learner.rewards.simulate_anti_farming()` (`seed = 123`, `12` concepts, total exam marks `100.0`, initial projected score `37.5045`):

#### Regime A: 5 days × 10 answers/day (`50` total answers, daily cap = `100`)

| Strategy | Answers | Correct | XP (Cap Off) | XP (Cap On) | Projected Score Gain |
|---|---:|---:|---:|---:|---:|
| `scheduler_due` | 50 | 30 | **245** | **245** | **+14.6300** |
| `repeat_easy` | 50 | 47 | **3** | **3** | **-0.4247** |
| `max_hints` (`hints=3`) | 50 | 28 | **23** | **23** | **+9.7673** |

#### Regime B: Single-day binge (1 day × 30 answers, daily cap = `100` binds)

| Strategy | Answers | Correct | XP (Cap Off) | XP (Cap On) | Projected Score Gain |
|---|---:|---:|---:|---:|---:|
| `scheduler_due` | 30 | 21 | **215** | **100** | **+9.8774** |
| `repeat_easy` | 30 | 27 | **2** | **2** | **-0.6018** |
| `max_hints` (`hints=3`) | 30 | 21 | **21** | **21** | **+8.2714** |

**Outcome vs expectation**: All three pre-stated expectations hold. Despite answering 47/50 questions correctly, `repeat_easy` earns only `3` XP (98.8% less than `scheduler_due`) and loses `-0.4247` projected marks as unpracticed concepts decay. `max_hints` earns `23` XP (90.6% less than `scheduler_due`) and gains `+9.7673` vs `+14.6300` projected marks. Under the single-day 30-answer binge, the 100/day cap binds on `scheduler_due` (`215` -> `100`), while `repeat_easy` (`2`) and `max_hints` (`21`) remain far below it.
