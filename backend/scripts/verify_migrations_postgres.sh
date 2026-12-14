#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [[ -x "${BACKEND_DIR}/.venv/bin/python" ]]; then
  PYTHON_BIN="${BACKEND_DIR}/.venv/bin/python"
elif [[ -x "${BACKEND_DIR}/.venv/Scripts/python.exe" ]]; then
  PYTHON_BIN="${BACKEND_DIR}/.venv/Scripts/python.exe"
else
  PYTHON_BIN="python3"
fi

CONTAINER_NAME="padam-pg16-verify-$$"
FAILED_STEP="init"

cleanup() {
  if [[ "${FAILED_STEP}" != "docker_check" ]]; then
    docker rm -f "${CONTAINER_NAME}" >/dev/null 2>&1 || true
  fi
}
on_error() {
  echo "FAIL [${FAILED_STEP}]" >&2
  exit 1
}
trap cleanup EXIT
trap on_error ERR

# 1. Check Docker is available and daemon is running
FAILED_STEP="docker_check"
if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
  echo "FAIL [docker_check]: Docker daemon is not running or unavailable. Start Docker and retry." >&2
  exit 1
fi

# 2. Find a free local TCP port and start throwaway postgres:16
FAILED_STEP="start_postgres"
PORT=$("${PYTHON_BIN}" -c "import socket; s=socket.socket(); s.bind(('127.0.0.1', 0)); print(s.getsockname()[1]); s.close()")
docker run -d --name "${CONTAINER_NAME}" \
  -e POSTGRES_USER=padam \
  -e POSTGRES_PASSWORD=padam_test_pw \
  -e POSTGRES_DB=padam_mig_test \
  -p "${PORT}:5432" \
  postgres:16 >/dev/null

FAILED_STEP="wait_postgres"
READY=0
for _ in $(seq 1 30); do
  if docker exec "${CONTAINER_NAME}" pg_isready -U padam -d padam_mig_test >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 1
done
if [[ "${READY}" -ne 1 ]]; then
  echo "FAIL [wait_postgres]: Postgres container did not become ready within 30s." >&2
  exit 1
fi

export DATABASE_URL="postgresql+asyncpg://padam:padam_test_pw@127.0.0.1:${PORT}/padam_mig_test"
cd "${BACKEND_DIR}"

FAILED_STEP="alembic_upgrade_head_1"
"${PYTHON_BIN}" -m alembic upgrade head

FAILED_STEP="alembic_downgrade_pre_adaptive"
"${PYTHON_BIN}" -m alembic downgrade c2f4a8b1d902

FAILED_STEP="alembic_upgrade_head_2"
"${PYTHON_BIN}" -m alembic upgrade head

FAILED_STEP="python_smoke_test"
"${PYTHON_BIN}" -m scripts.verify_migrations_postgres_smoke

echo "PASS: Postgres 16 migration upgrade/downgrade/upgrade and smoke test succeeded."
