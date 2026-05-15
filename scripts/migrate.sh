#!/usr/bin/env bash
#
# Migration helper for v3-backend.
#
# Wraps `alembic` with the project's APP_ENV convention. APP_ENV selects
# which .env file commons/config loads, and therefore which DATABASE_URL alembic
# connects to:
#
#   APP_ENV=dev          → .env.dev          (local Postgres)
#   APP_ENV=dev_tunnel   → .env.dev_tunnel   (DB reached over a tunnel)
#   APP_ENV=prod         → .env.prod         (production DB)
#
# Usage:
#   scripts/migrate.sh [-e dev|dev_tunnel|prod] <command> [args...]
#
# Commands:
#   new <message>        Create a new auto-generated revision
#                          e.g. scripts/migrate.sh new "add sosmed_streams"
#   up [rev]             Upgrade to <rev> (default: head)
#   down [steps|rev]     Downgrade by N steps (default: 1) or to a specific rev
#                          e.g. scripts/migrate.sh down 2
#                          e.g. scripts/migrate.sh down a1b2c3d4e5f6
#   sync <message>       One-shot: autogenerate a revision AND upgrade to head.
#                        If no schema changes were detected, the empty migration
#                        file is auto-deleted so the versions/ tree stays clean.
#                          e.g. scripts/migrate.sh sync "add sentiment_inferred_at"
#   current              Show the database's current revision
#   history              Show full revision history
#   heads                Show head revisions (multiple = unmerged branches)
#   stamp <rev>          Mark DB as being at <rev> WITHOUT running migrations
#                          (use after manual schema changes — handle with care)
#   check                Verify there are no model changes missing a migration
#
# Environment overrides:
#   APP_ENV=...          Same as -e flag.
#   MIGRATE_YES=1        Skip the prod confirmation prompt (for CI).
#
# Examples:
#   scripts/migrate.sh new "add sosmed_streams"
#   scripts/migrate.sh up
#   scripts/migrate.sh -e dev_tunnel up
#   APP_ENV=prod MIGRATE_YES=1 scripts/migrate.sh up

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${PROJECT_ROOT}"

APP_ENV="${APP_ENV:-dev}"

