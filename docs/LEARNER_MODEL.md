# Offline Learner Model & Evaluation Harness (`app.learner`)

`backend/app/learner/` is a standalone, pure-Python offline research library for predicting whether a student will answer a concept correctly at time $t$ given their earlier answer history and elapsed time. It intentionally does not import FastAPI, SQLAlchemy, or any application services (except `app.learner.db`, which handles database extraction and one-way identifier hashing).

---

## 1. Observation Schema (`events.py`)

Each observation is represented as an immutable `AnswerObs` record:

| Field | Type | Description |
|---|---|---|
| `student` | `str` | One-way SHA-256 hashed student identifier (never raw `user_id`) |
| `concept` | `str` | Concept identifier (`<subject_id>:<canonical_key>` in DB loader) |
| `t` | `float` | Observation timestamp in Unix seconds |
| `score` | `float` | Normalized score in `[0.0, 1.0]` |
| `correct` | `bool` | Binary correctness outcome |
| `hints_used` | `int` | Count of hints requested on this item (`>= 0`) |
| `source` | `str` | Event source (`QUIZ`, `EXAM_PRACTICE`, `PYQ_PRACTICE`, `DAILY_TASK`, `TUTOR`, `LEGACY`) |
| `grader` | `str` | Grading mechanism (`DETERMINISTIC`, `RULE`, `LLM`, `HUMAN`, `LEGACY`) |

---

## 2. Model M1: BKT with Power-Law Memory Decay (`models/bkt_forget.py`)

### 2.1 Per-(Student, Concept) State
For each `(student, concept)` pair, M1 maintains:
- $m \in (0, 1)$: posterior probability that the concept is currently learned.
- $S \ge S_{\min}$: memory stability in days (half-retention scale parameter).
- $t_{\text{last}}$: Unix timestamp (seconds) of the previous observation on that concept.

### 2.2 Power-Law Forgetting Curve
Elapsed time in days is $\Delta t = \max\left(0, \frac{t - t_{\text{last}}}{86400}\right)$. Retention is modeled with the power-law curve:

$$R(\Delta t, S) = \left(1 + F \cdot \frac{\Delta t}{S}\right)^{-0.5}, \qquad F = \frac{19}{81}$$

This choice of $F = \frac{19}{81}$ guarantees the exact calibration identity at $\Delta t = S$:

$$R(S, S) = \left(1 + \frac{19}{81}\right)^{-0.5} = \left(\frac{100}{81}\right)^{-0.5} = 0.9$$

So $S$ is directly interpretable as the interval in days at which recall retention drops to 90%.

### 2.3 Prediction Equation (Before Observing Outcome at Time $t$)
- If the student has **no prior history** on the concept: $m = p_{\text{init}}$ and $R = 1.0$.
- Otherwise: $R = R(\Delta t, S)$.

The predicted probability of answering correctly is:

$$p = g + (1 - s - g) \cdot m \cdot R(\Delta t, S)$$

where $g$ is the guess probability and $s$ is the slip probability. With $s, g \in [0.01, 0.40]$, we always have $1 - s - g \ge 0.20 > 0$, ensuring $p \in [g, 1 - s] \subset (0, 1)$.

### 2.4 State Update After Observing `obs`
Outcome binarization matches the codebase short-answer rule (`QUIZ_SHORT_ANSWER_PASS_SCORE = 0.6`):

$$y = \mathbb{I}[\text{obs.score} \ge 0.6] \in \{0, 1\}$$

1. **Apply memory decay first:**
   $$m_{\text{eff}} = m \cdot R(\Delta t, S)$$
   (On the first attempt on a concept, $m = p_{\text{init}}$, $S = S_0$, and $R = 1$.)

