#!/usr/bin/env bash
#
# Run the Celery worker (and optionally beat) for the v3-backend.
#
# Only useful when JOB_BACKEND=celery in the selected .env file. The
# FastAPI process itself does not run scheduled work in that mode — this
# script is the deploy unit that does.
#
# Usage:
#   scripts/celery.sh [-e dev|dev_tunnel|prod] [options]
#
# Options:
#   -e, --env ENV     APP_ENV to run under (default: dev)
#   -m, --mode MODE   What to run: "worker" (default), "beat", or "both".
#                     "both" runs beat embedded in the worker via -B —
#                     fine for single-replica dev. In prod, run beat on
#                     EXACTLY ONE replica (--mode beat) and the rest as
#                     plain workers (--mode worker), to avoid duplicate
#                     scheduled fires.
#   -l, --log-level LVL  Celery log level (default: info)
#   -h, --help        Show this help
#
# Examples:
#   scripts/celery.sh                              # dev worker + embedded beat
#   scripts/celery.sh -e prod -m worker            # prod, worker only
#   scripts/celery.sh -e prod -m beat              # prod, beat only (one replica)
#   scripts/celery.sh -e dev_tunnel -m both
#
# Requires `celery` to be installed in the venv. If JOB_BACKEND=celery
# but Celery isn't installed, this will fail with ModuleNotFoundError —
# install it via `pip install -r requirements.txt` after uncommenting
# the celery lines there.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${PROJECT_ROOT}"

APP_ENV="${APP_ENV:-dev}"
MODE="worker"
LOG_LEVEL="info"

usage() {
    awk '
        /^# Run the Celery/   { in_block = 1 }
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
        -m|--mode)
            if [[ $# -lt 2 ]]; then echo "ERROR: $1 requires a value" >&2; exit 2; fi
            MODE="$2"; shift 2;;
        -l|--log-level)
            if [[ $# -lt 2 ]]; then echo "ERROR: $1 requires a value" >&2; exit 2; fi
            LOG_LEVEL="$2"; shift 2;;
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

case "${MODE}" in
    worker|beat|both) ;;
    *)
        echo "ERROR: --mode must be worker | beat | both (got '${MODE}')" >&2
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

# --- Build celery invocation ------------------------------------------------
# `celery -A schedulers.celery_app` imports schedulers/celery_app.py, which constructs
# the Celery instance (`celery_app`) and registers every task at import
# time via schedulers/celery_registry.py.
CMD=("${VENV_PY}" -m celery -A schedulers.celery_app)

case "${MODE}" in
    worker)
        CMD+=(worker -l "${LOG_LEVEL}")
        ;;
    beat)
        CMD+=(beat -l "${LOG_LEVEL}")
        ;;
    both)
        # -B embeds beat in the worker — single-process; do NOT use this
        # if more than one replica runs the same script (every beat tick
        # would fire on every replica).
        CMD+=(worker -B -l "${LOG_LEVEL}")
        ;;
esac

echo "→ APP_ENV=${APP_ENV} ${CMD[*]}" >&2
exec env APP_ENV="${APP_ENV}" "${CMD[@]}"
