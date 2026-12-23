# Portfolio verification

## Scope and environment

Phase 6 used macOS 27.2.1 (26B131), arm64, Python 3.11.18, and a fresh virtual environment under `outputs/portfolio/.venv`. Key versions were DuckDB 1.4.4, openpyxl 3.1.5, pytest 8.4.2, NumPy 2.4.6, scikit-learn 1.7.2, SciPy 1.16.3, jsonschema 4.26.0, ipykernel 6.31.0, nbconvert 7.16.6, and Matplotlib 3.10.6. [Full environment freeze](verified_dependencies.txt)

The original input was `data/raw/online_retail_II.xlsx`, SHA-256 `bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980`. Both workbook rebuilds read the same file. Both synthetic rebuilds read the same independently generated fixture workbook. [Original workbook controls and attribution scope](../demo/workbook_summary.json) · [Dataset attribution and acquisition](data.md)

| Worksheet | Observed | Accepted | Excluded |
| --- | ---: | ---: | ---: |
| Year 2009-2010 | 525,461 | 519,321 | 6,140 |
| Year 2010-2011 | 541,910 | 513,740 | 28,170 |
| Total | 1,067,371 | 1,033,061 | 34,310 |

## Commands and results

These commands start in the implementation root. Set `RUN` to a fresh location when repeating the run. The [setup script](../scripts/setup_portfolio.sh) records the environment freeze. The five inner stage commands, their arguments, and the rule for choosing the brief week are recorded in [rebuild_portfolio.sh](../scripts/rebuild_portfolio.sh).

```sh
RUN="$PWD/outputs/portfolio"
WORKBOOK="$PWD/data/raw/online_retail_II.xlsx"
bash scripts/setup_portfolio.sh "$RUN" &&
  source "$RUN/.venv/bin/activate" &&
  python --version &&
  python -m pytest -q

bash scripts/rebuild_portfolio.sh "$WORKBOOK" "$RUN/workbook"
bash scripts/rebuild_portfolio.sh "$WORKBOOK" "$RUN/workbook-rebuild"
RETAIL_DESK_DB="$RUN/workbook/desk.duckdb" python -m nbconvert --to notebook --execute \
  --ExecutePreprocessor.kernel_name=python3 --output-dir="$RUN/notebook" \
  notebooks/02_revenue_investigation.ipynb

python -m retail_desk.portfolio_fixture --out "$RUN/fixture.xlsx"
bash scripts/rebuild_portfolio.sh "$RUN/fixture.xlsx" "$RUN/fixture"
bash scripts/rebuild_portfolio.sh "$RUN/fixture.xlsx" "$RUN/fixture-rebuild"

python scripts/verify_portfolio.py --run "$RUN" --workbook "$WORKBOOK" --demo-dir "$RUN/demo"
python -m retail_desk.brief --db "$RUN/fixture/desk.duckdb" --week 2020-03-02 \
  --mode fixture --out "$RUN/fixture-brief-rerun"
diff -qr "$RUN/fixture/brief" "$RUN/fixture-brief-rerun"
```

The same verifier wrote the checked-in [demo bundle](../demo/README.md) using `--demo-dir demo`. `pip check` passed, and **39 tests passed**. The executed notebook under `$RUN/notebook/02_revenue_investigation.ipynb` contains six executed code cells and two rendered plots. Notebook execution needed permission for local Jupyter kernel sockets on the managed host.

| Stage | Status | Evidence under `$RUN` |
| --- | --- | --- |
| Ingestion and exact reconciliation | Pass | `workbook/audit/source_profile.json` and `reconciliation.json`. All Phase 1 acceptance checks passed. Net is £18,958,777.897999999930457402 at the stored scale. The 22,523 verified cross-sheet copies are recorded in the exclusion ledger. |
| EDA and weekly investigation | Pass | `notebook/02_revenue_investigation.ipynb` and `workbook/analysis/`. All 106 weeks retained, five Phase 2 checks passed, zero eligible comparisons and zero assessed cancellation rates. |
| Model and demo selection | Pass with workbook coverage blocker | `workbook/model/training_manifest.json` and `demo_selection.json` show zero complete weeks and zero eligible demo candidates. `fixture/model/` records 203 training invoices, 87 held-out invoices, and one demo candidate. |
| Mac Power BI assets | Pass | `workbook/powerbi/manifest.json` records seven exact CSV readbacks and 17 reconciliation checks. The manifest separately blocks Whole Number import for seven invoice and line columns. |
| Fixture brief | Pass | `workbook/brief/` explains the unavailable 2009-12-07 comparison with 2009-11-30. `fixture/brief/` contains the eligible synthetic comparison and a limited status because the rate baseline is unassessed. |
| Repeatability | Pass | For each input, five audit, ten analysis, nine model, nine Power BI, and four brief files matched byte for byte. Seven ordered SQL relations also matched, including bridge rows, contribution rows, baseline, both model ranks, and watchlist. Standalone fixture brief regeneration matched. |
| Credentialed live brief | Pending | The suite exercises mocked responses and rejected claims. `brief-live-failure/run_status.json` records the Phase 6 test with `OPENAI_API_KEY` unset, exit status 1, and no published brief. No credentialed request was sent. |