2. **Hint-tempered Bayesian Knowledge Tracing posterior:**
   Let raw likelihoods given latent mastery $L \in \{0, 1\}$ be:
   $$L_1 = \begin{cases} 1 - s & \text{if } y = 1 \\ s & \text{if } y = 0 \end{cases}, \qquad L_0 = \begin{cases} g & \text{if } y = 1 \\ 1 - g & \text{if } y = 0 \end{cases}$$
   If $\text{hints\_used} > 0$, both likelihoods are tempered by exponent $w_h \in (0, 1]$ (otherwise $w = 1$):
   $$\tilde{L}_1 = L_1^{w}, \qquad \tilde{L}_0 = L_0^{w}, \qquad w = \begin{cases} w_h & \text{if hints\_used} > 0 \\ 1 & \text{otherwise} \end{cases}$$
   By Bayes' rule:
   $$\text{posterior} = \frac{m_{\text{eff}} \cdot \tilde{L}_1}{m_{\text{eff}} \cdot \tilde{L}_1 + (1 - m_{\text{eff}}) \cdot \tilde{L}_0}$$
   Raising both likelihoods to $w_h < 1$ attenuates the likelihood ratio $(\tilde{L}_1 / \tilde{L}_0) = (L_1 / L_0)^{w_h}$ toward $1$, ensuring hinted attempts provide strictly weaker evidence of unassisted mastery.

3. **Learning transition:**
   $$m \leftarrow \text{posterior} + (1 - \text{posterior}) \cdot p_{\text{learn}}$$

4. **Stability update:**
   - If $y = 1$ (correct):
     $$S \leftarrow \min\!\left(S_{\max},\; S \cdot \left(1 + a \cdot (1 - R) \cdot \text{posterior}\right)\right)$$
   - If $y = 0$ (incorrect):
     $$S \leftarrow \max(S_{\min},\; S \cdot f)$$

   **Choice of growth factor (`h(posterior) = posterior`):** We use the identity function $h(\text{posterior}) = \text{posterior}$, the simplest strictly increasing function on $[0, 1]$. This is justified because:
   - It adds zero extra free parameters.
   - Stability growth requires both a spacing gap ($1 - R > 0$, desirable difficulty) and high posterior confidence that the correct answer came from genuine recall rather than a lucky guess ($g$).
   - Because `posterior` is already tempered by $w_h$, hinted correct answers automatically produce smaller stability gains than unhinted recall.

### 2.5 Shared Parameter Table
Parameters are shared across all concepts due to data sparsity:

| Parameter | Symbol | Role | Default | Bounds | Search Scale |
|---|---|---|---:|---|---|
| `p_init` | $p_{\text{init}}$ | Prior probability concept is initially known | `0.25` | `[0.01, 0.90]` | Linear |
| `p_learn` | $p_{\text{learn}}$ | Transition probability from unlearned to learned per attempt | `0.15` | `[0.01, 0.70]` | Linear |
| `s` | $s$ | Slip probability ($P(y=0 \mid L=1)$) | `0.10` | `[0.01, 0.40]` | Linear |
| `g` | $g$ | Guess probability ($P(y=1 \mid L=0)$) | `0.20` | `[0.01, 0.40]` | Linear |
| `w_h` | $w_h$ | Hint-tempering likelihood exponent | `0.50` | `[0.05, 1.00]` | Linear |
| `S0` | $S_0$ | Initial memory stability (days) | `5.0` | `[0.50, 60.0]` | Log |
| `a` | $a$ | Spaced-recall stability growth multiplier | `1.5` | `[0.05, 10.0]` | Log |
| `f` | $f$ | Stability decay multiplier after an incorrect attempt | `0.50` | `[0.10, 0.95]` | Linear |

Fixed stability floor constant: $S_{\min} = 0.25$ days (6 hours); upper numerical cap $S_{\max} = 36500$ days.

### 2.6 Fitting Procedure
`BktForgetPredictor.fit(train_students)` minimizes the regularized prequential training log-loss:

$$\mathcal{L}(\theta) = -\frac{1}{N}\sum_{u, t} \Big[ y_{u,t}\log p_{u,t}(\theta) + (1 - y_{u,t})\log(1 - p_{u,t}(\theta)) \Big] + \lambda \sum_{k=1}^{8} z_k(\theta)^2$$

where $\lambda = 10^{-3}$ and $z_k(\theta)$ is the range-normalized distance from the parameter's documented default (in log-space for $S_0, a$, linear-space for probabilities). Optimization uses deterministic seeded coordinate descent (`max_sweeps=4`): each coordinate sweep shuffles parameter order with a fixed seed, scans an 11-point bounded grid to bracket the 1D minimum, and refines via 12 steps of golden-section search (pure Python, no `scipy`).

