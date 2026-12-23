# Retail Revenue Investigation Desk

**Analyst question.** When recorded weekly net transaction value falls, how much of the change comes from gross sales versus cancellations, where does it appear by product and country, and which invoices merit a closer look?

The project traces that question from the UCI workbook through audited DuckDB facts, a weekly investigation notebook, a ranked invoice watchlist, exact Power BI exports, and a cited offline brief.

## View the project

Open the [live browser walkthrough](https://pritamsing04.github.io/Retail-Revenue-Investigation-Desk/). Start with **Original data** to see the dataset source and the observed decline, then switch to **Simulated demo** to follow the product, country, and invoice evidence. The walkthrough needs only a browser. You can also send someone the HTML file. The walkthrough displays Indian rupees using the exchange rate cited on the page, and its linked source evidence uses the original British pounds.

On macOS, open it from the repository root:

```sh
open docs/index.html
```

## Verified outcome

| Run | Result |
| --- | --- |
| Original Online Retail II workbook | Two worksheets and 1,067,371 source rows reconciled to 1,033,061 accepted lines, 34,310 exclusions, 48,284 invoices, and 106 Monday-start weeks. Accepted net reconciled to **£18,958,777.897999999930457402** at the stored scale. |
| Observed workbook decline | Recorded net fell **£11,325.88** from 2010-01-04 to 2010-01-11. Gross fell £6,443.59 and cancellation magnitude increased £4,882.29. Both weeks had possible coverage gaps. The workbook yielded zero eligible comparisons or demo candidates under the coverage rule. |
| Synthetic portfolio demo | The selection rule chose **2020-03-02** against **2020-02-24**. Net fell **£70.00**, from £139.00 to £69.00. Fixture cancellation invoice **`C210008`** links from the rank-one watchlist entry to its original fixture line and brief citation. |
| Simulated model benchmark | On the synthetic held-out pool of 87 invoices with 15 injected cases, **rules found 15 injected cases among 20 alerts** and **Isolation Forest found zero among 20**. This simple fixture has limited feature variation. The original workbook yielded zero complete training weeks, so workbook model performance is unavailable. |

See the [verified demo bundle](demo/README.md) and [verification record](docs/verification.md) for exact amounts, rank checks, and provenance.

Coverage is estimated from observed source dates. Cancellation rate is the ratio of cancellation invoices to recorded sale and cancellation invoice events. The baseline is descriptive. The injection benchmark uses simulated edits, and watchlist entries are review leads. Product and country allocations each reconcile the same net change and describe where it occurred.

## Architecture

```mermaid
flowchart LR
    W[UCI workbook] --> A[Ingestion and exclusion audit]
    A --> D[(DuckDB facts)]
    D --> E[Weekly bridge, contributions and baseline]
    E --> N[EDA notebook]
    D --> S[Time split, rules and Isolation Forest]
    S --> V[Watchlist and demo selection]
    E --> P[Power BI CSV and schema package]
    V --> P
    E --> B[Evidence packet and validation]
    V --> B
    B --> M[Cited investigation brief]
```

## Dataset

Daqing Chen (2012), *Online Retail II*, UCI Machine Learning Repository, DOI **10.24432/C5CG6D**. The dataset is licensed under CC BY 4.0. Download the original two-sheet `online_retail_II.xlsx` with the [acquisition guide](docs/data.md). [UCI dataset and attribution](https://archive.ics.uci.edu/dataset/502/online%2Bretail%2Bii) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## Reproduce on macOS

Open a terminal at the repository root and place the original workbook at `data/raw/online_retail_II.xlsx` or change `WORKBOOK` below. Choose a fresh `RUN` directory for each full run. The [verified dependencies](docs/verified_dependencies.txt) record the exact environment used for the portfolio handoff.

```sh
RUN="$PWD/outputs/portfolio"
WORKBOOK="$PWD/data/raw/online_retail_II.xlsx"
bash scripts/setup_portfolio.sh "$RUN" &&
  source "$RUN/.venv/bin/activate" &&
  python --version &&
  python -m pytest -q
```

The setup script reuses the project’s Python 3.11 when available and otherwise looks for `python3.11` on your PATH. If it cannot find either, install Python 3.11 or set `PYTHON311` to its executable path. Dependencies install into the run environment. Continue only after the block reports Python 3.11 and passing tests.

Run the stages in order. The [rebuild script](scripts/rebuild_portfolio.sh) runs ingestion, investigation, scoring and demo selection, Power BI export, then the offline brief. It selects the Phase 3 demo Monday when available and otherwise uses the unavailable comparison from the SQL expectations.

```sh
bash scripts/rebuild_portfolio.sh "$WORKBOOK" "$RUN/workbook" &&
RETAIL_DESK_DB="$RUN/workbook/desk.duckdb" "$RUN/.venv/bin/python" -m nbconvert --to notebook --execute \
  --ExecutePreprocessor.kernel_name=python3 --output-dir="$RUN/notebook" \
  notebooks/02_revenue_investigation.ipynb

python -m retail_desk.portfolio_fixture --out "$RUN/fixture.xlsx"
bash scripts/rebuild_portfolio.sh "$RUN/fixture.xlsx" "$RUN/fixture"
```

Regenerate just the offline demo brief with the fixture database. For an original-workbook limited brief, use `"$RUN/workbook/desk.duckdb"` and Monday `2009-12-07`.

```sh
python -m retail_desk.brief --db "$RUN/fixture/desk.duckdb" --week 2020-03-02 \
  --mode fixture --out "$RUN/fixture-brief-rerun"
```

To compare full rebuilds and export a compact evidence copy under your run directory:

```sh
bash scripts/rebuild_portfolio.sh "$WORKBOOK" "$RUN/workbook-rebuild"
bash scripts/rebuild_portfolio.sh "$RUN/fixture.xlsx" "$RUN/fixture-rebuild"
python scripts/verify_portfolio.py --run "$RUN" --workbook "$WORKBOOK" --demo-dir "$RUN/demo"
```

Demo selection considers eligible held-out weeks with negative net change and an original watchlist invoice. It sorts by largest decline, then earliest Monday, and uses the first watchlist rank with invoice key as a tie-break. In the synthetic run, one week qualifies. The forest sets the watchlist order independently of the simulated rules comparison.

Raw data, database files, generated bulk outputs, virtual environments, and local credential files stay outside Git history.

## Delivery status

**Power BI assets verified on Mac. Desktop authoring and hands-on verification pending.** The workbook CSVs preserve exact scale-18 integer units, which exceed Power BI Whole Number capacity. An authored report and screenshots become deliverable after a compatible money representation, an eligible workbook demo decision, and the Desktop checks. [Windows authoring](powerbi/authoring.md) · [Reconciliation checklist](powerbi/reconciliation.md)

**Offline brief verified.** The live adapter's failure paths and response validation were tested locally. A credentialed live run remains pending. [Brief usage and evidence policy](docs/brief.md)

## Interview materials

- [Two-minute demo script](docs/demo_script.md)
- [Interview discussion guide](docs/interview_guide.md)
- [Resume bullets](docs/resume_bullets.md)