usage() {
    # Print the comment block at the top of this file (lines 3-NN, up to
    # the first blank-only line after 'Examples:'), stripped of leading "# ".
    awk '
        /^# Migration helper/   { in_block = 1 }
        in_block && /^[^#]/     { exit }
        in_block                { sub(/^# ?/, ""); print }
    ' "${BASH_SOURCE[0]}"
    exit "${1:-1}"
}

# --- Parse top-level flags --------------------------------------------------
while [[ $# -gt 0 ]]; do
    case "$1" in
        -e|--env)
            if [[ $# -lt 2 ]]; then
                echo "ERROR: -e requires a value" >&2
                exit 2
            fi
            APP_ENV="$2"
            shift 2
            ;;
        -h|--help)
            usage 0
            ;;
        --)
            shift
            break
            ;;
        -*)
            echo "ERROR: unknown flag: $1" >&2
            usage 2
            ;;
        *)
            break
            ;;
    esac
done

if [[ $# -lt 1 ]]; then
    usage 2
fi

CMD="$1"
shift

# --- Validate environment ---------------------------------------------------
case "${APP_ENV}" in
    dev|dev_tunnel|prod) ;;
    *)
        echo "ERROR: APP_ENV must be one of: dev | dev_tunnel | prod (got '${APP_ENV}')" >&2
        exit 2
        ;;
esac

# shellcheck source=_bootstrap.sh
source "${SCRIPT_DIR}/_bootstrap.sh"
ensure_venv "${PROJECT_ROOT}"   # creates .venv on first run; sets VENV_PY

ENV_FILE="${PROJECT_ROOT}/.env.${APP_ENV}"
if [[ ! -f "${ENV_FILE}" ]]; then
    echo "ERROR: env file not found: ${ENV_FILE}" >&2
    echo "       Copy from .env.${APP_ENV}.example and fill in real values." >&2
    exit 2
fi

# --- Helpers ----------------------------------------------------------------
confirm_prod() {
    # Gate destructive operations in prod behind an explicit confirmation.
    local action="$1"
    if [[ "${APP_ENV}" != "prod" ]]; then
        return 0
    fi
    if [[ "${MIGRATE_YES:-}" == "1" ]]; then
        echo "→ MIGRATE_YES=1 set — skipping prod confirmation for ${action}" >&2
        return 0
    fi
    if [[ ! -t 0 ]]; then
        echo "ERROR: prod ${action} requires either an interactive TTY or MIGRATE_YES=1" >&2
        exit 3
    fi
    local ans=""
    read -r -p "About to run '${action}' against PRODUCTION. Type 'yes' to continue: " ans
    if [[ "${ans}" != "yes" ]]; then
        echo "aborted" >&2
        exit 3
    fi
}

run_alembic() {
    echo "→ APP_ENV=${APP_ENV} alembic $*" >&2
    APP_ENV="${APP_ENV}" "${VENV_PY}" -m alembic "$@"
}

# --- Subcommands ------------------------------------------------------------
case "${CMD}" in
    new)
        if [[ $# -lt 1 ]]; then
            echo "ERROR: 'new' requires a message" >&2
            echo "       scripts/migrate.sh new \"add users table\"" >&2
            exit 2
        fi
        # Combine all remaining args into a single message so unquoted phrases
        # still work: scripts/migrate.sh new add users table
        MSG="$*"
        run_alembic revision --autogenerate -m "${MSG}"
        ;;

    sync)
        # One-shot: autogenerate + upgrade head. The two-step `new` + `up`
        # flow is verbose for the common case where you've changed a model
        # and just want the DB to match. This bundles them.
        if [[ $# -lt 1 ]]; then
            echo "ERROR: 'sync' requires a message" >&2
            echo "       scripts/migrate.sh sync \"add sentiment_inferred_at\"" >&2
            exit 2
        fi
        confirm_prod "sync (autogenerate + upgrade)"
        MSG="$*"

        # Snapshot the migrations directory so we can detect whether
        # `revision --autogenerate` actually produced a new file. Alembic
        # exits 0 even when no changes are detected, so we can't rely on its
        # exit code alone.
        VERSIONS_DIR="${PROJECT_ROOT}/databases/migrations/versions"
        BEFORE_FILES="$(find "${VERSIONS_DIR}" -maxdepth 1 -name '*.py' -type f | sort)"

        run_alembic revision --autogenerate -m "${MSG}"

        AFTER_FILES="$(find "${VERSIONS_DIR}" -maxdepth 1 -name '*.py' -type f | sort)"
        NEW_FILE="$(comm -13 <(echo "${BEFORE_FILES}") <(echo "${AFTER_FILES}") | head -n 1)"

        if [[ -z "${NEW_FILE}" ]]; then
            echo "→ no new revision file generated — nothing to do" >&2
            exit 0
        fi

        # If alembic produced a revision but it has no `op.*` calls, the model
        # is in sync with the DB and the file is just noise. Auto-delete it so
        # the versions/ directory doesn't accumulate empty migrations every
        # time someone runs `sync` against an already-in-sync database.
        if ! grep -qE '^\s*op\.' "${NEW_FILE}"; then
            echo "→ no schema changes detected — removing empty migration: ${NEW_FILE}" >&2
            rm -f "${NEW_FILE}"
            # Also drop the matching __pycache__ entry, otherwise importing
            # the migrations package might still try to load the deleted file.
            CACHE_FILE="${VERSIONS_DIR}/__pycache__/$(basename "${NEW_FILE}" .py).cpython-*.pyc"
            rm -f ${CACHE_FILE}
            exit 0
        fi

        echo "→ generated ${NEW_FILE} — upgrading head" >&2
        run_alembic upgrade head
        ;;

    up)
        confirm_prod "upgrade"
        REV="${1:-head}"
        run_alembic upgrade "${REV}"
        ;;

    down)
        confirm_prod "downgrade"
        TARGET="${1:-1}"
        # Plain integer N means "go back N steps" — alembic spells that as -N.
        # Anything non-numeric (e.g. a revision hash, "base") passes through.
        if [[ "${TARGET}" =~ ^[0-9]+$ ]]; then
            TARGET="-${TARGET}"
        fi
        run_alembic downgrade "${TARGET}"
        ;;

    current)
        run_alembic current "$@"
        ;;

    history)
        run_alembic history "$@"
        ;;

    heads)
        run_alembic heads "$@"
        ;;

    stamp)
        confirm_prod "stamp"
        if [[ $# -lt 1 ]]; then
            echo "ERROR: 'stamp' requires a revision" >&2
            exit 2
        fi
        run_alembic stamp "$@"
        ;;

    check)
        # Run autogenerate against a temp file and fail if it would produce
        # any operations. Useful as a CI guard: "did someone change a model
        # without committing the matching migration?"
        TMP_DIR="$(mktemp -d)"
        trap 'rm -rf "${TMP_DIR}"' EXIT
        OUT="${TMP_DIR}/check.py"
        run_alembic revision --autogenerate -m "__check__" --rev-id __check__ \
            --version-path "${TMP_DIR}" >/dev/null
        # Find the file alembic just wrote and look for non-empty op stanzas.
        GENERATED="$(find "${TMP_DIR}" -name '*.py' | head -n 1)"
        if [[ -z "${GENERATED}" ]]; then
            echo "ERROR: alembic did not write a check file" >&2
            exit 4
        fi
        if grep -qE '^\s*op\.' "${GENERATED}"; then
            echo "ERROR: model changes detected without a matching migration:" >&2
            grep -nE '^\s*op\.' "${GENERATED}" >&2
            exit 1
        fi
        echo "OK — no pending schema changes."
        ;;

    *)
        echo "ERROR: unknown command: ${CMD}" >&2
        usage 2
        ;;
esac
