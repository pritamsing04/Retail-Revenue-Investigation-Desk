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

## Phase 2 investigation

Register the views and export the tables from an audited Phase 1 database:

```sh
source .venv/bin/activate
python -m retail_desk.investigate --db outputs/desk.duckdb --out outputs/analysis
python -m pytest -q
```

To execute the [notebook](notebooks/02_revenue_investigation.ipynb) headlessly from this directory:

```sh
python -m pip install -r requirements-notebook.txt
RETAIL_DESK_DB="$PWD/outputs/desk.duckdb" jupyter nbconvert \
  --to notebook --execute --ExecutePreprocessor.kernel_name=python3 \
  --output-dir=outputs/analysis notebooks/02_revenue_investigation.ipynb
```

See the [methods and Phase 3 handoff](docs/investigation_methods.md) for eligibility, statistical interpretation, and the findings from the original workbook.

## Phase 3 invoice watchlist

Use a database with Phase 1 and Phase 2 already built.

```sh
source .venv/bin/activate
python -m pip install -r requirements-model.txt
python -m retail_desk.score --db outputs/desk.duckdb --out outputs/model
python -m pytest -q
```

See the [feature dictionary, benchmark methods, and Power BI contract](docs/scoring_methods.md). The original workbook yields zero complete weeks under the Phase 2 convention. The command records that blocker and publishes an empty score table and watchlist. The Phase 3 fixture tests exercise the populated path separately.

## Phase 4 Power BI package

Generate the exact CSV package from the Phase 1–3 database and demo record:

```sh
source .venv/bin/activate
python -m retail_desk.export_powerbi --db outputs/desk.duckdb --out outputs/powerbi
```

Use `--demo` if the Phase 3 JSON is stored somewhere other than the database folder's `model/demo_selection.json`. The workbook exports reconcile exactly, but their scale-18 units exceed Power BI Whole Number capacity. The manifest records the blocked import. Phase 3 also supplied no eligible demo week.

The [Windows authoring guide](powerbi/authoring.md), [Power Query loader](powerbi/ImportTable.pq), [DAX measures](powerbi/measures.dax), and [reconciliation checklist](powerbi/reconciliation.md) cover the two-page report setup and verification.

## Phase 5 investigation brief

```sh
source .venv/bin/activate
python -m pip install -r requirements-brief.txt
python -m retail_desk.brief --db outputs/desk.duckdb --week 2009-12-07 \
  --mode fixture --out outputs/brief-limited
```

That original-workbook week produces a limited brief because the comparison is ineligible. The [evidence policy and usage guide](docs/brief.md) shows how to run the eligible test fixture, configure the live adapter, and verify the outputs before reuse.
