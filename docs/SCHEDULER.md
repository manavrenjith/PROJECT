# Exam-Aware Study Scheduler (`app.learner.scheduler` & `simulate`)

`backend/app/learner/scheduler.py` implements a pure-Python, exam-aware greedy study planner that selects `(concept, activity)` pairs to maximize expected exam marks gained per minute of study time.

---

## 1. Objective & Inputs

Given:
- A set of concepts `ConceptInfo(concept_id, module, weight)` where `weight` is expected marks per exam paper (from `app.services.exam_weights`).
- An activity catalogue `ActivityType(name, minutes, n_questions)` with configurable defaults:
  - `QUICK_REVIEW_2`: `2` questions, `4.0` minutes
  - `QUIZ_3`: `3` questions, `6.0` minutes
  - `QUIZ_4`: `4` questions, `8.0` minutes
- Current per-concept M1 learner state `(m, S, t_last)` and M1 parameters `(p_init, p_learn, s, g, w_h, S0, a, f, s_min)`.
- Current time `t_now`, exam time `t_exam`, and daily study budget `minutes_budget`.

The scheduler maximizes expected exam marks gained per minute:

$$\text{value\_density}(c, a) = \frac{\text{gain}(c, a)}{a.\text{minutes}} = \frac{w_c \cdot \big(\mathbb{E}[p_{\text{exam}} \mid \text{do}(c, a)] - p_{\text{exam}}(c)\big)}{a.\text{minutes}}$$

---

## 2. Exact Mathematical Formulas (Reusing M1)

All prediction and state-update steps directly call the shared M1 core functions in `app.learner.models.bkt_forget` (`m1_predict_raw`, `m1_step`) without duplicating equations:

1. **Pre-practice exam recall probability `p_exam(state, t_now, t_exam)`**:
   - Evaluates M1's prediction formula at `t_exam` with zero further practice:
     - If prior history exists `(m, S, t_last)`: $\Delta t = \max(0, (t_{\text{exam}} - t_{\text{last}}) / 86400)$, $p_{\text{exam}} = g + (1 - s - g)\cdot m \cdot R(\Delta t, S)$.
     - If no history exists: $p_{\text{exam}} = g + (1 - s - g)\cdot p_{\text{init}}$.

2. **Expected post-activity exam probability `expected_after(state, activity, t_now, t_exam)`**:
   - For an activity of $k = a.\text{n\_questions} \le 4$ questions, question $j \in \{0, \dots, k-1\}$ occurs at timestamp $t_j = t_{\text{now}} + (j + 1)\cdot \frac{a.\text{minutes} \cdot 60}{k}$ (spacing $\Delta t_q = \frac{a.\text{minutes}}{1440 \cdot k}$ days).
   - **Hint evidence assumption**: Planned practice assumes unassisted attempts (`hints_used = 0` on every simulated question, so $w = 1$ rather than $w_h$).
   - All $2^k \le 16$ binary outcome sequences $(y_1, \dots, y_k) \in \{0, 1\}^k$ are enumerated exactly. Each branch multiplies its probability by M1's pre-question prediction $p_j$ (for $y_j = 1$) or $1 - p_j$ (for $y_j = 0$) and applies M1's exact state update `m1_step` before proceeding to $j+1$.
   - At leaf $\ell$ with branch probability $\pi_\ell$ and state $(m_\ell, S_\ell, t_{\text{end}})$:
     $$\text{expected\_after} = \sum_{\ell=1}^{2^k} \pi_\ell \cdot p_{\text{exam}}\big((m_\ell, S_\ell, t_{\text{end}}),\; t_{\text{exam}}\big)$$

3. **Gain & Value Density**:
   $$\text{gain}(c, a) = w_c \cdot (\text{expected\_after} - p_{\text{exam}}), \qquad \text{value\_density}(c, a) = \frac{\text{gain}(c, a)}{a.\text{minutes}}$$

---

## 3. Myopic-Greedy Planner & State-Collapse Approximation

