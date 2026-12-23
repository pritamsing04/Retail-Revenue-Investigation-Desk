#!/usr/bin/env bash
# Run from the implementation root with the project environment active.
set -euo pipefail

if [[ $# -ne 2 ]]; then
  printf 'Usage: bash scripts/rebuild_portfolio.sh WORKBOOK FRESH_OUTPUT_DIRECTORY\n' >&2
  exit 2
fi
workbook=$1
run=$2
if [[ -e "$run" || -L "$run" ]]; then
  printf 'Output path already exists: %s\nChoose a new output directory for a rebuild. Existing files were preserved.\n' "$run" >&2
  exit 1
fi
mkdir -p "$(dirname "$run")"
# A fresh directory prevents benchmark and report evidence from mixing across runs.
mkdir "$run"

python -m retail_desk.build --workbook "$workbook" --db "$run/desk.duckdb" --out "$run/audit"
python -m retail_desk.investigate --db "$run/desk.duckdb" --out "$run/analysis"
python -m retail_desk.score --db "$run/desk.duckdb" --out "$run/model"
python -m retail_desk.export_powerbi --db "$run/desk.duckdb" \
  --demo "$run/model/demo_selection.json" --out "$run/powerbi"

brief_week=$(python - "$run/powerbi/sql_expectations.json" <<'PY'
from pathlib import Path
import json
import sys

data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
sample = data["demo_week"] or data["unavailable_comparison"] or data["other_eligible_week"]
if sample is None:
    raise SystemExit("No audited week is available to generate a brief.")
print(sample["bridge_gbp"]["week_start"])
PY
)
python -m retail_desk.brief --db "$run/desk.duckdb" --week "$brief_week" --mode fixture --out "$run/brief"
