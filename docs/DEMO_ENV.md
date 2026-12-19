# Local Demo Environment (`padam_demo`)

A clean, repeatable local Docker environment (`Postgres 16` + `Qdrant`) isolated from:
- any live Supabase project,
- the ephemeral `run_local_full_smoke.ps1` containers (`padam-pg16-smoke-*`, `padam-qdrant-smoke-*`), and
- `backend/.env` (never modified by `demo_env.ps1`).

---

## 1. Lifecycle Commands (`backend/scripts/demo_env.ps1`)

| Command | Action |
| :--- | :--- |
| `.\backend\scripts\demo_env.ps1 up` | Creates/starts `padam-demo-pg16` (`127.0.0.1:5435`) and `padam-demo-qdrant` (`127.0.0.1:6335`) with named volumes `padam_demo_pgdata` & `padam_demo_qdrant`, waits for health, runs `alembic upgrade head` against Postgres, and prints shell env vars (with `GROQ_API_KEY` masked). |
| `.\backend\scripts\demo_env.ps1 status` | Shows container status/ports, `alembic_version`, row counts for `subjects`, `concepts`, `document_chunks`, `pyq_items`, `question_bank_items`, and Qdrant collection `points_count`. |
| `.\backend\scripts\demo_env.ps1 reset` | Refuses if `$env:DATABASE_URL` is non-localhost; requires typing `RESET DEMO` (or `-ConfirmReset "RESET DEMO"`); removes **only** `padam_demo_*` containers/volumes, then runs `up`. |
| `.\backend\scripts\demo_env.ps1 down` | Stops `padam-demo-pg16` and `padam-demo-qdrant` while preserving both named volumes. |

---

## 2. Starting Backend & Frontend Against `padam_demo`

### Backend (PowerShell)
**One-command launcher (recommended):**
```powershell
.\backend\scripts\demo_env.ps1 up
.\backend\scripts\demo_backend.ps1
```
`demo_backend.ps1` verifies `padam-demo-pg16` and `padam-demo-qdrant` are running, refuses if `DATABASE_URL` is non-localhost, exports the `padam_demo` URLs + Groq settings from `backend/.env` (without printing secrets), enables `ENABLE_ANSWER_EVENT_LOGGING`, `ENABLE_ADAPTIVE_PLAN`, `ENABLE_MASTERY_GAMIFICATION`, `ENABLE_HINT_TUTOR`, and `ENABLE_CONCEPT_TARGETED_PRACTICE`, keeps `ENABLE_ADAPTIVE_EXPERIMENTS=false`, prints `TARGET: 127.0.0.1:5435/padam_demo, qdrant 127.0.0.1:6335`, and starts `uvicorn` on `127.0.0.1:8000`.

Manual equivalent in a fresh PowerShell terminal from the repository root (`backend/.env` stays untouched):

```powershell
.\backend\scripts\demo_env.ps1 up

cd backend
$env:APP_ENV = "development"
$env:DATABASE_URL = "postgresql+asyncpg://padam_demo:padam_demo_local@127.0.0.1:5435/padam_demo"
$env:QDRANT_URL = "http://127.0.0.1:6335"
$env:QDRANT_API_KEY = ""
$env:QDRANT_COLLECTION_NAME = "ktu_s7_knowledge"
$env:LLM_PROVIDER = "groq"
# Set $env:GROQ_API_KEY if not already loaded from backend/.env

.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### Frontend (PowerShell, separate terminal)
```powershell
cd frontend
$env:VITE_API_BASE_URL = "http://127.0.0.1:8000/api/v1"
npm run dev
```

---

## 3. Creating Admin & Student Accounts

Run from `backend/` **in the same shell where `$env:DATABASE_URL` points to `127.0.0.1:5435/padam_demo`**:

### Admin Account
```powershell
cd backend
$env:DATABASE_URL = "postgresql+asyncpg://padam_demo:padam_demo_local@127.0.0.1:5435/padam_demo"
.\.venv\Scripts\python.exe -m app.cli.create_admin demo_admin demo_admin@ktu.local "DemoAdmin123!" --branch CSE --semester S3
```

### Student Account
Register via the frontend UI (`/register`) or `POST /api/v1/auth/register`:
```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/auth/register" `
  -ContentType "application/json" `
  -Body '{"username":"demo_student","email":"demo_student@ktu.local","password":"DemoStudent123!"}'
```

---

## 4. What Is Empty After `reset`

After `.\backend\scripts\demo_env.ps1 reset`:
- **Postgres (`padam_demo`):** All Alembic migrations are applied (`alembic_version = a6c8e2f5d706`), and every table is empty (`0` rows in `users`, `subjects`, `concepts`, `academic_documents`, `document_chunks`, `pyq_items`, `question_bank_items`, `quizzes`, `daily_tasks`, etc.).
- **Qdrant (`http://127.0.0.1:6335`):** No collections and `0` vector points exist until documents are ingested.

---

## 5. Confirming the Backend Is NOT Pointing at Supabase

1. **Check the backend shell's `DATABASE_URL`:**
   ```powershell
   $env:DATABASE_URL
   # Must be: postgresql+asyncpg://padam_demo:padam_demo_local@127.0.0.1:5435/padam_demo
   ```
2. **Check `QDRANT_URL`:**
   ```powershell
   $env:QDRANT_URL
   # Must be: http://127.0.0.1:6335
   ```
3. **Verify live row counts match local Docker:**
   Run `.\backend\scripts\demo_env.ps1 status` and confirm `subjects` / `document_chunks` counts match what you see in the running app.
4. **Refusal guard:** `demo_env.ps1 up` and `reset` automatically abort (`SAFETY REFUSAL`) if `$env:DATABASE_URL` is set to any host other than `127.0.0.1` or `localhost`.