- **`plan_day`**: Repeatedly selects the feasible `(concept, activity)` pair with the highest `value_density` (deterministic tie-breaking by `concept_id`, then shortest minutes, then activity name), subject to:
  - `minutes <= remaining_minutes`
  - per-concept daily cap (`max_items_per_concept = 2`)
  - stopping when `remaining_minutes` is smaller than the shortest activity or `best_value_density <= eps` (`1e-6`).
- **State-collapse approximation**: After choosing `(c, a)`, the $2^k$-branch posterior mixture for concept $c$ is collapsed to its probability-weighted mean state:
  $$\bar{m} = \sum_{\ell=1}^{2^k} \pi_\ell m_\ell, \qquad \bar{S} = \sum_{\ell=1}^{2^k} \pi_\ell S_\ell, \qquad t_{\text{last}}^{\text{new}} = t_{\text{now}} + a.\text{minutes} \cdot 60$$
  Because $p_{\text{exam}}$ is linear in $m$ and smooth in $S$, collapsing avoids exponential $2^{k \cdot r}$ tree growth across repeated picks on the same concept while capturing diminishing returns.
- **`plan_horizon`**: Rolls `plan_day` forward across $N$ days ($t_{\text{day}} = t_{\text{now}} + d \cdot 86400$) using the collapsed expected states from day $d$ as inputs to day $d+1$.
- **Edge cases handled**:
  - Concept with no prior history (`m = p_init`, `S = S0`, `R = 1.0`, `days_since_last_practice = None`).
  - All concept weights zero: falls back to equal weights (`1.0 / len(concepts)`) and sets `used_fallback_weights = True`.
  - Missing exam date (`t_exam = None`): defaults to a 21-day horizon (`t_now + 21 * 86400`) and sets `assumed_exam_date = True`.
  - Exam already past (`t_exam <= t_now`): returns empty plan with explicit `reason`.
  - Zero or insufficient budget: returns empty plan with explicit `reason`.

---

## 4. What Is Not Modelled

The scheduler deliberately omits several real-world educational complexities:
1. **Exam choice groups**: KTU Part B papers offer "either/or" choice groups where a student answers only one of two alternatives; `weight` treats each concept's expected marks additively.
2. **Prerequisites & curriculum graph**: Concepts are treated independently; mastering concept A does not accelerate learning concept B.
3. **Cognitive fatigue**: Marginal learning and slip rates within a 90-minute day are assumed stationary rather than degrading with fatigue.
4. **Cross-subject interference**: Studying or neglecting other concurrent KTU subjects does not alter forgetting or interference on the target subject.

---

## 5. Simulator Design (`simulate.py` & `scripts/scheduler_sim.py`)

- **True student process**: Each concept follows M1's generative dynamics with true parameters perturbed from the scheduler's assumed parameters by a misspecification factor (`none`: $\times 1$; `moderate`: randomly $\times 1.5$ or $\div 1.5$ per parameter; `severe`: $\times 3$ or $\div 3$), plus student-level lognormal multipliers on learning and forgetting rates, random per-concept initial knowledge, and random daily budgets (including zero-minute skip days).
- **Information isolation**: All non-oracle policies (`P0`–`P5`) observe **only** sampled binary outcomes (`AnswerObs`), timestamps, and noisy concept weights estimated from **3 simulated past papers** (multinomial item draws), never true states or true parameters.
- **Policies compared**:
  - `P0_random`: random feasible `(concept, activity)`.
  - `P1_round_robin`: fixed cyclic concept order.
  - `P2_lowest_mastery`: lowest `mean(score) * min(1, n/2)` first (approximates current PADAM weak-topics rule).
  - `P3_spaced_only`: lowest predicted recall *now*, ignoring exam weights.
  - `P4_weight_only`: highest estimated exam weight first, ignoring learner state.
  - `P5_exam_aware`: `scheduler.plan_day` with M1 online-updated state and 3-paper estimated weights.
  - `P6_oracle_exam_aware`: upper bound using true parameters, true state, and true weights (not a baseline).