## Cross-checks and professional claims

The synthetic demo selected **2020-03-02** over **2020-02-24**, with **C210008** at watchlist rank 1. SQL, [demo selection](../demo/demo_selection.json), [Power BI expectations](../demo/sql_expectations.json), and the [brief packet](../demo/evidence.json) agree on the dates and key. Gross moved from £140.00 to £70.00, cancellation magnitude stayed £1.00, and net moved from £139.00 to £69.00. Product 00101 and the United Kingdom each sum independently to **−£70.00**. Exact source-side contribution ranks matched the candidate exports. The second eligible fixture comparison, **2020-01-13** over **2020-01-06**, has net £69.00 on both sides and zero change.

The verifier reopened the fixture workbook and traced C210008 to **Fixture**, row **291**, signed quantity **−1** at **£1.00**, for **−£1.00** net and one accepted line. It separately checked all eight source lines of workbook invoice **489434**, whose net is **£505.30**. Its first line is **Year 2009-2010**, row **2**, for **£83.40**. The workbook invoice has no watchlist rank. [Exact source traces](../demo/source_trace.json)

Business decisions retained during packaging include the audited definition of gross less positive cancellation magnitude, the existing coverage gate, duplicate overlap exclusion, and chronological model split. The portfolio uses the synthetic fixture to demonstrate the workflow because changing these decisions would change the real-workbook claims. The fixture-only benchmark has **15 injected invoices in an 87-invoice evaluation pool**, with ten complete weeks and last training Monday **2020-02-17**. Rules yielded 15 hits and Isolation Forest yielded zero, each among 20 alerts. These are simulated hits. The forest remains the review queue ordering method. The baseline remains a descriptive invoice-event ratio under the approved eligibility rule. [Benchmark evidence](../demo/method_comparison.json) · [Method decisions](scoring_methods.md)

### Portfolio claim register

| README or resume claim | Verified backing |
| --- | --- |
| Two worksheets, 1,067,371 source rows, 1,033,061 accepted lines, 34,310 exclusions, and 106 weeks | Per-sheet controls, exact rollups, and acceptance checks in [workbook_summary.json](../demo/workbook_summary.json) |
| £11,325.88 observed workbook net decline with a coverage limitation | Observed-day counts and unrounded values in [workbook_summary.json](../demo/workbook_summary.json) |
| £70 fixture decline and rank-one C210008 trace | [SQL expectations](../demo/sql_expectations.json) and [source trace](../demo/source_trace.json) |
| Chronological benchmark with 87 simulated-pool invoices, rules 15 and forest 0 in the top 20 | [Method comparison](../demo/method_comparison.json). Workbook fit and scoring are blocked by coverage. |
| Verified Power BI package and offline brief | Mac status above, [Desktop checklist](../powerbi/reconciliation.md), and [brief run status](../demo/run_status.json). Desktop and credentialed live status remain pending. |
| 39 passing tests | Fresh Python 3.11 environment and test command above |

## Power BI authoring and hands-on acceptance

The inspected host is macOS arm64 with no available Windows Desktop session, registered Windows guest, authored report, or verified page captures. The Mac checks are independent of Desktop. The original workbook's exact scale-18 values exceed the [Power BI Whole Number range](https://learn.microsoft.com/en-us/power-bi/transform-model/desktop-data-types), and the workbook has no eligible demo week. The synthetic scoring fixture also exceeds that model capacity at its current scale. A separate tiny, test-only import fixture under `$RUN/desktop-test-fixture/exports` passed the Mac capacity checks and can rehearse Desktop behavior. It uses its own week and invoice selection.

| Desktop acceptance item | Status | Required evidence |
| --- | --- | --- |
| Import and model relationships | Pending | Use an approved capacity-ready representation. Verify types, four active single-direction relationships, and disconnected BridgeStep and Settings tables. |
| Selected week, prior/current totals and signed effects | Pending | Compare Desktop cards and bridge with `demo_week.bridge_gbp` from the corresponding package. Capture the prior-net starting bar and current-net ending total, or document the bridge table used. |
| Displayed contributor rankings | Pending | Confirm signed values and deterministic ordering against `top_contributions`; reproduce independent dimension totals in source SQL. Mac SQL totals and ranks are already verified. |
| Watchlist identity and source line totals | Pending | Verify key, displayed ID, rank, unique line keys, row count, signed quantities, line net, and invoice total. Confirm Back returns to the selected week. |
| Second week, selection reset, and empty state | Pending | Compare the second sample, clear and change the slicer, confirm chart interaction and empty watchlist behavior. |
| Capture and save | Pending | Save the authored Desktop report with the eligible week selected and capture both verified pages. Record the Desktop version and reconcile against the matching SQL package. |

The [authoring guide](../powerbi/authoring.md) and [reconciliation checklist](../powerbi/reconciliation.md) are the continuation points. Screen recording and captures remain gated on hands-on verification.
