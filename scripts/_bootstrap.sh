#!/usr/bin/env bash
#
# Shared bootstrap helpers. Sourced by scripts/run.sh, scripts/seed.sh,
# scripts/migrate.sh — never executed directly. Provides:
#
#   detect_os       Sets OS_NAME ("macOS" | "Linux") and OS_INSTALL_HINT
#                   (an OS-specific suggestion for installing Python 3.10+).
#                   Bails on unsupported platforms.
#
#   find_python     Locates a Python 3.10+ interpreter on the host. Tries
#                   versioned binaries (python3.13 → 3.12 → 3.11 → 3.10)
#                   then plain "python3". Sets HOST_PYTHON to the chosen
#                   command. Bails with an OS-specific install hint on miss.
#
#   ensure_venv     If .venv/bin/python is missing, creates a fresh venv
#                   using HOST_PYTHON and installs requirements-dev.txt.
#                   Idempotent: re-running with a healthy venv is a no-op.
#                   Sets VENV_PY to the venv's python binary on success.

# Refuse to run as a script.
if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
    echo "ERROR: scripts/_bootstrap.sh must be sourced, not executed." >&2
    exit 2
fi


detect_os() {
    local kernel
    kernel="$(uname -s)"
    case "${kernel}" in
        Darwin)
            OS_NAME="macOS"
            OS_INSTALL_HINT="brew install python@3.12"
            ;;
        Linux)
            OS_NAME="Linux"
            # apt is the most common package manager on Debian/Ubuntu derivatives;
            # if you're on Fedora/Arch/etc. the equivalent is `dnf install python3.12`
            # / `pacman -S python`. We surface the apt form because it's the most
            # likely fit for a fresh server image.
            OS_INSTALL_HINT="sudo apt install python3.12 python3.12-venv"
            ;;
        MINGW*|CYGWIN*|MSYS*)
            echo "ERROR: Windows shells (Git Bash / Cygwin / MSYS) are unsupported." >&2
            echo "       Use WSL (Ubuntu) and run the script from inside the WSL shell." >&2
            exit 2
            ;;
        *)
            echo "ERROR: unsupported OS: ${kernel}" >&2
            echo "       This template supports macOS and Linux." >&2
            exit 2
            ;;
    esac
}


find_python() {
    # Prefer the highest available 3.x. Stop at 3.10 because that's the
    # project's declared minimum (the requirements were last verified
    # against 3.10+; older Pythons miss `zoneinfo`-on-Windows and
    # other features the codebase relies on).
    local candidate
    for candidate in python3.13 python3.12 python3.11 python3.10 python3; do
        if ! command -v "${candidate}" >/dev/null 2>&1; then
            continue
        fi

        # Ask the candidate for its version. Skip if it's somehow Python 2
        # (very unlikely under python3.X but `python3` itself can vary).
        local version major minor
        version="$("${candidate}" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null)" || continue
        major="${version%%.*}"
        minor="${version##*.}"

        if [[ "${major}" -eq 3 && "${minor}" -ge 10 ]]; then
            HOST_PYTHON="${candidate}"
            return 0
        fi
    done

    echo "ERROR: Python 3.10+ not found on PATH." >&2
    echo "       ${OS_NAME}: ${OS_INSTALL_HINT}" >&2
    exit 2
}


ensure_venv() {
    local project_root="$1"
    local venv_dir="${project_root}/.venv"
    local req_file="${project_root}/requirements-dev.txt"
    VENV_PY="${venv_dir}/bin/python"

    # Healthy venv → nothing to do.
    if [[ -x "${VENV_PY}" ]]; then
        return 0
    fi

    # If .venv exists but the python binary is missing/broken, bail rather
    # than silently nuking it — could be a half-built venv the user is
    # repairing manually, or a directory that just happens to be named .venv.
    if [[ -e "${venv_dir}" ]]; then
        echo "ERROR: ${venv_dir} exists but ${VENV_PY} is missing/not executable." >&2
        echo "       Remove it and rerun, or repair the venv manually:" >&2
        echo "         rm -rf ${venv_dir}" >&2
        exit 2
    fi

    if [[ ! -f "${req_file}" ]]; then
        echo "ERROR: ${req_file} not found — can't bootstrap a venv without it." >&2
        exit 2
    fi

    detect_os
    find_python

    echo "→ No venv found. Bootstrapping with ${HOST_PYTHON} on ${OS_NAME}..." >&2
    "${HOST_PYTHON}" -m venv "${venv_dir}"
    "${VENV_PY}" -m pip install --upgrade pip
    "${VENV_PY}" -m pip install -r "${req_file}"
    echo "→ venv ready at ${venv_dir}" >&2
}