---

## 2B. Model M2: M1 with Online Student Ability Offset (`models/bkt_forget.py`)

Model M2 extends M1 with a scalar per-student ability offset $u_{\text{student}}$ on the logit scale to capture strong vs. weak students without altering M1 itself:

$$p_{M2} = \sigma\!\Big(\operatorname{logit}(p_{M1}) + u_{\text{student}}\Big)$$

where $\sigma(z) = \frac{1}{1 + e^{-z}}$ and $\operatorname{logit}(p) = \ln\!\frac{p}{1 - p}$.

- **Initialization**: $u_{\text{student}} = 0.0$ and $n_{\text{student}} = 0$, so before a student's first answer, $p_{M2} = p_{M1}$.
- **Online update after observing $y = \mathbb{I}[\text{obs.score} \ge 0.6]$**:
  Using the prediction $p$ made **strictly before** observing $y$:
  $$K_u = \frac{K_0}{1 + n_{\text{student}} / n_0}, \qquad u_{\text{student}} \leftarrow \operatorname{clip}\!\Big(u_{\text{student}} + K_u \cdot (y - p),\; -3,\; 3\Big)$$
  and $n_{\text{student}} \leftarrow n_{\text{student}} + 1$, while the underlying M1 per-concept state updates identically to M1.
- **Fitting choice (M1 parameters held fixed)**: On each training split, M2 first fits the 8 shared M1 parameters identically to `BktForgetPredictor.fit(train_students)`, holds those M1 parameters fixed, and fits $(K_0, n_0)$ on training students via grid search over bounded grids $K_0 \in \{0.0, 0.05, 0.10, 0.20, 0.35, 0.50, 0.75, 1.0\}$ and $n_0 \in \{2.0, 5.0, 10.0, 20.0, 50.0\}$ minimizing prequential training log-loss. Holding M1 parameters fixed gives a clean ablation isolating the student offset, keeps `p_M1` trajectories identical so grid evaluation is fast, and leaves M1 itself untouched for reproducibility.

---

## 3. Baseline Models (`models/baselines.py`)

Every baseline uses the **training first-attempt correctness rate** $\bar{y}_{\text{first}}$ whenever it has no prior relevant history, ensuring fair cold-start comparisons:

- **B0 (`GlobalMeanPredictor`)**: Legacy constant training-set global mean correctness $\bar{y}_{\text{train}}$ (kept for reference).
- **B0s (`SegmentMeanPredictor`)**: Segment-aware base rates fitted on training folds: predicts $\bar{y}_{\text{first}}$ on a student's first-ever attempt on a concept and the training later-attempt correctness rate $\bar{y}_{\text{warm}}$ on subsequent attempts on that concept.
- **B1 (`CurrentPadamPredictor`)**: Replicates the current PADAM heuristic from `app/services/progress.py`:
  - With $n = 0$ prior observations on the concept: predicts $\bar{y}_{\text{first}}$.
  - With $n \ge 1$ prior observations on the concept: computes raw damped mastery
    $$m_{\text{raw}} = \left(\frac{1}{n}\sum_{j=1}^{n} s_j\right) \cdot \min\!\left(1.0, \frac{n}{2.0}\right) \in [0, 1]$$
    and maps it symmetrically into $(0, 1)$ via $p = 0.05 + 0.90 \cdot m_{\text{raw}} \in [0.05, 0.95]$.
- **B1c (`CalibratedPadamPredictor`)**: The **fair calibrated current-rule baseline**. Computes the exact same raw PADAM mastery value $m_{\text{raw}}$ when $n \ge 1$, then applies a 2-parameter logistic calibration map fitted **only on training-fold warm observations**:
  $$p = \sigma\!\big(b_0 + b_1 \cdot \operatorname{logit}(\operatorname{clip}(m_{\text{raw}}, 10^{-3}, 1 - 10^{-3}))\big)$$
  fitted via L2-regularized Newton-Raphson (capped at 25 iterations, $\lambda = 10^{-2}$ shrinking toward $(b_0=0, b_1=1)$). With $n = 0$, predicts $\bar{y}_{\text{first}}$. **All claims about "the current PADAM rule" in log-loss/calibration comparisons must use B1c**, because AUC is invariant to monotonic calibration whereas uncalibrated log-loss penalizes B1 for mapping a heuristic mastery score linearly to probability.
