# Retail Revenue Investigation Desk

Phase 1 builds a local DuckDB foundation for investigating historical weekly declines in net transaction value. It ingests the original UCI Online Retail II workbook, preserves source coordinates, and reconciles rows and sterling values through line, invoice, and Monday-start week grains.

## Set up on macOS

Install Python 3.11 from [python.org](https://www.python.org/downloads/macos/) or run `brew install python@3.11`. From this directory, run:

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
```

## Build and inspect

Follow the [data acquisition guide](docs/data.md) to place the workbook in `data/raw/`. The paths below are examples and can be changed independently.

```sh
python -m retail_desk.build \
  --workbook data/raw/online_retail_II.xlsx \
  --db outputs/desk.duckdb \
  --out outputs/audit

python -m retail_desk.build \
  --workbook data/raw/online_retail_II.xlsx \
  --db outputs/rebuild/desk.duckdb \
  --out outputs/rebuild/audit

diff -r outputs/audit outputs/rebuild/audit
```

The [data contract and decisions](docs/data_contract.md) describe the tables, exclusion reasons, audit files, and quality checks. Successful builds replace their named outputs and are idempotent for the same workbook and dependency versions. Close writers before rebuilding over an existing database. Raw files and generated outputs stay under the ignored `data/` and `outputs/` directories.

Run the SQL smoke check with the installed Python package:

```sh
python - outputs/desk.duckdb <<'PY'
from pathlib import Path
import sys
import duckdb

with duckdb.connect(sys.argv[1], read_only=True) as db:
    for statement in db.extract_statements(Path("sql/smoke.sql").read_text()):
        db.sql(statement.query).show(max_rows=12, max_width=360)
PY
```

The first result previews chronological weekly values. The second traces an accepted line to its workbook sheet and Excel row, its invoice, and the invoice's week.
