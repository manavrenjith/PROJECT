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

## 3. Baseline Models (`models/baselines.py`)

- **B0 (`GlobalMeanPredictor`)**: Predicts the training-set global mean correctness $\bar{y}_{\text{train}}$ for every observation.
- **B1 (`CurrentPadamPredictor`)**: Replicates the current PADAM heuristic from `app/services/progress.py`:
  - With $n = 0$ prior observations on the concept: predicts $\bar{y}_{\text{train}}$.
  - With $n \ge 1$ prior observations on the concept: computes raw damped mastery
    $$m_{\text{raw}} = \left(\frac{1}{n}\sum_{j=1}^{n} s_j\right) \cdot \min\!\left(1.0, \frac{n}{2.0}\right) \in [0, 1]$$
    Because $m_{\text{raw}}$ can hit exact $0.0$ or $1.0$ (e.g. $n=1, s_1=0$), we map it symmetrically into $(0, 1)$ via:
    $$p = 0.05 + 0.90 \cdot m_{\text{raw}} \in [0.05, 0.95]$$
    This preserves monotonicity and $m_{\text{raw}} = 0.5 \implies p = 0.5$ while avoiding $\pm \log(10^{-6})$ log-loss blow-ups.
- **B2 (`EmaPredictor`)**: Per-concept exponential moving average initialized at $\bar{y}_{\text{train}}$ with update $\text{ema} \leftarrow \alpha y + (1 - \alpha)\text{ema}$. When `alpha` is not fixed, `fit()` selects $\alpha \in \{0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.7\}$ minimizing training prequential log-loss.

---

## 4. Offline Evaluation Protocol (`replay.py` & `scripts/replay_eval.py`)

1. **Strict Prequential Causality**: For each student, observations are sorted chronologically. At step $i$, `predict(state, concept, t)` is evaluated strictly *before* `update(state, obs)`.
2. **Splitting**:
   - **Student-level $K$-fold CV (default $K=5$)**: Students are partitioned into $K$ disjoint folds. On each fold, all models fit exclusively on the $K-1$ training folds and are evaluated prequentially on the held-out students.
   - **Temporal split (`--temporal [FRAC]`)**: Models fit on the earliest `FRAC` (default `0.7`) of observations globally by timestamp. For held-out post-cutoff evaluation, each student's state is rolled forward through their own pre-cutoff history without scoring those training events, and metrics are computed strictly on post-cutoff events.
3. **Segments**: Every model is evaluated on the exact same events, reported overall plus split into **Cold-Start** (first-ever attempt on a concept by that student) and **Warm** (2nd+ attempt).
4. **Metrics & Student-Level Paired Bootstrap**:
   - Metrics: `log_loss`, `auc` (Mann-Whitney $U$ with exact average-rank ties), `brier`, `ece` (10 equal-width bins), `accuracy` at `0.5`.
   - Confidence intervals: 1,000 bootstrap resamples **by student** (not by event) to preserve within-student correlation.
   - Paired differences vs B1: $\Delta\text{Log-Loss} = \text{LogLoss}_M - \text{LogLoss}_{B1}$ (negative is better) and $\Delta\text{AUC} = \text{AUC}_M - \text{AUC}_{B1}$ (positive is better), computed on the identical bootstrap student resamples.
5. **Data-Sufficiency Guard**: Datasets with $< 20$ students or $< 500$ events emit a prominent warning (and exit non-zero under `--strict`).
6. **Privacy (`db.py`)**: `load_answer_observations()` hashes `users.id` via `SHA-256(salt + ":" + user_id)` using `settings.LEARNER_HASH_SALT` before constructing `AnswerObs`. No raw user IDs, usernames, or emails ever leave `db.py`.

---

## 5. Known Limitations

1. **Shared parameters**: Fitting 8 global parameters ignores concept difficulty heterogeneity and student-level learning-rate differences. This is a deliberate bias-variance trade-off for sparse early datasets; per-concept extensions require substantially more data per concept.
2. **Binary correctness threshold**: Binarizing `score >= 0.6` discards partial-credit signal (e.g. `0.7` vs `1.0` on deterministic short-answer grading).
3. **Deterministic short-answer grader noise**: Keyword-stem overlap (`QuizService._evaluate_short_answer`) introduces label noise compared to human or LLM grading; filtering by `grader` in `db.py` is recommended when analysing real logs.
4. **Cold-start / small data**: On small datasets ($< 20$ students or $< 500$ events), multi-parameter models can overfit or produce wide bootstrap intervals.

---

## 6. Interpreting Synthetic Results

`app/learner/synthetic.py` provides two generators:
- **Matching process**: Generates irregular practice gaps (hours to weeks) directly from M1's generative equations. Parameter recovery and beating B0/B1/B2 on this dataset are **strictly a sanity check** on the implementation and optimizer — they are **not** evidence of real-world benefit, because the data was generated from the model's own assumptions.
- **Violating process**: Uses concept-specific slip/guess/learn rates, student ability offsets, and exponential decay. It tests how M1 behaves under realistic structural misspecification without assuming M1 will outperform simpler baselines.
