# PADAM Question Bank (`question_bank_items`)

Foundation layer for storing curated practice and evaluation items, running human review, isolating a frozen held-out test set, and tracking descriptive per-item statistics.

---

## 1. Schema

### `question_bank_items`
Created in Alembic revision `f5b7d1e4c605` (parent `e4f6c0d3a504`).

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | Primary key |
| `subject_id` | UUID FK -> `subjects.id` (`CASCADE`) | Indexed |
| `concept_id` | UUID FK -> `concepts.id` (`SET NULL`) | Nullable, indexed |
| `module` | `VARCHAR(100)` | Optional module label |
| `source` | `VARCHAR(20)` | Check: `PYQ \| LLM_DRAFT \| MANUAL` |
| `pyq_item_id` | UUID FK -> `pyq_items.id` (`SET NULL`) | Nullable reference to source PYQ row |
| `question_type` | `VARCHAR(20)` | Check: `MCQ \| SHORT \| LONG` |
| `stem` | `TEXT` | Non-empty check constraint |
| `options` | `JSON` | Nullable; required for `MCQ` |
| `correct_answer` | `TEXT` | Plain text or JSON-encoded answer; required non-empty for `MCQ` |
| `key_points` | `JSON` | Nullable JSON list for `SHORT`/`LONG` rubric grading |
| `marks` | `NUMERIC(6, 2)` | Nullable; `> 0` when present |
| `citation` | `JSON` | Nullable `{document_id, page, chunk_ids, ...}` grounding reference |
| `content_hash` | `VARCHAR(64)` | SHA-256 of normalized `(question_type, stem, options)`; unique per `subject_id` (`uq_question_bank_items_subject_hash`) |
| `status` | `VARCHAR(20)` | Check: `DRAFT \| REVIEWED \| RETIRED` (default `DRAFT`) |
| `reviewed_by` | `VARCHAR(128)` | Salted SHA-256 hash using `LEARNER_HASH_SALT` (never cleartext PII) |
| `reviewed_at` | `TIMESTAMPTZ` | Review timestamp |
| `held_out` | `BOOLEAN` | Default `false`; `NOT held_out OR frozen_at IS NOT NULL` |
| `frozen_at` | `TIMESTAMPTZ` | Timestamp when frozen into held-out set |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | Audit timestamps |

### `answer_events` extension
`answer_events` already contained `response_ms`, `confidence`, and `hints_used`. Revision `f5b7d1e4c605` adds only:
- `bank_item_id`: nullable UUID FK -> `question_bank_items.id` (`ON DELETE SET NULL`), indexed (`ix_answer_events_bank_item_id`).

When submissions carry no `bank_item_id` (all live requests today), `bank_item_id` stays `NULL`.

---

## 2. Item Lifecycle

```
  (LLM capture when ENABLE_QUESTION_BANK_CAPTURE=true)
  (or script import from pyq_items / manual curation)
                         │
                         ▼
                     [ DRAFT ]
                         │
        scripts/bank_import_reviews.py
          ├── approve / edit ──▶ [ REVIEWED ] ──▶ scripts/bank_freeze_heldout.py
          │                                              │
          └── reject ──────────▶ [ RETIRED ]             ▼
                                             [ REVIEWED + held_out=true + frozen_at ]
                                                (IRREVERSIBLE / IMMUTABLE)
```

---

## 3. End-to-End Review Workflow Commands

All commands run from `backend/`:

1. **Seed drafts from eligible `pyq_items` rows** (skips rows without `correct_answer` or `key_points` and prints exact skip counts & reasons):
   ```powershell
   .\.venv\Scripts\python.exe -m scripts.bank_from_pyq --subject CST401 --answers-csv pyq_answers.csv
   ```

2. **Export `DRAFT` items for human review**:
   ```powershell
   .\.venv\Scripts\python.exe -m scripts.bank_export_drafts --output drafts.csv --subject CST401
   ```
   Fill `decision` (`approve`, `edit`, `reject`), optional `edited_stem` / `edited_options` / `edited_answer`, and `reviewer_name`.

