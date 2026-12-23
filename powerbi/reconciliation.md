# Phase 4 reconciliation checklist

Statuses reflect the workbook package and the work performed on macOS. Windows report checks remain pending. Record the Desktop version, export folder, selected Monday, and evidence path when executing them.

## Mac package checks

| Check | Status | Evidence |
| --- | --- | --- |
| UTF-8 CSV schema, data types, and row counts | Pass | `manifest.json` records 106 Week, 48,284 Invoice, 1,033,061 Line, 0 ProductChange, 0 CountryChange, 3 BridgeStep, and 1 Settings rows. Every CSV matches its exact typed SQL readback. |
| Keys and relationships | Pass | Each export key is nonnull and unique. All four documented foreign keys are complete. |
| Amounts and line grain | Pass | Invoice and Line totals match independently at the stored scale. Week invoice aggregates reconcile to Phase 1. Fixture checks cover nonempty product and country contributions, repeated source lines, and the watchlist join. |
| Import capacity | Fail | Invoice gross, cancellation, and net units and Line unit price, gross, cancellation, and net units exceed the documented Whole Number model range. See per-column failing row counts and subtotals in `manifest.json`. |
| Demo evidence availability | Fail | The original workbook has zero eligible pairs and Phase 3 selected no demo. The demo and alternate eligible sample are null. The unavailable sample and invoice source trace are present. |
| Mac asset reproducibility | Pass | A second export matches all seven CSVs and both JSON files byte for byte. |
| Authoring field review | Pass | M types come from the manifest. DAX uses the exported names and the four documented model relationships. Hands-on expression execution is a separate Desktop check. |

Workbook gross is £20,424,399.027999999923162516, cancellation magnitude is £1,465,621.129999999992705114, and net is £18,958,777.897999999930457402. The unavailable sample compares **2009-12-07** against **2009-11-30**. Current and prior recorded nets are respectively £232,310.099999999998721320 and £258,496.319999999998778340. The DAX prior measures, deltas, and bridge should be blank because the pair is ineligible. Observed prior totals remain available in SQL expectations for audit purposes.

In the independent original invoice reference, invoice `489434` has eight accepted lines and £505.30 net. `Year 2009-2010` row 2 accounts for £83.40. It is an ordinary invoice source trace outside any Phase 3 demo watchlist.

## Windows report checks

| Check | Status | How to verify |
| --- | --- | --- |
| Import and type application | Pending | Use a capacity-ready manifest. Confirm exactly seven loaded queries, row counts, IDs as Text, dates and timestamps, and Whole Number units without conversion errors. Compare raw integers to the CSV on an amount with more than 15 digits. |
| Active relationships | Pending | Inspect Model view for the four specified one-to-many single-direction relationships and the two disconnected tables. |
| Demo slicer and cards | Pending | Save the demo Monday selected when available. Compare gross, cancellation, net, prior net, signed change, and percentage with `demo_week.bridge_gbp`. Compare monetary display at its chosen precision and use SQL units for exact evidence. |
| Waterfall | Pending | Compare prior net, gross change, and signed cancellation effect in order. Verify the first bar origin and ending Total. If using the ordered matrix fallback, record that choice and reconcile the sum to the current net card. |
| Contributions and interactions | Pending | Compare ranks and signed deltas to each sample's `top_contributions`. Test up to five per direction and check that selecting a contribution or alert leaves KPIs and bridge intact. |
| Trend independence | Pending | Change the overview slicer and confirm the trend still shows all weeks with `TrendEligible = 1`. |
| Watchlist and drill-through | Pending | Compare the displayed rank, key, ID, class, amounts, scores, and rule driver. Drill into rank 1 and compare every `LineKey`, source coordinate, quantity, unit price, and line total to `drillthrough`. Count repeated lines independently. Use Back to confirm the original week selection. |
| Other eligible comparison | Pending | Repeat the card, bridge, and contribution checks for `other_eligible_week`. If there are no scored invoices, check the watchlist status message and empty table. |
| Unavailable and empty states | Pending | Temporarily remove the eligibility filter from the slicer and pick the unavailable sample. Prior and change measures should be blank and status should explain availability. Clear the selection and test with multiple weeks in context. Restore the eligible filter. In any complete week with zero accepted invoices current money must display zero. |
| Save and capture | Pending | Save the verified workbook report and capture both real Desktop pages. Record the Desktop version and waterfall behavior. |

## Test-only package

The Mac-driven import fixture uses tiny exact amounts that fit the Whole Number bounds. It contains repeated accepted lines, a populated watchlist, two eligible comparisons, and an unavailable comparison. Its demo is **2020-01-27** against **2020-01-20**, with watchlist key `000031`, rank 1 and two lines. Use the fixture's own `manifest.json` and `sql_expectations.json` to test report behavior in Desktop. Fixture evidence cannot substitute for original-workbook authoring or acceptance.
