# Adaptive Mastery, Study Plan & Hint Tutor Frontend

This document describes the adaptive learning UI added to `frontend/` (React 19 + Vite + TypeScript) on top of the existing PADAM layout and CSS design tokens (`frontend/src/styles.css`).

Every adaptive screen and in-quiz control is **strictly gated by backend feature flags** and stays hidden and inert when those flags are turned off.

---

## 1. Architecture & Feature Probe (`B1`)

| Module | Responsibility |
|---|---|
| `frontend/src/services/adaptiveFeatures.ts` | Probes `GET /api/v1/adaptive/features` once per browser session, caches capability flags in memory, and falls back gracefully on `404` for older backends without surfacing error toasts. |
| `frontend/src/hooks/useAdaptiveFeatures.ts` | React hook subscribing to session capability state (`mastery`, `plan`, `concepts`, `hint`, `conceptTargetedPractice`, `probedReadEndpoints`, `probedHint`). |
| `frontend/src/utils/examDateStorage.ts` | Reads/writes browser-only exam target dates under `localStorage` key `padam_exam_date_<subjectId>`, wrapped in `try/catch` with graceful `storageOk` degradation if storage is blocked or full. |

### Probe Semantics
- **Capabilities endpoint (`GET /api/v1/adaptive/features`)**: Called once per authenticated session (zero DB writes, always returns `200` with `{ adaptive_plan, mastery_gamification, hint_tutor, concept_targeted_practice }`). Results are cached in memory and cleared on logout (`auth:cleared` / `resetAdaptiveFeatureCache()`).
- **404 fallback for older backends**: If `/adaptive/features` returns `404`, the probe falls back silently to probing `mastery`, `plan`, and `concepts` once a `subject_id` is available, and sets `hint = false` and `conceptTargetedPractice = false`. Any `404` sets that feature flag to `false` without error toasts.

---

## 2. Routes & Screens

### 2.1 `/adaptive` — Adaptive Mastery, Plan & Concept Map (`AdaptiveStudy.tsx`)

