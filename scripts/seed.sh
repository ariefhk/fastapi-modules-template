#!/usr/bin/env bash
#
# Seed the database with module-defined sample data.
#
# Wraps `python -m databases.seeds` with the project's APP_ENV convention. Seeds
# are idempotent — re-running this script does not create duplicates.
# Each module's seed data lives in modules/<name>/seeds.py and is executed
# in the order defined by databases/seeds.py::seed_all.
#
# Usage:
#   scripts/seed.sh [-e dev|dev_tunnel|prod]
#
# Environment overrides:
#   APP_ENV=...          Same as -e flag.
#   SEED_YES=1           Skip the prod confirmation prompt (for CI).
#
# Examples:
#   scripts/seed.sh
#   scripts/seed.sh -e dev_tunnel
#   APP_ENV=prod SEED_YES=1 scripts/seed.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${PROJECT_ROOT}"

APP_ENV="${APP_ENV:-dev}"

usage() {
    awk '
        /^# Seed the database/  { in_block = 1 }
        in_block && /^[^#]/     { exit }
        in_block                { sub(/^# ?/, ""); print }
    ' "${BASH_SOURCE[0]}"
    exit "${1:-1}"
}

# --- Parse flags ------------------------------------------------------------
while [[ $# -gt 0 ]]; do
    case "$1" in
        -e|--env)
            if [[ $# -lt 2 ]]; then echo "ERROR: $1 requires a value" >&2; exit 2; fi
            APP_ENV="$2"; shift 2;;
        -h|--help)
            usage 0;;
        *)
            echo "ERROR: unknown argument: $1" >&2
            usage 2;;
    esac
done

# --- Validate ---------------------------------------------------------------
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

# --- Prod safety: never seed prod without explicit confirmation -----------
if [[ "${APP_ENV}" == "prod" ]]; then
    if [[ "${SEED_YES:-}" == "1" ]]; then
        echo "→ SEED_YES=1 — skipping prod confirmation prompt" >&2
    elif [[ ! -t 0 ]]; then
        echo "ERROR: seeding prod requires interactive confirmation or SEED_YES=1" >&2
        exit 3
    else
        ans=""
        read -r -p "About to seed PRODUCTION. Type 'yes' to continue: " ans
        if [[ "${ans}" != "yes" ]]; then
            echo "aborted" >&2
            exit 3
        fi
    fi
fi

echo "→ APP_ENV=${APP_ENV} python -m databases.seeds" >&2
exec env APP_ENV="${APP_ENV}" "${VENV_PY}" -m databases.seeds