- **B2 (`EmaPredictor`)**: Per-concept exponential moving average initialized at $\bar{y}_{\text{first}}$ on no history and updated via $\text{ema} \leftarrow \alpha y + (1 - \alpha)\text{ema}$ (on first update, initialized from the training warm/global prior or $\bar{y}_{\text{first}}$). When `alpha` is not fixed, `fit()` selects $\alpha \in \{0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.7\}$ minimizing training prequential log-loss.
- **B3 (`StudentRatePredictor`)**: Predicts each student's running accuracy across **all** their earlier answers shrunk toward the training population rate $\bar{y}_{\text{train}}$ with a Beta prior of strength $M$:
  $$p = \begin{cases} \bar{y}_{\text{first}} & \text{if } n_{\text{student}} = 0 \\ \dfrac{k_{\text{correct}} + M \cdot \bar{y}_{\text{train}}}{n_{\text{student}} + M} & \text{if } n_{\text{student}} \ge 1 \end{cases}$$
  where $M \in \{1.0, 2.0, 5.0, 10.0, 20.0, 50.0\}$ is fitted on training students to minimize prequential log-loss.

---

## 4. Offline Evaluation Protocol (`replay.py` & `scripts/replay_eval.py`)

1. **Strict Prequential Causality**: For each student, observations are sorted chronologically. At step $i$, `predict(state, concept, t)` is evaluated strictly *before* `update(state, obs)`.
2. **Splitting**:
   - **Student-level $K$-fold CV (default $K=5$)**: Students are partitioned into $K$ disjoint folds. On each fold, all models fit exclusively on the $K-1$ training folds and are evaluated prequentially on the held-out students.
   - **Temporal split (`--temporal [FRAC]`)**: Models fit on the earliest `FRAC` (default `0.7`) of observations globally by timestamp. For held-out post-cutoff evaluation, each student's state is rolled forward through their own pre-cutoff history without scoring those training events, and metrics are computed strictly on post-cutoff events.
3. **Segments**: Every model is evaluated on the exact same events, reported overall plus split into **Cold-Start** (first-ever attempt on a concept by that student) and **Warm** (2nd+ attempt).
4. **Strongest Baseline Selection & Paired Comparisons**:
   - The **strongest baseline** among `{B0s, B1, B1c, B2, B3}` is selected solely by **mean training-fold prequential log-loss** (never by test-fold results).
   - Paired differences in `log_loss`, `brier`, and `auc` with 95% student-level bootstrap intervals are reported against both the **strongest baseline** and **B1c**.
5. **Metrics, Per-Fold Reporting & Calibration**:
   - Metrics: `log_loss`, `auc` (Mann-Whitney $U$ with exact average-rank ties; a constant predictor within a fold has AUC $= 0.5$ identically), `brier`, `ece` (10 equal-width bins), `accuracy` at `0.5`.
   - Both **pooled** metrics (with 1,000-resample student-level bootstrap 95% CIs for all metrics except ECE) and **per-fold** mean $\pm$ SD across folds are reported.
   - **ECE note**: Percentile bootstrap intervals are omitted for ECE because finite-sample upward bias makes ECE bootstrap intervals systematically mis-centered (often excluding the point estimate); instead, a 10-bin reliability table (`bin`, `count`, `mean_pred`, `observed_rate`) is written to the JSON report.
6. **Data-Sufficiency Guard**: Datasets with $< 20$ students or $< 500$ events emit a prominent warning (and exit non-zero under `--strict`).
7. **Privacy & Demo-User Exclusion (`db.py`)**: `load_answer_observations()` hashes `users.id` via `SHA-256(salt + ":" + user_id)` using `settings.LEARNER_HASH_SALT` before constructing `AnswerObs`. No raw user IDs, usernames, or emails ever leave `db.py`. Synthetic demo accounts seeded by `backend/scripts/seed_demo_student.py` (`@demo.padam.invalid`) are **excluded by default** across `load_answer_observations()`, `scripts/replay_eval.py`, `scripts/bank_item_stats.py`, and `scripts/item_reuse_report.py` (opt-in via `--include-demo` / `include_demo=True`). **Demo student data is synthetic and must never be reported as real evaluation results.**