- **Grid & Calibration**: `days_left` $\in \{7, 14, 30\}$, `budget` $\in \{20, 45, 90\}$, `n_concepts` $\in \{20, 40\}$, `weight_shape` $\in \{\text{flat}, \text{peaked (Dirichlet } \alpha = 0.3)\}$, `misspecification` $\in \{\text{none}, \text{moderate}, \text{severe}\}$ (`108` cells, $\ge 300$ students/cell). The strongest baseline among `P0`–`P4` is chosen on a **separate calibration seed set** so evaluation results are never peeked at.

---

## 6. Pre-Registered Evaluation Criterion

> **Pre-registered criterion (recorded prior to running the simulation grid):**
> The exam-aware policy is claimed useful only if, in the moderate-misspecification setting averaged over the grid, its paired advantage over the strongest baseline has a 95% interval entirely above zero, and it is significantly worse than the strongest baseline in no more than 25% of cells.

---

## 7. Limitations

All simulation results come from synthetic students governed by M1-family forgetting and learning equations. Even under moderate or severe parameter misspecification and noisy 3-paper weights, these simulations demonstrate only that the scheduling optimization logic is internally sound and robust to parameter mismatch—they do **not** prove that real students will achieve higher exam scores without a prospective classroom/platform experiment.

---

## 8. Amendment 1 (post-hoc, written after seeing the first grid results)

**Date:** 2026-12-05 *(written prior to implementing or running `P5s`)*

### 8.1 Record of Original Pre-Registered Outcome
The original pre-registered grid outcome (`eval_seed = 42`, `calibration_seed = 9001`, `108` cells × `300` paired students) **remains FAIL**: while the moderate-misspecification pooled `P5` advantage over `P3_spaced_only` was `+0.9665` (95% CI `[+0.8268, +1.1028]`), `P5` was significantly worse than `P3_spaced_only` in `51/108` cells (`47.2%`, exceeding the `25%` threshold), with `47` of those `51` losses occurring in `flat`-weight cells. The root cause was that the simulator fed `P5` raw 3-paper counts (`weight = 0` for any concept unobserved in the 3 sampled papers), causing `plan_day` to assign zero value to unseen concepts even under large daily budgets, whereas the production `app.services.exam_weights` service smooths concept weight estimates.

### 8.2 Smoothed Variant (`P5s`) & Selection Protocol
This amendment defines a **new, post-hoc** evaluation of a smoothed variant `P5s` (it is a new test, not a re-scoring of the original run):

- **Definition of `P5s`**: `P5` (`plan_day` with M1 online updates) using concept weights shrunk toward uniform before scheduling:
  $$w_c = \frac{\text{count}_c + k \cdot \frac{1}{n}}{\text{total} + k}$$
  and then scaled to the same total marks as the unsmoothed weights (`100.0` marks total across all $n$ concepts).
- **Prior-target note**: The simulator has no concept-level module differences, so the shrinkage target is uniform ($1/n$). The production `exam_weights` service shrinks toward the module pooled mean, which is a stronger prior when modules differ in weight density.
- **Tuning of $k$**: $k \in \{0, 1, 2, 4, 8\}$ is selected **exclusively on the calibration seed (`9001`)** by maximizing the mean `P5s` paired advantage over the calibration-selected strongest baseline across the `36` moderate-misspecification cells.
- **Fresh evaluation seed**: Once $k$ is fixed from seed `9001`, `P5s` (alongside raw `P5` for side-by-side comparison) is evaluated once on a **fresh, previously unused evaluation seed (`9003`)** across the same `108`-cell grid (`300` paired students/cell, `1000` bootstrap resamples).

### 8.3 Amended Evaluation Criterion
> **Amended criterion (post-hoc, written before running `P5s` on fresh seed `9003`):**
> `P5s` is claimed useful only if, in the moderate-misspecification setting averaged over the grid, the paired advantage over the strongest baseline has a 95% interval entirely above zero, and it is significantly worse in no more than 25% of cells.

**Evidentiary strength disclaimer:** Passing this amended criterion is **weaker evidence** than passing the original pre-registered criterion because the smoothed variant `P5s` was designed after observing the failure of raw `P5` on the original grid.

