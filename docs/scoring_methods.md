# Phase 3 invoice watchlist and methods

## Feature dictionary

The same SQL feature macro aggregates original and edited lines. One row describes one invoice, using the invoice's own accepted lines only.

| Feature | Definition | Rules | Isolation Forest |
| --- | --- | --- | --- |
| `line_count` | Number of accepted lines | Yes | Yes |
| `distinct_stock_codes` | Distinct pairs of stock code and Unknown flag | Yes | Yes |
| `total_absolute_quantity` | Sum of absolute signed line quantities, in units | Yes | Yes |
| `max_absolute_line_quantity` | Largest absolute line quantity, in units | Yes | Yes |
| `max_unit_price` | Largest positive unit price, in GBP | Yes | Yes |
| `total_absolute_value` | Sum of absolute line net values, in GBP | Yes | Yes |
| `max_absolute_line_value` | Largest absolute line net value, in GBP | Yes | Yes |
| `is_cancellation` | Boolean invoice transaction class | | 0 or 1 |

Invoice, stock, and customer identifiers, country, dates, and source coordinates are excluded as predictors. Stock code is used to count distinct items. Missing stock codes use the audited Unknown bucket. Customer IDs are unnecessary. The remaining inputs are required by the Phase 1 contract, so an unexpected missing feature fails the scorer. Quantities and monetary magnitudes treat sales and cancellations consistently. Both methods train on pooled invoice types, with the binary class available only to the forest. Differences in the sale/cancellation mix can affect review priorities.

## Split, fit, and ranking

Phase 2's `coverage_eligible` is the week gate, independent of whether the prior week exists. Sort complete Mondays and use the first floor(70% × eligible week count) for training. The remaining complete Mondays are held out. All invoices in a week inherit its assignment. The training manifest records the last training Monday, each week assignment, invoice counts, and exclusions. If the split supplies no training or evaluation invoices, fitting and scoring are blocked.

The rules score is the maximum ratio of a raw feature to its training 99th percentile (linear interpolation). A zero threshold removes that feature from rules scoring, and tied drivers use feature dictionary order. The forest receives `log1p` of the seven magnitude and count features to reduce skew, plus the untransformed class indicator. The transformation is fixed and has no learned parameters. The fit is trained on original training invoices only, using 256 trees, up to 256 rows per tree, all features, no bootstrap, automatic contamination, one worker, and seed 202604. Package versions and effective sample size are recorded.

Higher scores indicate earlier review. The forest score is the negative of `score_samples`. Both global ranks break ties by ascending `invoice_key`. Per-week forest ranks apply the same order within each week. Scores from the two methods have different scales. Ranks and scores do not establish a confirmed anomaly or fraud finding.

## Frozen simulation

The donor pool is original held-out sale invoices with 1–12 lines. For each type in the order below, sample up to five distinct invoices from the sorted remaining eligible keys, using a single Python random generator seeded with 202603. Process the drawn keys in sorted order. Pick the first qualifying donor line in `line_key` order.

| Type | Qualifying donor line | Edit |
| --- | --- | --- |
| Unit-price spike | £1–£25 per unit and 1–10 units | Multiply price by 100 and recompute value |
| Quantity spike | £0.50–£5 per unit and 1–24 units | Multiply quantity by 50 and recompute value |
| Repeated-line burst | £0.50–£10 per unit and 1–20 units | Append 30 copies of the chosen line |

This benchmark stresses three invoice shapes. The simulation manifest records donor and benchmark keys, source coordinates, qualifying ranges, edits, original and edited values, before/after features, and shortfalls. Edits use exact decimal arithmetic, stay on the sale sign convention, and are applied to a temporary relation. SQL then recomputes features from the copied lines. The scorer freezes the allocation and features before scoring either method on the simulation. The simulated pool replaces each donor once and keeps all other held-out invoices. Original evaluation and source tables are preserved.

