# PADAM Adaptive Study Plan Pilot Protocol

> **STATUS: TEMPLATE — TO BE COMPLETED AND FROZEN BEFORE THE PILOT STARTS.**
> No field below authorizes live data collection on students until institutional review / consent requirements in Section 7 are completed and signed off.

---

## 1. Hypotheses

1. **H1 (Primary — Learning Gain on Delayed Held-Out Assessment)**: Students randomized to the exam-aware adaptive plan (`treatment`, `adaptive_study_plan_v1`) score higher on a delayed held-out test composed of frozen reviewed items than control students (`control`) receiving the existing standard recommender.
2. **H2 (Concept Retention)**: Students in `treatment` retain higher predicted recall on previously practised concepts over multi-day intervals than students in `control`.
3. **H3 (Recommendation Adherence)**: Students in `treatment` follow recommended concepts (`answer_events` logged within 48 hours of recommendation generation) at a higher rate than students in `control`.

---

## 2. Outcomes

- **Primary Outcome**: Mean score on the delayed held-out post-test administered after the pilot window using frozen reviewed bank items (see `docs/QUESTION_BANK.md`).
  - *Why this outcome*: Measures transfer and delayed retention on unseen items rather than immediate in-practice guessing or hint-assisted recall.
  - *Weaker Fallback Primary Outcome (if held-out bank items are not ready)*: Accuracy on a standardized final practice session of non-held-out reviewed items. **Label explicitly as weaker** in any report because exposure during practice may inflate accuracy without proving transfer.
- **Secondary Outcomes**:
  1. Recommendation follow-through rate (share of recommended concepts with >= 1 `AnswerEvent` within 48 hours of plan generation — observational association by concept and window; does not independently establish causation).
  2. Active study days per enrolled student.
  3. Total answers per enrolled student.
  4. Confidence calibration (Brier-based calibration over confidence-rated answers).
  5. Hint usage rate (`hints_used > 0` share and mean level used).

---

## 3. Experimental Design & Parity

- **Randomization Unit**: Student-level deterministic hash assignment at enrolment via `ExperimentAssignment` on experiment `adaptive_study_plan_v1` (50/50 split between `control` and `treatment` by default).
- **Blocking / Stratification (Recommended)**: If cohorts span distinct semesters, branches, or lab sections (`branch`, `semester`), freeze balanced enrolment logs per stratum before unblinding.
- **Arm Comparison & Factor Isolation**:
  - **Differing factor**: `treatment` sees the M1 + exam-weight greedy scheduler (`policy_name = "scheduler"`, when `>= 20` events and weights exist) on `/adaptive`; `control` sees `AdaptiveLearningService` standard recommendations (`policy_name = "fallback"`).
  - **Held constant**: Same quiz/exam-practice generation engine, same content corpus, same optional hint tutor (`ENABLE_HINT_TUTOR`), and same mastery gamification layer (`ENABLE_MASTERY_GAMIFICATION`), unless gamification itself is explicitly designated as a separate study factor.

---

## 4. Delayed Test Administration

- Administered on paper or supervised classroom form drawn exclusively from frozen `HELD_OUT` items produced via `backend/scripts/bank_freeze_heldout.py`.
- Staff transcribe graded item responses into a CSV using de-identified pseudonyms matching `student_hash`:

```csv
student_pseudonym,item_id,correct
8f3a9c...,heldout_01,1
8f3a9c...,heldout_02,0
```

- Accepted `correct` encodings: `1` / `0`, `true` / `false`, or partial-credit float in `[0.0, 1.0]`.

---

## 5. Pre-Specified Statistical Analysis Plan

Frozen prior to inspecting outcome differences by arm:

1. **Primary Test**: Two-sided permutation test (`5000` permutations) on arm difference in mean delayed-test score (`mean(treatment) - mean(control)`), paired with a stratified nonparametric bootstrap 95% confidence interval (`2000` resamples).
2. **Intention-to-Treat (ITT) & Attrition**:
   - Report enrolment, delayed-test completion, dropout count, and attrition rate separately for each arm.
   - **Primary ITT rule**: Analyze all enrolled/assigned students by assigned arm, scoring missing delayed-test dropouts conservatively as `0.0` alongside a complete-case sensitivity analysis.