3. **Dry-run review import** (checks frozen items and duplicate-hash collisions without committing):
   ```powershell
   .\.venv\Scripts\python.exe -m scripts.bank_import_reviews --input drafts.csv --dry-run
   ```

4. **Apply review decisions** (stores salted hash of `reviewer_name`, recomputes `content_hash` on edits, refuses edits creating duplicates):
   ```powershell
   .\.venv\Scripts\python.exe -m scripts.bank_import_reviews --input drafts.csv
   ```

5. **Freeze stratified held-out items** (by concept and module; irreversible):
   ```powershell
   .\.venv\Scripts\python.exe -m scripts.bank_freeze_heldout --subject CST401 --per-concept-min 2 --seed 42
   ```

6. **Inspect descriptive item statistics** (safe with zero observations):
   ```powershell
   .\.venv\Scripts\python.exe -m scripts.bank_item_stats --subject CST401 --min-attempts 10
   ```

---

## 4. Why Held-Out Items Must Never Be Served

1. **Evaluation contamination**: If held-out delayed-test items appear during daily practice or knowledge checks, post-test gains conflate item memorization with true latent mastery retention.
2. **Freeze immutability**: Once `held_out = true` and `frozen_at` is set, service helpers (`update_bank_item`, `apply_review_decision`, `unfreeze_item`) raise `FrozenItemError`, and `select_items(..., exclude_held_out=True)` filters them out at SQL level (`held_out IS FALSE AND frozen_at IS NULL`).
3. **Minimum pool size before freezing**: We recommend at least **5 `REVIEWED` items per concept** before freezing **1–2 held-out items** (`per_concept_min = 1` or `2`). Under the assumption that a typical 14-day pilot touches each active concept 2–3 times for practice without repeating identical items within a 14-day `recently_seen_days` window, leaving `>= 3` un-frozen `REVIEWED` practice items per concept avoids practice exhaustion while reserving 1–2 unbiased items for the delayed test.

---

## 5. Descriptive Statistics & Difficulty Modelling Readiness

- `app/learner/items.py` computes **descriptive only** statistics: attempt count, raw correct rate, 95% Wilson score interval, empirical-Bayes shrunk correct rate toward the concept mean (`prior_strength = 10`), and a low-sample flag (`attempts < N`).
- **Why no IRT / Rasch difficulty model yet**: Stable 1PL/Rasch item difficulty estimation (`b_i`) requires **at least 30 distinct student responses per item across items with overlapping students/concepts** (with 2PL/discrimination requiring 100+). Fitting difficulty parameters before ~30 responses/item overfits early pilot noise and destablizes BKT parameter updates.

---

## 6. What Is NOT Done Yet & Next Steps

### Not Implemented Yet
- **Bank serving in live endpoints**: `QuizService`, `ExamPracticeService`, and `DailyTaskService` still generate fresh LLM questions; `select_items` is library-only and NOT wired into any API request path.
- **Difficulty modelling**: No Rasch/IRT difficulty parameter in BKT or scheduler yet.
- **Frontend review UI**: All review actions currently use the CSV export/import scripts (`bank_export_drafts.py`, `bank_import_reviews.py`).

### Next Steps
1. Run `bank_from_pyq.py` (with curated answer keys) and/or enable `ENABLE_QUESTION_BANK_CAPTURE=true` in staging to accumulate drafts across target subjects.
2. Review drafts via CSV to build `>= 5` `REVIEWED` items per core concept, then run `bank_freeze_heldout.py`.
3. Wire `select_items` behind a separate feature flag for pilot practice delivery and ensure `QuizQuestion.metadata_json["bank_item_id"]` is populated so submissions log `answer_events.bank_item_id`.
4. After collecting `>= 30` responses per item, evaluate integrating per-item difficulty into `app/learner/`.