`method_comparison.json` reports the actual simulated pool size, alert counts up to 20, injected hits, precision among returned alerts, and detected/injected by type for each method. `simulated_scores.csv` records the shared benchmark keys and both ranks. These metrics describe only the injected cases. The original watchlist always uses the forest's per-week rank regardless of the simulated results.

## Original alerts and demo

Original held-out invoices are scored independently of the injected pool. `alert_reviews.md` takes the top three global alerts from each method, deduplicates overlapping keys, and records sampled original lines, the leading rules feature, and a proposed analyst follow-up. These are unverified review cases.

Demo selection starts with the eligible Phase 2 comparisons. It retains held-out target weeks with negative `delta_net` and an original watchlist invoice, then sorts by most negative change and earliest Monday. The drill-through invoice is per-week forest rank 1, with the invoice key as a stable tie-break. The JSON and Markdown selection records show counts, the outcome, and the blocker when applicable.

## Handoff and verification

| Relation | Grain and join fields |
| --- | --- |
| `invoice_features` | One row per Phase 1 `invoice_key`, with audited `week_start` |
| `invoice_scores` | One row per original scored held-out `invoice_key`. Includes `rules_rank`, `isolation_forest_rank`, `week_isolation_forest_rank`, `model_version`, and `training_cutoff_week_start`. |
| `invoice_watchlist` | Up to 20 rows per held-out Monday, ranked by `week_isolation_forest_rank`. Includes both scores, rule driver, invoice net and class, and review fields. |
| `weekly_bridge` | One row per Monday. Join on `week_start`. Require `comparison_eligible` before using deltas. |

For Power BI drill-through, join the watchlist to `invoice_summary` by `invoice_key` and to `transaction_lines` by `invoice_key` (one-to-many). Use `week_start` to filter weeks and `week_isolation_forest_rank` for watchlist order. Sterling values retain the Phase 1 exact scale in DuckDB.

On the original workbook, all **48,284 invoices** fall in excluded weeks. There are zero complete Mondays, zero training or held-out invoices, and zero eligible Phase 2 comparisons. The workbook run publishes the split and demo blockers, empty score and watchlist relations, and no simulated performance estimates. No real original alert can be reviewed or shown under the requested rule. A change to coverage eligibility would require an explicit decision before fitting, scoring, or selecting a demo week.

The fixture suite exercises the populated path with ten complete weeks (seven training and three held-out), 15 frozen injections, chronological checks, exact feature recomputation, the same keys for both methods, unchanged original source tables, top-20 per-week ranking, and a watchlist-to-invoice-to-line trace. It compares every Phase 3 export byte for byte on rerun. It separately tests blocked runs and donor shortfalls. The fixture is solely a verification input.

### Recorded verification results

The original-workbook command was run twice against `outputs/desk.duckdb`, writing to `outputs/model` and `outputs/model-rebuild`. All nine artifacts matched byte for byte. Full row comparisons by key found zero differences between the scored database's Phase 1 `transaction_lines` and `invoice_summary` tables and the independent Phase 1 rebuild. Of the excluded invoices, 1,245 fall in the two partial boundary weeks and 47,039 fall in the other 104 possible-gap weeks.

The independent fixture run used a training cutoff of 2020-02-17, with 203 training invoices and 87 held-out invoices. The simulated pool kept 87 invoices after replacing 15 distinct donors. The rules recovered all 15 injections among 20 alerts (75% simulated precision), five per type. The forest recovered zero among 20 alerts. The deliberately simple fixture has limited feature variation and gives no evidence about relative performance on Online Retail II. The forest still generated the original-fixture watchlist.

The fixture demo selected 2020-03-02 against 2020-02-24 at a £70.00 net decline, the only candidate. Its rank-one key `C210008` is present in the fixture watchlist, invoice summary, and original transaction lines. It is a £1.00 cancellation in the fixture and supplies no real-workbook alert evidence.
