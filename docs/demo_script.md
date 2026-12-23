# Two-minute portfolio walkthrough

Use the [synthetic demo evidence](../demo/README.md) and the original-workbook source trace in [source_trace.json](../demo/source_trace.json). Open them before starting. Rehearse the timings from the files on macOS. Authoring and rehearsal in Power BI Desktop are pending.

| Time | Show | Say |
| --- | --- | --- |
| 0:00–0:20 | [Demo selection](../demo/demo_selection.json) | “The original workbook reconciled across two sheets and 106 Monday-start weeks. Its coverage rule yielded zero eligible comparisons. This synthetic demo lets me show the same pipeline. For March 2 versus February 24, 2020, weekly net fell from £139 to £69.” |
| 0:20–0:55 | [SQL expectations](../demo/sql_expectations.json), then the bridge and contributor sections of the [brief](../demo/brief.md) | “Gross declined from £140 to £70. Cancellation magnitude stayed at £1, so the cancellation effect is zero and the entire £70 change is on the gross side. Product 00101 accounts for £70 of decline, and the United Kingdom accounts for £70 in the country view. Each dimension independently ties to the same net change.” |
| 0:55–1:30 | [Watchlist and workbook source trace](../demo/source_trace.json) | “The forest ranks fixture invoice C210008 first for March 2. It is a review lead. The key joins to an invoice with one accepted line, Fixture row 291, quantity minus one at £1, and invoice net minus £1. The original workbook trace is invoice 489434. Its eight lines total £505.30, including £83.40 on worksheet row 2.” |
| 1:30–2:00 | [Brief](../demo/brief.md), [packet](../demo/evidence.json), and [response](../demo/response.json) | “I can verify the brief’s £70 decline by following its citation to the weekly bridge for March 2. The evidence packet and validated response both carry the exact signed integer at scale 18. The invoice citation carries the same key as the SQL watchlist. The brief is generated offline and marks the cancellation baseline unassessed.” |

## Desktop rehearsal still pending

After a compatible, capacity-ready package is available for the selected report, rehearse the single-select week slicer, KPI and bridge display, contribution ranking, watchlist right-click drill-through, and Back navigation. Repeat the comparison on a second eligible week and verify the empty state. Use the [Desktop acceptance checklist](../powerbi/reconciliation.md) and capture screenshots only after those checks pass. The SQL/Markdown sequence above is ready to present from macOS.
