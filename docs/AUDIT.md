# Concept Mapping & Grading Human Audit Protocol (Part D)

## 1. Purpose
PADAM's adaptive planner (`M1` forgetting curve + projected exam score) and question-bank item statistics assume two upstream measurements are trustworthy:
1. Each `AnswerEvent` is attributed to the right syllabus **concept** (`assigned_concept`).
2. Each `AnswerEvent` is graded accurately (`system_is_correct`, `system_score`) relative to human judgement, especially on free-text `SHORT_ANSWER` responses.

This audit kit measures both empirically in one 30-minute session with two independent labellers.

---

## 2. Privacy & Consent Notice (Read Before Opening Any Export)
- `scripts/audit_export.py` removes direct user identifiers: `@demo.padam.invalid` synthetic accounts are excluded, `user_id` is replaced with a 16-char salted SHA-256 `student_hash`, and emails/usernames/full names are **never** exported.
- **Important**: `student_answer` free-text is exported verbatim so labellers can grade short answers. Students could occasionally write personally identifiable or sensitive remarks inside open-text boxes.
- **Requirement**: Before sharing an exported CSV containing real student responses, confirm institutional/study consent covers human quality auditing of de-identified answers, store exported CSVs strictly under git-ignored `evaluation/audit/`, and do not commit or copy raw student answers into public reports.

---

## 3. 30-Minute Two-Person Labelling Protocol

### Step 1: Export Sample (2 min)
```bash
cd backend
python -m scripts.audit_export --n 100 --seed 42 --output ../evaluation/audit/audit_sample_42.csv
```
Make two identical copies (`labeller_A.csv` and `labeller_B.csv`).

### Step 2: Independent Blind Labelling (22 min, ~13 sec/row across 100 rows)
Labellers A and B fill **the last 4 columns only**, without consulting each other or changing `system_is_correct`:
- `concept_correct`: `yes` if `assigned_concept` accurately captures what the question tests; `no` otherwise. Pick from `candidate_concepts` if uncertain.
- `correct_concept`: Required only when `concept_correct=no`; enter the right concept from `candidate_concepts` (or a concise label if missing).
- `answer_correct_human`: Judge the `student_answer` against `stem` + `expected_answer`:
  - `yes` — clearly correct / captures all essential points
  - `partially` — captures part of the core concept cleanly, misses key detail
  - `no` — wrong, blank, off-topic, or misses core criterion
- `labeller_name`: e.g. `A` or `B`.

### Step 3: Analyze & Check Agreement (5 min)
```bash
cd backend
python -m scripts.audit_analyze \
  --csv ../evaluation/audit/labeller_A.csv \
  --second-csv ../evaluation/audit/labeller_B.csv
```
To verify the pipeline end-to-end without real student rows:
```bash
python -m scripts.audit_analyze --dry-run --n 100 --seed 42
```

---

## 4. Metrics Reported & How to Read Them
1. **Concept mapping accuracy** + **95% Wilson CI** + **confusion pairs** (`assigned -> corrected`): quantifies concept-tag noise.
2. **Grading vs human**:
   - **Lenient binary accuracy** (`partially` treated as `yes`) and **strict binary accuracy** (`partially` treated as `no`).
   - **False-accept rate** `P(system_is_correct | human == "no")`: how often wrong answers earn mastery credit.
   - **False-reject rate** `P(not system_is_correct | human == "yes")`: how often right answers are penalized.
   - **3-class Cohen's kappa** (`yes` / `no` / `partially`) and **collapsed binary Cohen's kappa** (`partially -> yes`), each with 1,000-resample **95% bootstrap CI**, broken out overall and per `question_type` (`MCQ` vs `SHORT_ANSWER`).
3. **Inter-rater reliability**: two-labeller Cohen's kappa on concept correctness and grading labels, plus disagreed `event_id`s for adjudication.

Traditional benchmarks for Cohen's kappa: `< 0.40` poor, `0.40–0.60` moderate, `0.60–0.80` substantial, `> 0.80` strong.

---

## 5. Honest Consequences If Agreement or Accuracy Is Low
- **Low concept mapping accuracy (< 0.80) or systematic confusion pairs**: `M1` updates the *wrong* concept's stability and recall estimate. Recommended study plans (`expected_marks_gained`) and weak-topic rankings become misdirected even if `M1` math is exact. Fix by using `ENABLE_CONCEPT_TARGETED_PRACTICE` + reviewed `QuestionBankItem` concepts (`ENABLE_BANK_SERVING`) and cleaning `Concept` canonical keys.
- **High false-accept rate (> 0.15) on `SHORT_ANSWER`**: Students accumulate unearned `p_know` and `Mastery XP`, inflating **Projected Exam Score** above actual exam readiness. Fix by adding specific `key_points` rubrics to bank `SHORT` items and checking `QuizService._evaluate_short_answer` thresholds.
- **Low inter-rater kappa (< 0.60)**: Indicates ambiguous question stems or incomplete `expected_answer` rubrics rather than purely grader error — hold out or revise affected bank items before reporting grading accuracy claims.
