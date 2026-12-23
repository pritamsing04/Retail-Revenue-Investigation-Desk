#!/usr/bin/env bash
# Run from the implementation root.
set -euo pipefail

if [[ $# -ne 1 ]]; then
  printf 'Usage: bash scripts/setup_portfolio.sh RUN_DIRECTORY\n' >&2
  exit 2
fi

run=$1
interpreter=${PYTHON311:-}
if [[ -z "$interpreter" ]]; then
  if [[ -x .venv/bin/python ]] && .venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))'; then
    interpreter=.venv/bin/python
  elif command -v python3.11 >/dev/null 2>&1; then
    interpreter=python3.11
  else
    printf 'Python 3.11 was not found. Install it or set PYTHON311 to its executable path.\n' >&2
    exit 1
  fi
fi

if ! "$interpreter" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))'; then
  printf 'PYTHON311 must point to a working Python 3.11 executable.\n' >&2
  exit 1
fi

mkdir -p "$run"
venv="$run/.venv"
if [[ ! -e "$venv" ]]; then
  "$interpreter" -m venv "$venv"
fi

python="$venv/bin/python"
if ! "$python" -c 'import sys; sys.exit(sys.prefix == sys.base_prefix or sys.version_info[:2] != (3, 11))'; then
  printf 'The run directory must contain a working Python 3.11 virtual environment. Choose a fresh run directory.\n' >&2
  exit 1
fi

"$python" -m pip --require-virtualenv install \
  -r requirements-model.txt -r requirements-notebook.txt -r requirements-brief.txt
"$python" -m pip check
"$python" -m pip freeze --all > "$run/dependency_versions.txt"