3. **Secondary Covariate Adjustment**: OLS ANCOVA adjusting complete-case outcomes for centred baseline logged `answer_events` count.
4. **Exclusions (Fixed Before Unblinding)**:
   - Exclude synthetic demo accounts (`@demo.padam.invalid`, excluded by default in `pilot_export.py`).
   - Exclude staff/admin accounts (`User.role != "student"`).
   - Exclude pilot coordinator test accounts created prior to `[PILOT_START_TIMESTAMP]` (to be filled in before launch).
5. **Multiplicity**: Exactly **one** primary outcome is designated above (`H1`); secondary outcomes (`H2`, `H3`, engagement metrics) are reported as exploratory without family-wise significance claims.
6. **Reporting Commitment**: Null and negative arm differences will be reported verbatim alongside confidence intervals and attrition rates.

---

## 6. Sample Size & Minimum Detectable Effect (MDE)

Computed via two-sample normal approximation (`alpha = 0.05` two-sided, `power = 0.80`) using `backend/scripts/pilot_analyze.py`. Because true post-test standard deviation is unknown prior to data collection, `assumed_sd` is explicitly an **assumption**:

| `n_per_arm` | Assumed SD = `0.12` | Assumed SD = `0.18` | Assumed SD = `0.25` | Cohen's *d* |
|---:|---:|---:|---:|---:|
| `10` | `0.1503` | `0.2255` | `0.3132` | `1.25` |
| `20` | `0.1063` | `0.1595` | `0.2215` | `0.89` |
| `40` | `0.0752` | `0.1128` | `0.1566` | `0.63` |

Interpretation: A small feasibility pilot (`n = 10–20` per arm) can only detect large differences (`d >= 0.89–1.25`); non-significant results in small cohorts are expected underpowered null findings rather than proof of zero effect.

---

## 7. Data Handling, Ethics & Consent Checklist

- **Pseudonymisation**: All research CSV exports use `hash_student_id(user_id, LEARNER_HASH_SALT)` (one-way salted SHA-256). Raw student names, emails, usernames, and raw user UUIDs are stripped prior to analysis.
- **Retention**: `[RETENTION_PERIOD_DAYS — e.g. 180 days post-course completion]` in `[SECURE_STORAGE_LOCATION]`; raw identifying mapping (if staff administer paper delayed tests) is destroyed once linked to `student_pseudonym`.

### Ethics and Consent Checklist (Complete Before Launch)
> **Important**: Institutional approval and documented student consent **must be obtained by the team** before collecting student data for research or publication. This protocol template does not imply that ethics approval currently exists.

- [ ] Obtain formal institutional review / ethics committee approval for human-subjects educational evaluation (`[APPROVAL_ID / DATE]`).
- [ ] Prepare and distribute plain-language Informed Consent form explaining randomization, data collected, and non-impact on official course grades (`[CONSENT_TEXT_PLACEHOLDER: "Your participation in the adaptive study plan pilot is voluntary, has zero effect on your university grades, and you may opt out or request withdrawal of your study logs at any time."]`).
- [ ] Verify opt-out / withdrawal workflow removes participant rows prior to CSV export.
- [ ] Rotate and protect `LEARNER_HASH_SALT` in `.env` outside version control (`git`).
- [ ] Confirm no identifiable fields (`email`, `username`, `user_id`) exist in any exported CSV under `evaluation/pilot/`.

---

## 8. Running the Pilot Export & Analysis Scripts

### Export De-Identified Pilot Data
```powershell
cd backend
.venv\Scripts\python.exe -m scripts.pilot_export --output-dir ../evaluation/pilot --subject-code CST401
```

### Analyze Exported Pilot CSVs (With Held-Out Delayed Test)
```powershell
cd backend
.venv\Scripts\python.exe -m scripts.pilot_analyze --pilot-dir ../evaluation/pilot --delayed-test-csv ../evaluation/pilot/delayed_test.csv
```

### Run Without Delayed Test (Safe Partial Report + MDE)
```powershell
cd backend
.venv\Scripts\python.exe -m scripts.pilot_analyze --pilot-dir ../evaluation/pilot
```

### Run Simulated Dry-Run (Calibration & Null FPR Verification)
```powershell
cd backend
.venv\Scripts\python.exe -m scripts.pilot_analyze --dry-run --n-per-arm 30 --true-effect 0.12 --null-trials 200
```