### 8.4 Recorded Amendment 1 Results (`2026-12-05`, `eval_seed = 9003`)
- **Calibration (`calibration_seed = 9001`)**: Strongest baseline `P3_spaced_only` (`59.96`); chosen shrinkage `k = 8` (`k=0`: `+0.7623`, `k=1`: `+1.3568`, `k=2`: `+1.8154`, `k=4`: `+1.6764`, `k=8`: `+1.9287`).
- **Fresh seed `9003` (`108` cells × `300` students, `1000` bootstraps)**:
  - `P5` (raw): moderate-misspecification pooled advantage `+1.0916` (`95% CI [+0.9498, +1.2244]`), significantly worse in `52/108` (`48.1%`) cells (`48` flat, `4` peaked) — **FAIL**.
  - `P5s` (`k = 8`): moderate-misspecification pooled advantage `+1.9681` (`95% CI [+1.8301, +2.1063]`), significantly worse in `45/108` (`41.7%`) cells (`44` flat, `1` peaked) — **FAIL** (exceeds `25%` losing-cell threshold).
- **Budget = 90 diagnostic (`36` cells)**: Mean fraction of concepts practised at least once (`P3 = 99.9%`, `P5 = 67.1%`, `P5s = 96.4%`; in peaked cells `P5 = 47.4%` -> `P5s = 97.0%`); mean per-concept day-cap (`max 2/day`) blocked items (`P3 = 32.69`, `P5 = 179.10`, `P5s = 186.35`). Smoothing fixes `P5` zero-weight coverage gaps (`4` -> `1` peaked losses), while remaining losses (`44/54` flat cells) persist because noisy 3-paper counts still mis-rank truly equal-weight concepts across high-budget horizons.

---

## 9. Amendment 2 (post-hoc, written after the Amendment 1 results)

**Date:** 2026-12-05 *(written prior to implementing or running `P5u`, `P5e`, or extended-$k$ calibration)*

### 9.1 Status of Earlier Criteria
These additions are post-hoc diagnostics plus at most one further variant (`P5e`), **never a re-scoring of earlier criteria**. The original pre-registered criterion (`eval_seed = 42`) and Amendment 1 (`eval_seed = 9003`, `P5s` with $k=8$) remain **FAIL**.

### 9.2 Diagnostic Plan (`P5u`) & Decision Rule
Amendment 1's `P5s` ($k=8$) still lost `44/54` flat cells, and $k=8$ sat on the upper boundary of `{0, 1, 2, 4, 8}`. To test whether the remaining flat-cell losses are caused by residual weight noise or by the gain formula / greedy planner itself:

1. **Diagnostic variant `P5u`**: `plan_day` with M1 online updates and **fully uniform weights** ($w_c = 100 / n$ for every concept, equivalent to $k \to \infty$). Evaluate `P5u` on the same seed `9003` `108`-cell grid (`300` paired students/cell, `1000` bootstraps) alongside `P3_spaced_only`, `P5_exam_aware`, and `P5s_exam_aware` ($k = 8$). Report `flat` (`54` cells) and `peaked` (`54` cells) cells separately: mean paired advantage over `P3` and significant wins/losses (`95% CI`).
2. **Pre-committed interpretation rule**:
   - If `P5u` **still loses significantly to `P3` in most flat cells**, the cause is the **gain formula or planner** and NOT the weights. In that case, do **not** fix the planner in this task: report diagnostic evidence (per-cell comparisons of concepts practised, recall at the exam by concept, cap hits, and greedy order) and stop Part A there.
   - If `P5u` **matches or beats `P3` on flat cells**, the cause is **weight noise**. In that case, proceed to Step 3 (`P5e` + extended-$k$ calibration).

