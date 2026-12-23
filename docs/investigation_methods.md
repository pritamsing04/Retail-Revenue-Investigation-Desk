# Phase 2 investigation methods

## Eligible weeks and bridge

Use the audited Phase 1 workbook data and Monday-start dates. A week is eligible when both `is_partial_boundary_week` and `possible_coverage_gap` are false. Phase 1 marks a possible gap when any of the seven calendar dates lacks a source transaction. This rule treats an unobserved day as uncertain coverage, which may also reflect a regular closing day. Even eligibility under this convention gives no assurance of complete collection.

`weekly_bridge` pairs every `week_start` with `prior_week_start = week_start - 7`. It keeps both coverage flags, observed-day counts, coverage reasons, and the observed gross, cancellation and net levels. Formal deltas are null unless the prior week exists and both weeks are eligible. The signed cancellation effect is the negative of the change in positive cancellation magnitude. The exact identity is `delta_net = delta_gross + cancellation_effect`. `net_change_pct` is in percent units and is available only when the pair is eligible and prior net is positive. The comparison CSV contains every week and the date and eligibility fields needed for Phase 3.

`product_contributions` and `country_contributions` contain one row per eligible week pair and dimension key. The key includes the Phase 1 Unknown flag so a missing bucket stays distinct from a literal source label. Each view covers keys on either side, sets an absent side's value to zero, and records presence separately. Increases and decreases rank independently by signed change, then by key and Unknown flag. Zero changes have neither rank. Each dimension independently reconciles both side totals and its sum of changes to the bridge at `DECIMAL(38,18)`. The two dimensions describe the same change from different perspectives. Their changes describe where value moved and cannot establish causes.

## Descriptive checks

`weekly_investigation` shows distinct `invoice_key` counts by transaction class and total. The cancellation invoice rate is cancellation invoices divided by sale plus cancellation invoices, with a null rate for zero invoices. This counts recorded invoice events. The data contract provides no matched sale-to-cancellation conversion measure.

Concentration uses full-period gross sales as its nonnegative denominator, including marked partial and possible-gap weeks. The line distribution reports discrete p50, p95 and p99 by class for absolute quantity, unit price and absolute line net. The extremes export shows the union of the five highest lines for each measure, with workbook coordinates. Extreme values are descriptive.

`cancellation_baseline` looks back from each target Monday to the eight calendar Mondays from 56 days through 7 days before it. Only eligible weeks with at least 100 invoices enter the baseline. Targets also require eligible coverage, at least 100 invoices, at least six qualifying historical weeks, and nonzero historical MAD. The first failing condition is recorded as `unassessed_reason`. For assessed weeks the strict flag rule is rate > median + 3 × 1.4826 × MAD. Rates, median, MAD and threshold are fractions. Window dates are inclusive Monday labels, and the median and MAD remain visible when they can be computed from a short baseline. No current or future week contributes.

The cutoff is descriptive. Small denominators make weekly rates volatile. Seasonality, changes in wholesale volume and customer mix, and related invoice activity can shift or cluster rates. The threshold has no formal probability interpretation.

## Original workbook findings

- The 106 weekly rows include two partial boundary weeks, two weeks with zero observed days, and 90 weeks with six observed days. No week has seven observed days. There are **zero eligible pairs** and **zero assessed weeks**, so the two formal contribution CSVs contain headers only and no cancellation flags were issued. The separate historical chart plots recorded rates, with gaps for zero denominator.
- The illustration compares the weeks of **2010-01-04** and **2010-01-11**, the first observed decline between nonboundary weeks with the same positive observed-day count. The later week shows **£11,325.88 less recorded net**, with gross down **£6,443.59** and cancellation magnitude up **£4,882.29**. Both weeks show six observed days and remain ineligible. The example conveys observed arithmetic and carries no Phase 3 demo selection.
- The workbook records 39,994 sale invoices and 8,290 cancellation invoices, for a pooled cancellation invoice rate of 17.17%. The UK represents 85.02% of gross sales. The top stock code by gross share is the manual code `M` at 1.66%. The largest absolute quantity and line value occur in a sale and a cancellation, each with 80,995 units and £168,469.60 absolute value. The line extremes export retains source locations.

## Outputs and verification

The investigation command registers the SQL views in the requested database and writes sorted CSVs. `weekly_investigation.csv`, `weekly_bridge.csv`, `product_contributions.csv`, `country_contributions.csv`, `cancellation_baseline.csv`, and `comparison_eligibility.csv` are the weekly and comparison outputs. Four `eda_*.csv` files contain concentration, line distributions, extreme lines, and the illustrative decline.

The build checks exact bridge arithmetic, nulls for unavailable comparisons, product and country reconciliation independently, and agreement with Phase 1 invoice counts. Fixture tests exercise eligible pairs, new and disappearing keys, literal and missing Unknown labels, ranked ties, missing and ineligible prior weeks, zero-denominator rates, insufficient history, zero MAD, and a flag based exclusively on the preceding eight calendar weeks. The original workbook has no eligible pairs on which to run a nonempty contribution reconciliation, so the eligible paths are verified with fixtures.

The notebook was executed from the implementation root using:

```sh
RETAIL_DESK_DB="$PWD/outputs/desk.duckdb" .venv/bin/jupyter nbconvert \
  --to notebook --execute --ExecutePreprocessor.kernel_name=python3 \
  --output-dir=outputs/analysis notebooks/02_revenue_investigation.ipynb
```

Phase 3 can join the views on `week_start`, consult `prior_week_start` for the exact comparison date, and require `comparison_eligible` before using bridge deltas or contribution ranks. Under this coverage rule the supplied workbook yields no eligible demo week. Any decision to adopt another coverage convention belongs to a later phase and should preserve the original flags.