---

## 5. Pre-Registered Evaluation Criterion

> **Pre-registered criterion (recorded prior to running M2 experiments):**
> M2 is considered an improvement only if its paired log-loss difference against the strongest baseline has a 95% interval entirely below zero on the heterogeneous process, and it is not worse than M1 on the matching and violating processes.

---

## 6. Threats to Validity

1. **Synthetic data built from the model's own assumptions**: The `matching` and `heterogeneous` synthetic processes share M1's power-law forgetting and BKT state dynamics. Outperforming baselines on these datasets verifies implementation sanity and hypothesis consistency under controlled conditions, **not** real-world superiority on actual KTU student trajectories.
2. **Binary correctness threshold**: Binarizing `score >= 0.6` discards partial-credit signal (e.g., `0.7` vs `1.0` on deterministic short-answer grading) and can create threshold artifacts near `0.6`.
3. **Deterministic short-answer grader**: Keyword-stem overlap (`QuizService._evaluate_short_answer`) introduces grading noise relative to human or rubric-based LLM grading; evaluating separately by `grader` (`DETERMINISTIC` vs. others) is essential when real logs accumulate.
4. **Weak identifiability of parameters**: On sparse or short student trajectories, several parameters—especially `w_h` (when few attempts use hints), `S0`/`a` trade-offs, and `s`/`g`/`p_init`—are weakly identified and depend materially on L2 regularization toward defaults.
5. **Uncertain reuse of items**: Current `QUIZ`, `EXAM_PRACTICE`, `PYQ_PRACTICE`, and `DAILY_TASK` flows generate fresh per-quiz `QuizQuestion` rows via the LLM rather than drawing from a shared item bank, meaning distinct-student coverage per `question_id` is near zero and per-item difficulty parameters cannot yet be reliably calibrated from response logs.

---

## 7. Interpreting Synthetic Processes

`app/learner/synthetic.py` provides three deterministic generators:
- **Matching (`generate_matching_students`)**: Irregular practice gaps (hours to weeks) following M1's shared-parameter dynamics.
- **Violating (`generate_violating_students`)**: Concept-specific slip/guess/learn rates, student ability offsets, and fixed-rate exponential decay.
- **Heterogeneous (`generate_heterogeneous_students`)**: Per-student ability offsets drawn from $\mathcal{N}(0, \sigma^2)$ (default $\sigma = 1.0$) applied on the logit scale to `p_init` and `p_learn`, keeping M1's forgetting/hint/stability dynamics otherwise identical.

---

## 8. Supplementary Multi-Seed Robustness Check (Not Part of Pre-Registered Criterion)

*(Supplementary only; does not alter the pre-registered criterion in Section 5 or the recorded seed-42 outcome.)*

Across seeds `1..10` (`100` students, `6` concepts, `40` events/student, 5-fold student CV, `200` student bootstraps per seed):

| Process | Strongest Baselines | M1 vs Strongest ΔLL Mean [Min, Max] | M2 vs M1 ΔLL Mean [Min, Max] | M1 vs Strongest ΔAUC Mean [Min, Max] |
|---|---|---:|---:|---:|
| `matching` | `B2_ema` (10/10) | -0.0177 [-0.0238, -0.0130] | +0.0002 [0.0000, +0.0004] | +0.0232 [+0.0182, +0.0285] |
| `violating` | `B1c`, `B2_ema` | -0.0106 [-0.0160, -0.0032] | 0.0000 [0.0000, 0.0000] | +0.0184 [-0.0037, +0.0306] |
| `heterogeneous` | `B2_ema` (10/10) | -0.0159 [-0.0201, -0.0098] | -0.0034 [-0.0069, -0.0012] | +0.0156 [+0.0082, +0.0260] |