### 9.3 Empirical-Bayes Variant (`P5e`) & Extended Calibration (Conditional on Weight-Noise Diagnosis)
If `P5u` diagnoses weight noise:
- **Definition of `P5e`**: Empirical-Bayes Dirichlet-multinomial shrinkage strength $\hat{k}$ estimated directly from the observed past-paper item counts $\{c_1, \dots, c_n\}$ with total $T = \sum_{j=1}^n c_j$ (no evaluation-seed tuning). Compare the observed Pearson dispersion $\chi^2 = \sum_{j=1}^n \frac{(c_j - T/n)^2}{T/n}$ against the expected dispersion under uniform multinomial sampling ($n - 1$):
  $$d = \frac{\chi^2}{n - 1}, \qquad \hat{k} = \begin{cases} 64 & \text{if } n \le 1,\; T \le 0,\; \text{or } d \le 1, \\ \operatorname{clip}\!\left(\frac{T - d}{d - 1},\; 0,\; 64\right) & \text{otherwise.} \end{cases}$$
  Under symmetric $\text{Dirichlet}(k/n, \dots, k/n)$-Multinomial($T$) sampling, $\mathbb{E}[d] = (T + k) / (1 + k)$, so $\hat{k} = (T - d)/(d - 1)$ is the method-of-moments concentration estimate: counts consistent with pure uniform sampling noise ($d \approx 1$) yield strong shrinkage ($\hat{k} \to 64$), while peaked counts ($d \gg 1$) yield weak shrinkage ($\hat{k} \to 0$). Shrunk weights are then $w_c = 100 \cdot \frac{c_c + \hat{k}/n}{T + \hat{k}}$.
- **Fresh evaluation**: Evaluate `P5e` on a **new, previously unused evaluation seed (`9005`)** across the full `108`-cell grid (`300` students/cell, `1000` bootstraps), with zero calibration on seed `9005`.
- **Extended fixed-$k$ calibration check**: Extend the `P5s` calibration grid on `calibration_seed = 9001` (`36` moderate-misspecification cells) to $k \in \{0, 1, 2, 4, 8, 16, 32, 64\}$ to test whether $k=8$ was boundary-constrained.
- **Criterion & evidentiary strength**: Judge `P5e` on seed `9005` against the same `25%` losing-cell threshold and positive moderate-misspecification pooled CI. Because this is a **third post-hoc look at the same simulator**, any pass is exploratory/diagnostic evidence rather than confirmatory pre-registered proof.

### 9.4 Recorded Amendment 2 Results (`2026-12-05`)
- **A1 `P5u` Diagnostic (`eval_seed = 9003`, `108` cells × `300` students, `1000` bootstraps, paired vs `P3_spaced_only`)**:
  - **Flat (`54` cells)**: `P5` `-2.5731` (`1` win, `48` losses); `P5s (k=8)` `-1.5833` (`3` wins, `44` losses); `P5u` `+0.5651` (`25` wins, `9` losses).
  - **Peaked (`54` cells)**: `P5` `+4.5581` (`41` wins, `5` losses); `P5s (k=8)` `+5.2773` (`45` wins, `0` losses); `P5u` `+0.6293` (`23` wins, `10` losses).
  - **Diagnosis**: Under the pre-committed rule, `P5u` beats `P3` on flat cells (`+0.5651`, `25` wins vs `9` losses), confirming the `44/54` flat-cell losses under `P5s (k=8)` were caused by residual **weight noise** rather than the gain formula or greedy planner.
- **Extended `P5s` Calibration (`calibration_seed = 9001`, `36` moderate-misspecification cells × `60` students)**:
  - `k=0`: `+0.7623`, `k=1`: `+1.3568`, `k=2`: `+1.8154`, `k=4`: `+1.6764`, `k=8`: `+1.9287`, `k=16`: `+1.9536`, `k=32`: `+2.2052`, `k=64`: `+2.3311` (`strongest_baseline = P3_spaced_only` at `59.9617`). Confirms `k=8` sat at a binding boundary.
