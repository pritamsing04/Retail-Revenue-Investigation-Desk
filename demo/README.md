# Verified demo bundle

The selected demo uses the **synthetic scoring fixture**. Its Monday is **2020-03-02**, its prior Monday is **2020-02-24**, and the rank-one watchlist invoice ID and key are **`C210008`**. Recorded fixture net falls from **£139.00 to £69.00**. Gross falls £70.00 and cancellation magnitude stays at £1.00.

| File | Evidence |
| --- | --- |
| [Demo selection](demo_selection.json) | Candidate count, selection rule, exact amounts, and drill-through key |
| [SQL expectations](sql_expectations.json) | Exact bridge, contributions, ranked invoice and line expectations for the selected week, with a second eligible week and an unavailable comparison |
| [Source trace](source_trace.json) | Fixture watchlist key C210008 and original workbook unscored invoice 489434, both checked against source rows |
| [Simulated benchmark](method_comparison.json) | Shared 87-invoice pool, top-20 hits, and the injection-type breakdown |
| [Cited brief](brief.md), [evidence](evidence.json), [response](response.json), [status](run_status.json) | Validated offline brief. The fixture's cancellation baseline is unassessed. |
| [Original workbook summary](workbook_summary.json) | Worksheet counts, exact controls and rollups, observed decline, and the unavailable workbook demo selection |

The [rebuild commands](../README.md#reproduce-on-macos) regenerate these artifacts from fresh outputs. The Power BI assets were verified against SQL on Mac. Desktop authoring, interactive behavior, and screenshots are pending.
