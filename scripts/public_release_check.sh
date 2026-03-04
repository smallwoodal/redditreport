#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

failed=0

fail() {
    printf "FAIL: %s\n" "$1"
    failed=1
}

pass() {
    printf "PASS: %s\n" "$1"
}

check_absent() {
    local path="$1"
    local label="$2"
    if [ -e "$path" ]; then
        fail "$label present at $path"
    else
        pass "$label absent"
    fi
}

echo "Running public release checks in $ROOT_DIR"

check_absent ".env" ".env file"
check_absent ".venv" "local virtualenv"
check_absent ".cache" "local HTTP cache"
check_absent ".pytest_cache" "pytest cache"
check_absent ".streamlit.log" "streamlit log"
check_absent ".superdesign" "superdesign metadata"

pycache_dirs="$(find . -type d -name '__pycache__' | sort)"
if [ -n "$pycache_dirs" ]; then
    fail "recursive __pycache__ directories present:
$pycache_dirs"
else
    pass "no recursive __pycache__ directories"
fi

pyc_files="$(find . -type f \( -name '*.pyc' -o -name '*.pyo' \) | sort)"
if [ -n "$pyc_files" ]; then
    fail "bytecode files present:
$pyc_files"
else
    pass "no .pyc/.pyo bytecode files"
fi

local_env_files="$(find . -type f \( -name '.env' -o -name '.env.local' -o -name '.env.*.local' \) | sort)"
if [ -n "$local_env_files" ]; then
    fail "local env files present:
$local_env_files"
else
    pass "no local env files in tree"
fi

if [ -d outputs ]; then
    extra_outputs="$(find outputs -mindepth 1 -type f ! -name '.gitkeep' | sort)"
    if [ -n "$extra_outputs" ]; then
        fail "generated outputs present:
$extra_outputs"
    else
        pass "outputs directory only contains .gitkeep"
    fi
else
    pass "outputs directory missing (ok)"
fi

secret_pattern="AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{36}|xox[baprs]-[A-Za-z0-9-]{10,}|sk-[A-Za-z0-9]{20,}|-----BEGIN (RSA|EC|OPENSSH|DSA|PRIVATE) KEY-----|([A-Za-z0-9_]*(API|Api|api)[_-]?KEY|[A-Za-z0-9_]*(SECRET|Secret|secret)|[A-Za-z0-9_]*(TOKEN|Token|token)|[A-Za-z0-9_]*(PASSWORD|Password|password))[[:space:]]*[:=][[:space:]]*[\"']?[A-Za-z0-9._-]{16,}"

if command -v rg >/dev/null 2>&1; then
    secret_hits="$(rg -n --hidden --glob '!.git/**' --glob '!.venv/**' --glob '!.cache/**' --glob '!.pytest_cache/**' --glob '!__pycache__/**' --glob '!.superdesign/**' --glob '!outputs/**' -e "$secret_pattern" . || true)"
else
    secret_hits="$(grep -RInE "$secret_pattern" . 2>/dev/null || true)"
fi

if [ -n "$secret_hits" ]; then
    fail "possible hardcoded secrets detected:
$secret_hits"
else
    pass "no obvious hardcoded secrets found"
fi

if [ "$failed" -ne 0 ]; then
    echo "Public release check FAILED."
    exit 1
fi

echo "Public release check PASSED."