- **A2 `P5e` Fresh Evaluation (`eval_seed = 9005`, `108` cells × `300` students, `1000` bootstraps, zero calibration on `9005`)**:
  - Mean empirical-Bayes estimated $\hat{k}$: `flat = 63.9330`, `peaked = 11.2886`.
  - `P5` (raw): moderate-misspecification pooled advantage `+1.1625` (`95% CI [+1.0310, +1.3013]`), significantly worse in `53/108` (`49.1%`: `48` flat, `5` peaked) — **FAIL**.
  - `P5e` (empirical-Bayes): moderate-misspecification pooled advantage `+2.7034` (`95% CI [+2.5715, +2.8391]`), significantly worse in `20/108` (`18.5%`: `20` flat, `0` peaked; `flat` mean `-0.3044` with `11` wins/`20` losses, `peaked` mean `+5.2800` with `45` wins/`0` losses) — **PASS** against the `25%` criterion (`18.5% <= 25%` and CI > 0).
  - **Honest evidentiary strength**: This is a third post-hoc look at the same synthetic simulator (`42` -> `9003` -> `9005`); earlier pre-registered (`42`) and Amendment 1 (`9003`) criteria remain **FAIL**, and `P5e`'s pass on `9005` is exploratory evidence supporting empirical-Bayes shrinkage rather than confirmatory proof.

---

## 10. Confirmation 1 (Pre-Registered Confirmatory Run for Frozen `P5e`)

**Date:** 2026-12-06 *(written and committed prior to executing the `eval_seed = 9007` run)*

### 10.1 Frozen Policy & Protocol
- **Frozen `P5e` implementation**: Git commit `5a1303a0dfd8e94f7cdfb60a326b50d6db150f4d` (`app/learner/scheduler.py` and `app/learner/simulate.py` verified unchanged against `5a1303a`).
- **Grid & Sample Size**: Exact same `108`-cell grid as Amendment 2 (`days_left` $\in \{7, 14, 30\}$, `budget` $\in \{20, 45, 90\}$, `n_concepts` $\in \{20, 40\}$, `weight_shape` $\in \{\text{flat}, \text{peaked}\}$, `misspecification` $\in \{\text{none}, \text{moderate}, \text{severe}\}$), `300` paired students per cell, `1000` student-level bootstrap resamples, strongest baseline selected on `calibration_seed = 9001`.
- **Fresh Evaluation Seed**: `eval_seed = 9007` (never previously used in any simulation or calibration).
- **Pre-Committed Reporting Rule**: Whichever way the run comes out (`PASS` or `FAIL`), the exact outcome will be reported below without re-running, without tuning, and `P5e` will not be altered afterwards.

### 10.2 Confirmatory Evaluation Criterion (Same as Amendment 2)
> **`P5e` is claimed useful only if, in the moderate-misspecification setting averaged over the grid, the paired advantage over the strongest baseline has a 95% interval entirely above zero, and it is significantly worse in no more than 25% of cells (`<= 27/108`).**

### 10.3 Recorded Confirmation 1 Results (`eval_seed = 9007`)
- **Strongest baseline (`calibration_seed = 9001`)**: `P3_spaced_only` (`59.9617`; `P2_lowest_mastery=57.9208`, `P1_round_robin=57.1207`, `P0_random=55.0275`, `P4_weight_only=48.9779`).
- **Mean empirical-Bayes estimated $\hat{k}$**: `flat = 63.9309`, `peaked = 11.2906`.
- **`P5` (raw)**: moderate-misspecification pooled advantage `+1.1493` (`95% CI [+1.0097, +1.2953]`), significantly worse in `55/108` (`50.9%`: `48` flat, `7` peaked; `flat` mean `-2.5687` with `2` wins/`48` losses, `peaked` mean `+4.5436` with `41` wins/`7` losses) — **FAIL**.
- **`P5e` (empirical-Bayes, frozen `5a1303a`)**: moderate-misspecification pooled advantage `+2.6898` (`95% CI [+2.5596, +2.8316]`), significantly worse in `20/108` (`18.5%`: `20` flat, `0` peaked; `flat` mean `-0.3054` with `11` wins/`20` losses, `peaked` mean `+5.2799` with `45` wins/`0` losses) — **PASS** against the pre-committed `25%` losing-cell ceiling (`18.5% <= 25%`) and positive moderate-misspecification pooled CI (`[+2.5596, +2.8316] > 0`).
- **Frozen policy check**: `P5e` (`app/learner/scheduler.py` and `app/learner/simulate.py`) was not modified before or after this confirmation run; earlier pre-registered (`42`) and Amendment 1 (`9003`) records remain **FAIL**.
