#!/usr/bin/env bash
#
# Run the FastAPI backend.
#
# Wraps `uvicorn` with the project's APP_ENV convention. APP_ENV selects which
# .env file commons/config loads, and the script picks sensible defaults per env
# (reload on in dev, off in prod, etc.).
#
# Usage:
#   scripts/run.sh [-e dev|dev_tunnel|prod] [options]
#
# Options:
#   -e, --env ENV         APP_ENV to run under (default: dev)
#   -p, --port PORT       Port to bind (default: 8000)
#       --host HOST       Host to bind (default: 127.0.0.1 for dev/dev_tunnel,
#                                                  0.0.0.0 for prod)
#   -w, --workers N       Number of uvicorn workers (default: 1)
#                         WARNING: workers > 1 makes the in-process APScheduler
#                         fire each job N times. Only safe if you have split
#                         the scheduler into a dedicated worker process.
#       --reload          Force file-watch reload (default in dev/dev_tunnel)
#       --no-reload       Disable reload (default in prod)
#   -h, --help            Show this help
#
# Examples:
#   scripts/run.sh                          # dev on 127.0.0.1:8000 with reload
#   scripts/run.sh -e dev_tunnel
#   scripts/run.sh -e prod
#   scripts/run.sh -e prod -w 4 --no-reload  # prints scheduler-duplication warning
#   scripts/run.sh -p 9000

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${PROJECT_ROOT}"

APP_ENV="${APP_ENV:-dev}"
PORT="8000"
HOST=""
WORKERS=""
RELOAD=""

usage() {
    awk '
        /^# Run the FastAPI/  { in_block = 1 }
        in_block && /^[^#]/   { exit }
        in_block              { sub(/^# ?/, ""); print }
    ' "${BASH_SOURCE[0]}"
    exit "${1:-1}"
}

# --- Parse flags ------------------------------------------------------------
while [[ $# -gt 0 ]]; do
    case "$1" in
        -e|--env)
            if [[ $# -lt 2 ]]; then echo "ERROR: $1 requires a value" >&2; exit 2; fi
            APP_ENV="$2"; shift 2;;
        -p|--port)
            if [[ $# -lt 2 ]]; then echo "ERROR: $1 requires a value" >&2; exit 2; fi
            PORT="$2"; shift 2;;
        --host)
            if [[ $# -lt 2 ]]; then echo "ERROR: $1 requires a value" >&2; exit 2; fi
            HOST="$2"; shift 2;;
        -w|--workers)
            if [[ $# -lt 2 ]]; then echo "ERROR: $1 requires a value" >&2; exit 2; fi
            WORKERS="$2"; shift 2;;
        --reload)
            RELOAD=1; shift;;
        --no-reload)
            RELOAD=0; shift;;
        -h|--help)
            usage 0;;
        *)
            echo "ERROR: unknown argument: $1" >&2
            usage 2;;
    esac
done

# --- Validate environment ---------------------------------------------------
case "${APP_ENV}" in
    dev|dev_tunnel|prod) ;;
    *)
        echo "ERROR: APP_ENV must be dev | dev_tunnel | prod (got '${APP_ENV}')" >&2
        exit 2;;
esac

# shellcheck source=_bootstrap.sh
source "${SCRIPT_DIR}/_bootstrap.sh"
ensure_venv "${PROJECT_ROOT}"   # creates .venv on first run; sets VENV_PY

ENV_FILE="${PROJECT_ROOT}/.env.${APP_ENV}"
if [[ ! -f "${ENV_FILE}" ]]; then
    echo "ERROR: env file not found: ${ENV_FILE}" >&2
    echo "       Copy .env.${APP_ENV}.example → .env.${APP_ENV} and fill in real values." >&2
    exit 2
fi

# --- Apply env-specific defaults for unset flags ---------------------------
if [[ -z "${HOST}" ]]; then
    case "${APP_ENV}" in
        prod) HOST="0.0.0.0";;
        *)    HOST="127.0.0.1";;
    esac
fi

if [[ -z "${WORKERS}" ]]; then
    WORKERS=1
fi

if [[ -z "${RELOAD}" ]]; then
    case "${APP_ENV}" in
        prod) RELOAD=0;;
        *)    RELOAD=1;;
    esac
fi

# --- Sanity checks ----------------------------------------------------------
if ! [[ "${WORKERS}" =~ ^[0-9]+$ ]] || [[ "${WORKERS}" -lt 1 ]]; then
    echo "ERROR: --workers must be a positive integer (got '${WORKERS}')" >&2
    exit 2
fi

if ! [[ "${PORT}" =~ ^[0-9]+$ ]] || [[ "${PORT}" -lt 1 ]] || [[ "${PORT}" -gt 65535 ]]; then
    echo "ERROR: --port must be 1-65535 (got '${PORT}')" >&2
    exit 2
fi

# Workers > 1 with the in-process scheduler fires every job N times. Worth a
# very loud warning since it's silent corruption (duplicate side effects).
if [[ "${WORKERS}" -gt 1 ]]; then
    cat >&2 <<'EOF'
WARNING: --workers > 1 spawns one APScheduler instance per worker.
         Every scheduled job will fire once per worker (N× duplicates).
         Only safe if the scheduler has been split into a dedicated process
         and the API workers no longer import jobs/registry.py at startup.
EOF
fi

# uvicorn explicitly forbids --reload with --workers > 1.
if [[ "${RELOAD}" == "1" && "${WORKERS}" -gt 1 ]]; then
    echo "ERROR: --reload cannot be combined with --workers > 1 (uvicorn limitation)" >&2
    exit 2
fi

# --- Build uvicorn invocation ----------------------------------------------
ARGS=(main:app --host "${HOST}" --port "${PORT}")
if [[ "${RELOAD}" == "1" ]]; then
    ARGS+=(--reload)
else
    ARGS+=(--workers "${WORKERS}")
fi

echo "→ APP_ENV=${APP_ENV} uvicorn ${ARGS[*]}" >&2
exec env APP_ENV="${APP_ENV}" "${VENV_PY}" -m uvicorn "${ARGS[@]}"