The **Adaptive Mastery** sidebar link in [AppShell.tsx](file:///d:/adaptive%20tutor%204th%20year/PROJECT/frontend/src/layouts/AppShell.tsx) renders only when at least one read feature (`mastery`, `plan`, or `concepts`) is enabled. A dedicated route was chosen over cramming three data-dense panels into the root dashboard so the existing Dashboard (`Dashboard.tsx`) stays unchanged when flags are off or cold-start users log in.

1. **Mastery Dashboard (`MasteryDashboardPanel.tsx`)**
   - **Projected Exam Score**: Displayed inside a `.ring.large` dial rounded to whole marks and prefixed with `"about "` (e.g., `about 68 / 100 marks`), along with mark share percentage and the backend `uncertainty_note`.
   - **Honest Cold-Start / Missing-Weights States**:
     - When `reliability === "insufficient_evidence"`, the projected score dial and headline explicitly suppress numeric mark projections and display a progress bar (`<eventsDone> / <minEvents> answers` needed to unlock).
     - When `reliability === "no_weights"`, displays an explanation that reviewed past-paper weights are unavailable for the subject.
   - **Exam Date Picker (Browser-only)**: Lets the student pick or clear a custom `YYYY-MM-DD` date (`localStorage`), updating `/adaptive/mastery`, `/adaptive/plan`, and `/adaptive/concepts`. Displays an `"Assumed date"` badge whenever `assumed_exam_date` is `true`, and an inline notice if `localStorage` throws.
   - **Supporting Metrics & Evidence Breakdown**: Per-module mark projection bars (with `≥ 70% Ready` cue), review-day streak counter + freezes (`❄ X / 2`, rule explained verbatim: recall below 80%), Mastery XP Today vs daily cap, Mastered Concepts count, Recent Mastery Badges, and Confidence Calibration (or count remaining until calibration unlocks). No leaderboard or peer comparison appears on this screen.

2. **Today's Recommended Plan (`TodaysPlanPanel.tsx`)**
   - **Budget Selector**: `20 min`, `45 min` (default), `90 min`.
   - **Cards**: Concept name, module, formatted activity, estimated minutes, expected exam marks gained badge, and collapsible `"Why this?"` explanation panel showing predicted recall, days since last practice, and past-paper evidence (`weight_papers_count`, `weight_items_count`).
   - **Calm Fallback Mode**: When `fallback_used === true`, displays a non-alarming informational banner (`"Using the standard recommendations until you have more history."`) and omits scheduler-only mark gain figures.
   - **Start Action**: When `concept_targeted_practice` is enabled and the card has `concept_id`, routes to `/practice` with `conceptId`, `module`, and `topic`, sending `concept_id` on generation and displaying `"Practising: <concept>"` in the practice header. If notes for that concept are insufficient, the backend returns `concept_targeting = "fallback_module"` and the UI displays `"Not enough notes found for this concept, practising the module instead"`. When disabled, falls back cleanly to module-level `MODULE_PRACTICE`.

3. **Concept Memory Map (`ConceptMapPanel.tsx`)**
   - Sort controls: `Review due soonest`, `Exam weight (highest)`, `Recall (lowest)`.
   - Concepts grouped by module with colour **plus** non-colour text cues (`Recall low`, `Due soon`, `Steady`, `Unpractised`), weight in marks, and review-due status.
   - Selecting any concept updates the detail panel with an accessible **inline SVG forgetting curve** over `[0..horizon_days]` showing:
     - Projected recall curve (no further practice),
     - Review threshold dashed reference line (default `80%`),
     - Exam date vertical marker (marks `p_exam`),
     - Review-due-in-days marker, and caption `"Predicted recall if you do not practise"`.

### 2.2 In-Quiz Tutor & Telemetry Controls (`QuestionTutorControls.tsx`)

Integrated into all three assessment flows without modifying their default behaviour when flags are off:
- **Knowledge Check** (`Practice.tsx` tab `KNOWLEDGE_CHECK`)
- **Exam Practice** (`Practice.tsx` tab `EXAM_PRACTICE`)
- **Daily Task Verification** (`TaskCard.tsx` verification modal)

Features rendered only when enabled:
- **Grounded Hint Ladder (`source = "quiz" | "exam_practice" | "daily_task"`)**:
  - Sends `question_ref: { source, id }` (never sending client-side answers).
  - Displays progressive hints (`Level 1`..`max_level_allowed`) with retrieval source citations (document title, module, page/slide) when grounded.
  - Styles Level 4 as `"Full solution"` (`warning` badge).
  - Enforces per-source cap (`4` for `quiz` and `exam_practice`, `3` for `daily_task`) and disables the hint button at cap or on `409` graded refusal.
  - Handles ungrounded responses gently (`grounded: false`: notes course materials did not cover the concept cleanly and does **not** penalize `hints_used`).
  - Handles `429` rate limits with a friendly cooldown notice (`"Hint limit reached for now. Take a moment to review your notes and try again soon."`) and treats `404` as flag-off cleanly.
- **Skippable Confidence Rating & Timing Telemetry**:
  - Optional 1–5 confidence pill bar (`1 · Guessing` .. `5 · Very sure`) with `"Skip"` toggle.
  - Tracks per-question `max_level_reached` -> `hints_used` and elapsed `response_ms` using existing optional additive fields on submit payloads when any adaptive/tutor feature is enabled. When all flags are off, submit payloads are unchanged.

---

## 3. Endpoints & Request/Response Summary

| Endpoint | Used For | Flag-Off Handling (`404`) |
|---|---|---|
| `GET /api/v1/adaptive/features` | Session capabilities (`adaptive_plan`, `mastery_gamification`, `hint_tutor`, `concept_targeted_practice`) | Always `200` (if `404` on older backend, falls back to read probes) |
| `GET /api/v1/adaptive/mastery?subject_id=&exam_date=` | Projected score, streaks, XP, badges, calibration | Cached `mastery = false`; UI hidden |
| `GET /api/v1/adaptive/plan?subject_id=&minutes=&exam_date=` | Ranked study plan (`20`/`45`/`90` min) + fallback notice | Cached `plan = false`; UI hidden |
| `GET /api/v1/adaptive/concepts?subject_id=&exam_date=` | Per-module concept list, `p_exam`, 21-day SVG curve | Cached `concepts = false`; UI hidden |
| `POST /api/v1/tutor/hint` | Server-resolved `question_ref` hint (`level`, citations, `leakage_checked`) | Cached `hint = false`; button hidden |

---

## 4. Synthetic Mock Mode (`VITE_MOCK_API=1`)

For visual verification, demos, and screenshots without a live database or LLM key:

```powershell
cd frontend
$env:VITE_MOCK_API = "1"
npm run dev -- --port 4173
```

- Renders a prominent **`MOCK MODE`** badge in the topbar and a **`SYNTHETIC MOCK MODE ACTIVE`** switcher banner on `/adaptive` allowing instant inspection of:
  - `ok` (projected score `about 68`, scheduler recommendations, forgetting curve)
  - `insufficient_evidence` (locked projection + progress bar)
  - `no_weights` (missing PYQ weights message)
  - `fallback` (non-alarming standard recommendation banner)
- On quiz/exam practice questions, exposes a `Mock hint: Grounded / Ungrounded` toggle to inspect both grounded citation hints and ungrounded fallback notices.
- **Production build guarantee**: Dynamic `import('../mocks/adaptiveFixtures')` sits behind `if (IS_MOCK_API)` (`import.meta.env.VITE_MOCK_API === '1'`). Production builds (`npm run build` without `VITE_MOCK_API=1`) tree-shake all fixture code and synthetic strings out of `frontend/dist/`.

---

## 5. Verification Screenshots (`docs/screens/`)

Captured in synthetic mock mode (`VITE_MOCK_API=1`) across desktop (`1280x800`) and phone (`390x844`) viewports:

- Mastery dashboard (`ok`): [mastery_ok_desktop.png](file:///d:/adaptive%20tutor%204th%20year/PROJECT/docs/screens/mastery_ok_desktop.png) · [mastery_ok_phone.png](file:///d:/adaptive%20tutor%204th%20year/PROJECT/docs/screens/mastery_ok_phone.png)
- Mastery dashboard (`insufficient_evidence`): [mastery_insufficient_desktop.png](file:///d:/adaptive%20tutor%204th%20year/PROJECT/docs/screens/mastery_insufficient_desktop.png) · [mastery_insufficient_phone.png](file:///d:/adaptive%20tutor%204th%20year/PROJECT/docs/screens/mastery_insufficient_phone.png)
- Today's plan (scheduler): [plan_scheduler_desktop.png](file:///d:/adaptive%20tutor%204th%20year/PROJECT/docs/screens/plan_scheduler_desktop.png) · [plan_scheduler_phone.png](file:///d:/adaptive%20tutor%204th%20year/PROJECT/docs/screens/plan_scheduler_phone.png)
- Today's plan (fallback): [plan_fallback_desktop.png](file:///d:/adaptive%20tutor%204th%20year/PROJECT/docs/screens/plan_fallback_desktop.png) · [plan_fallback_phone.png](file:///d:/adaptive%20tutor%204th%20year/PROJECT/docs/screens/plan_fallback_phone.png)
- Concept detail + forgetting curve SVG: [concept_detail_desktop.png](file:///d:/adaptive%20tutor%204th%20year/PROJECT/docs/screens/concept_detail_desktop.png) · [concept_detail_phone.png](file:///d:/adaptive%20tutor%204th%20year/PROJECT/docs/screens/concept_detail_phone.png)
- In-quiz hint & confidence controls: [in_quiz_hint_desktop.png](file:///d:/adaptive%20tutor%204th%20year/PROJECT/docs/screens/in_quiz_hint_desktop.png) · [in_quiz_hint_phone.png](file:///d:/adaptive%20tutor%204th%20year/PROJECT/docs/screens/in_quiz_hint_phone.png)

---

## 6. Known Limitations

1. **Browser-only Exam Date**: Target exam dates are persisted only in client `localStorage` per subject (`padam_exam_date_<subjectId>`). There is no backend user-subject exam date table yet, so dates do not sync across devices.
2. **Concept Targeting Fallback**: Only `POST /api/v1/exam-practice/generate` accepts optional `concept_id` (`KNOWLEDGE_CHECK` `/quizzes/generate` and `daily_task` verification remain unchanged). If concept-scoped retrieval finds insufficient syllabus notes, generation falls back to `MODULE_PRACTICE` (`concept_targeting = "fallback_module"`).
3. **Evaluation Scope**: UI rendering and interactions were verified using Node SSR unit tests (`npm test`) and headless Chromium screenshots in `VITE_MOCK_API=1` synthetic mode rather than live LLM/user-study evaluation.
4. **No Leaderboard**: By design, adaptive mastery metrics stay private to the individual student; existing XP leaderboard pages remain separate and unchanged.

---

## 7. How to Run the Full Smoke (`B3`)

### 7.1 Local SQLite Smoke (No LLM Key Required)

```powershell
cd backend
$env:APP_ENV = "development"
$env:DATABASE_URL = "sqlite+aiosqlite:///./smoke_dev.db"
$env:ENABLE_ADAPTIVE_PLAN = "true"
$env:ENABLE_MASTERY_GAMIFICATION = "true"
$env:ENABLE_HINT_TUTOR = "true"
$env:ENABLE_CONCEPT_TARGETED_PRACTICE = "true"
$env:ENABLE_ANSWER_EVENT_LOGGING = "true"

.venv\Scripts\alembic.exe upgrade head
.venv\Scripts\python.exe -m scripts.seed_demo_student --i-know-this-is-dev --count 1
# Starts server (in a separate terminal or background):
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# Run smoke (without --with-llm -> LLM steps print SKIPPED; exercises DEMO101 scheduler & mastery):
.venv\Scripts\python.exe -m scripts.e2e_smoke --base-url http://127.0.0.1:8000 --subject-code DEMO101
```

### 7.2 Full Smoke With LLM Generation + Submission Verification

Set `GEMINI_API_KEY` (or `GROQ_API_KEY` according to `LLM_PROVIDER`) and ensure reviewed study notes exist for the subject, then run:

```powershell
cd backend
.venv\Scripts\python.exe -m scripts.e2e_smoke --base-url http://127.0.0.1:8000 --with-llm
```

### 7.3 Postgres 16 Migration Verification

Requires Docker / local Postgres:

```powershell
# PowerShell (Windows)
powershell -ExecutionPolicy Bypass -File backend/scripts/verify_migrations_postgres.ps1
```

```bash
# POSIX / Bash
bash backend/scripts/verify_migrations_postgres.sh
```

### 7.4 One-Command Full Local Smoke (`run_local_full_smoke.ps1`)

#### Environment Files (`backend/.env` and `frontend/.env.local`)
- **`backend/.env`** (git-ignored, created from `backend/.env.example`): holds backend runtime settings including `LLM_PROVIDER=groq`, `GROQ_MODEL=llama-3.3-70b-versatile`, `GROQ_API_KEY`, and optional `GEMINI_API_KEY=` (leave blank for Groq-only mode). **You only need to paste your real `GROQ_API_KEY`** (replacing `PASTE_YOUR_GROQ_KEY_HERE`). Database, Qdrant, and feature flags are overridden per-run against throwaway containers by the smoke script.
- **`frontend/.env.local`** (optional, git-ignored, from `frontend/.env.example`): holds `VITE_API_BASE_URL=http://localhost:8000/api/v1` and `VITE_APP_ENV=development` when running the Vite frontend against a local backend.

#### Commands
1. Validate `.env` first (fails cleanly if `GROQ_API_KEY` is missing or still placeholder, without printing any secret):
```powershell
powershell -ExecutionPolicy Bypass -File backend/scripts/run_local_full_smoke.ps1 --check-env
```
2. Run the full local smoke (starts throwaway `postgres:16` + `qdrant/qdrant` containers, runs `alembic upgrade head`, seeds `DEMO101`, ingests synthetic notes, starts `uvicorn`, runs `e2e_smoke.py --with-llm`, and cleans up unless `-Keep` is passed):
```powershell
powershell -ExecutionPolicy Bypass -File backend/scripts/run_local_full_smoke.ps1
```

