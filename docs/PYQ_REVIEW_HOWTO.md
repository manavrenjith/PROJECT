# PYQ Concept Review How-To

How to review `content/2019/CS/S3/_parsed/pyq_concept_review_sheet.csv` and apply concept tags to `padam_demo`.

---

## 1. Filling `pyq_concept_review_sheet.csv`

Open `content/2019/CS/S3/_parsed/pyq_concept_review_sheet.csv` in Excel, LibreOffice Calc, or VS Code.

Each row shows:
- `paper_code`, `module`, `question_no`, `question_text`
- `suggested_concept_key`, `suggested_concept_topic`, `confidence`, `score`
- `cross_module_candidate` (populated when a concept from a *different* module strongly matches)
- `module_concepts_numbered` — numbered options for that module, e.g.:
  `1: cst201.m1.slc (System Life Cycle...) | 2: cst201.m1.complexity (Space/Time Complexity...) | 3: ...`

Fill **only** `reviewer_choice` (and optionally `reviewer_notes`):
- **`ok`** — accept `suggested_concept_key`
- **`1`, `2`, `3`, ...** — pick that numbered concept from `module_concepts_numbered`
- **`0`** — none of these (leaves `concept_id` unassigned)

### Filled-in Example Row

| paper_code | module | question_no | question_text | suggested_concept_key | confidence | module_concepts_numbered | reviewer_choice |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `December 2022` | `Module 1` | `1` | `Compute the time complexity of linear search algorithm...` | `cst201.m1.complexity_calculation` | `high` | `1: cst201.m1.slc (...) \| 2: cst201.m1.complexity_calculation (...) \| 3: ...` | `ok` |

---

## 2. How the Wilson 95% Gate Works

The review sheet includes **all** `medium`, `low`, and `cross_module_candidate` rows plus a random sample of **30 `high`-confidence rows**.

When `apply_pyq_concept_reviews.py` runs:
1. It computes `agreement_rate = high_agreed / high_sample_n` on the sampled `high`-confidence rows (where `reviewer_choice == "ok"` counts as agreement).
2. It computes the **Wilson 95% lower bound** (`wilson_95_low`).
3. Remaining unreviewed `high`-confidence rows are bulk-accepted **only if** `high_sample_n >= 30` AND `wilson_95_low >= 0.80` (e.g., at least `28/30` agreements gives `wilson_95_low = 0.7866` — fails; `29/30` gives `0.8333` — passes).
4. If the gate fails, explicit human decisions are still applied, and remaining `high`-confidence rows are left untouched.

---

## 3. Exact Commands to Apply (Dry-Run First, Then `--yes`)

Make sure `padam_demo` is running and `DATABASE_URL` / `QDRANT_URL` are exported in the same shell:

```powershell
.\backend\scripts\demo_env.ps1 up

cd backend
$env:APP_ENV = "development"
$env:DATABASE_URL = "postgresql+asyncpg://padam_demo:padam_demo_local@127.0.0.1:5435/padam_demo"
$env:QDRANT_URL = "http://127.0.0.1:6335"

# 1. Dry-run (prints TARGET line, agreement rate, wilson_95_low, gate_passed; writes nothing)
.\.venv\Scripts\python.exe -m scripts.apply_pyq_concept_reviews

# 2. Apply to padam_demo (requires --yes and --i-know-this-is-dev)
.\.venv\Scripts\python.exe -m scripts.apply_pyq_concept_reviews --yes --i-know-this-is-dev
```
