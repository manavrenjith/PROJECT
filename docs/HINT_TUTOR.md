# Grounded Hint-Ladder Tutor (`ENABLE_HINT_TUTOR`)

> **Status**: Flag-gated (`ENABLE_HINT_TUTOR`, default `False`).  
> Uses the existing `HybridRetrievalService`, `RetrievalValidationService`, `LLMService`, and `prompt_builder` utilities without modifying retrieval, validation, or LLM internals.

---

## 1. Hint Ladder Levels

Endpoint: `POST /api/v1/tutor/hint` (returns `404 Not Found` when `ENABLE_HINT_TUTOR=False`).

| Level | Role | Behaviour | Leakage Check Applied? |
|---:|---|---|---|
| `1` | **Nudge** | Names the syllabus concept/skill being tested without giving deciding facts | Yes |
| `2` | **Principle + Citation** | States or closely paraphrases the relevant definition/rule from retrieved notes with source citation | Yes |
| `3` | **Partial Worked Step** | Shows an intermediate step grounded in retrieved notes and stops before the final answer | Yes |
| `4` | **Full Solution** | Provides the complete grounded explanation and final answer, prefixed with `Full Solution:` | No (answer allowed) |

---

## 2. Server-Side Question Resolution & Per-Source Caps

`POST /api/v1/tutor/hint` supports two modes:

1. **Server-side reference mode (recommended for quiz, exam practice, and daily tasks)**:
   Pass `question_ref: {"source": "quiz" | "exam_practice" | "daily_task", "id": "<question_uuid>"}`.
   - The backend looks up the stored `QuizQuestion` and verifies ownership against the calling user's `Quiz` (returning `404` for missing or unauthorized questions without revealing existence).
   - Client-supplied `question_stem`, `options`, and `correct_answer` are **ignored**; the stored ground truth is used for levels `1–3` leakage checking (`leakage_checked: true`) and level `4` answer display, and is **never** sent to `LLMService`.
   - Refuses hints (`400`) if the quiz/question has already been answered and graded (`Quiz.status == "COMPLETED"` or an existing `QuizAnswer` on the user's attempt).
   - Enforces configurable per-source maximum levels (`HINT_TUTOR_MAX_LEVEL_QUIZ=4`, `HINT_TUTOR_MAX_LEVEL_EXAM_PRACTICE=4`, `HINT_TUTOR_MAX_LEVEL_DAILY_TASK=3`). Requests above the cap fail with `400` stating the cap.
2. **Free-text mode (legacy / ad-hoc)**:
   Pass `subject_id`, `question_stem`, and optional `options` without `question_ref`. When no `correct_answer` is supplied, the leakage check is skipped and the response returns `leakage_checked: false`.

---

## 3. Grounding & Abstention Rules

1. Queries `HybridRetrievalService.search(...)` scoped to the subject code/name (and student branch/semester if available).
2. Validates candidate chunks with `RetrievalValidationService.validate(...)`.
3. If `RetrievalValidationService` abstains (`is_valid == False`) or returns zero accepted chunks, `HintTutorService` immediately returns:
   - `grounded = false`
   - `citations = []`
   - `reason = <validator rejection_reason>`
   - Honest abstention message and **no invented hint** (`LLMService` is not called).
4. When grounded, `LLMService.generate(...)` receives **only** the `<academic_context>` chunks, subject, concept, question stem, and options. Caller-supplied `correct_answer` is **never** passed into the LLM prompt.

---

## 3. Leakage Check & Its Known Limits

For Levels `1–3`, `check_hint_leakage(hint_text, correct_answer, options)` performs a deterministic post-generation check:
- Normalizes whitespace and casing.
- Checks whether the normalized `correct_answer` (or stripped option body) appears in the hint with alphanumeric boundaries.
- For MCQ requests with `options`, resolves the matching correct option text and letter (`a`–`z`) and rejects both the option text and explicit letter patterns such as `"the answer is (b)"`, `"option b"`, or `"(b)"`.
- **On failure**: regenerates **once** with a stricter anti-leakage instruction; if the retry still leaks, falls back to a deterministic templated hint built from the top validated chunk's sentences (still cited, still verified leak-free; `fallback_used = true`).

### Known Limits
- **Paraphrased or semantic leaks**: The deterministic matcher cannot detect paraphrased leaks (e.g., if the correct answer is `"4"` and the hint says `"two squared"`, or if the hint eliminates every distractor by description without naming the correct option text).
- **Free-text mode without `question_ref` or `correct_answer`**: When `question_ref` and `correct_answer` are omitted, leakage checking is skipped (`leakage_checked: false`) and hints rely on the LLM prompt directive.

---

## 4. Rate Limiting & Link to `answer_events.hints_used`

- **Per-user & per-question rate limit**: Configured via `HINT_TUTOR_MAX_REQUESTS_PER_QUESTION` (default `8`) within `HINT_TUTOR_RATE_WINDOW_SECONDS` (default `300` seconds). Exceeding the limit returns `429 Too Many Requests` with `Retry-After`.
- **`max_level_reached` -> `hints_used`**: Each grounded response returns `max_level_reached` (the highest hint level reached by this user on the question). Clients pass that count into quiz / exam-practice / daily-task submit (`hints_used`), which persists to `answer_events.hints_used` and feeds M1's hint-tempering parameter (`w_h`) and mastery XP damping.

---

## 5. Example Request & Response

### Request (`POST /api/v1/tutor/hint`)

```json
{
  "subject_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "concept": "A Star Search",
  "question_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "question_stem": "Which evaluation function does A* search minimize at each node?",
  "options": [
    "A) g(n) only",
    "B) f(n) = g(n) + h(n)",
    "C) h(n) only",
    "D) g(n) - h(n)"
  ],
  "correct_answer": "B) f(n) = g(n) + h(n)",
  "level": 2
}
```

### Response

```json
{
  "level": 2,
  "hint": "Best-first search variants combine path cost from the start state with a heuristic estimate to the goal (Module 1, p. 14).",
  "citations": [
    {
      "document_id": "doc-101",
      "document_title": "CST401 Artificial Intelligence Notes",
      "subject_code": "CST401",
      "module": "Module 1",
      "page": 14,
      "slide": null,
      "chunk_id": "doc-101_3",
      "chunk_index": 3,
      "score": 0.86
    }
  ],
  "grounded": true,
  "reason": null,
  "max_level_reached": 2,
  "max_level_allowed": 4,
  "leakage_checked": true,
  "fallback_used": false
}
```

---

## 6. What Is Not Done (Future Work)

- **No pedagogical evaluation yet**: Grounding and deterministic anti-leakage are unit-tested, but learning efficacy of the 4-level hint ladder has not been evaluated on students.
- **Planned evaluation design**: Compare treatment (hint-ladder available) vs control (no hints / direct feedback) on **later unassisted correctness** on the same concept (`hints_used = 0` at delay $\Delta t$), stratified by `max_level_reached` (`1`–`4`), measuring both immediate problem completion and delayed retention gain.
- **Hint quality grading harness (future work)**: Build an automated offline grading harness using sampled KTU questions and held-out notes to score helpfulness vs answer-leakage across levels `1–3` (including semantic/paraphrased leakage checks via rubric grading).
