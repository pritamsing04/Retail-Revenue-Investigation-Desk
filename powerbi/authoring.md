# Power BI Desktop authoring

## Handoff status

| Stage | Status | Evidence |
| --- | --- | --- |
| Mac asset preparation | Pass | Seven CSVs exported and read back exactly against DuckDB. The manifest records schema, keys, relationships, reconciliation, and capacity findings. |
| Original-workbook import readiness | Fail | The common Phase 1 scale is 10¹⁸ units per GBP. Several columns and their totals exceed Power BI Whole Number capacity. The M loader rejects the package before type conversion. |
| Windows authoring | Pending | The inspected host is macOS arm64. A Windows installer and UTM are present, with no registered Windows guest available for authoring in the inspected environment. A compatible workbook money representation also needs a decision. |
| Windows hands-on verification | Pending | See the [reconciliation checklist](reconciliation.md). |

The model must store exact signed whole units. Power BI's documented largest Whole Number is 9,223,372,036,854,775,806, so a positive amount above approximately £9.223372036854775806 can exceed that model type at the audited scale. Summed filter contexts can also exceed capacity when every row fits. The exporter checks row ranges and uses full positive and negative subtotals as safe bounds for arbitrary filters on summed monetary columns. It preserves exact integer strings in UTF-8 CSV and makes the import-readiness flag false. The proposed single-column Whole Number schema cannot represent this workbook at the required scale. Changing the representation requires a decision about exact storage, aggregation, and reconciliation. [Microsoft's Power BI data types and limits](https://learn.microsoft.com/en-us/power-bi/transform-model/desktop-data-types)

Phase 3's original-workbook demo record contains no eligible week or watchlist invoice. The two issue classes are independent. A compatible money representation alone will still yield an empty eligible slicer, trend, and watchlist under the existing coverage rule.

## Generate the package on macOS

```sh
source .venv/bin/activate
python -m retail_desk.export_powerbi \
  --db outputs/desk.duckdb \
  --demo outputs/model/demo_selection.json \
  --out outputs/powerbi
```

The command succeeds when the exact exports reconcile. Read `desktop_import_ready` in `manifest.json` for the separate Desktop gate. The original-workbook files are valid audit exports and blocked inputs to the supplied Whole Number import. Keep them as CSV. Opening the monetary fields with spreadsheet type inference can lose digits.

The manifest records the ordered column schema and row counts. `sql_expectations.json` contains the Phase 3 selection record, selected and alternate eligible comparisons when available, one unavailable comparison, and source-line evidence. The exporter checks that any selected demo agrees with the database's top eligible decline and its rank-one watchlist key. Product labels use the bracketed stock key and the lexicographic minimum nonblank description across accepted lines. Missing stock and country buckets have explicit keys and labels.

## Import and model on Windows

Use a 64-bit Windows Power BI Desktop environment. Perform the remaining authoring steps against a package whose manifest permits import. The separate small fixture package can exercise the steps for testing while the workbook remains blocked. [Power BI Desktop installation and requirements](https://learn.microsoft.com/en-us/power-bi/fundamentals/desktop-get-the-desktop)

1. Copy the selected CSV folder and its manifest to Windows. In Power Query, create a Text parameter named `ExportFolder`, with the absolute Windows folder path.
2. Create a blank query named `ImportTable` and paste [ImportTable.pq](ImportTable.pq) into its Advanced Editor. Disable load on the helper. Its manifest gate stops unsafe imports. Its whole-number parser assembles integer chunks with decimal arithmetic and verifies the conversion.
3. For each CSV, use **Home > Get data > Text/CSV > Transform Data**. Confirm comma delimiter and UTF-8. Remove any automatically added `Changed Type` step by replacing the query in Advanced Editor with the corresponding expression below. Name the queries exactly as shown and enable load for those seven tables.
4. Choose **Close & Apply**. Review the types below in Column tools. For identifiers, ranks, source rows, flags, and numeric line detail columns used as fields, set default summarization to **Don't summarize**. Use measures for money shown in report visuals.
5. Disable automatic relationship detection for this file. In **Model view > Manage relationships**, remove unintended auto-created links and add the four relationships below. Confirm each is active, one-to-many, and single-direction from the first table to the second. Keep `Settings` and `BridgeStep` disconnected. [Microsoft's relationship setup guidance](https://learn.microsoft.com/en-us/power-bi/transform-model/desktop-create-and-manage-relationships)
6. Paste each definition from [measures.dax](measures.dax) individually via **New measure**. Format money measures as GBP and `Net Change Pct` as a percentage. Do comparisons at exact scaled integer units in CSV/DuckDB or within verified Whole Number range in the model. The GBP result of DAX division and displayed visual precision are for presentation.

| Query | Advanced Editor expression |
| --- | --- |
| Week | `ImportTable("Week")` |
| Invoice | `ImportTable("Invoice")` |
| Line | `ImportTable("Line")` |
| ProductChange | `ImportTable("ProductChange")` |
| CountryChange | `ImportTable("CountryChange")` |
| BridgeStep | `ImportTable("BridgeStep")` |
| Settings | `ImportTable("Settings")` |

### Column type map

| Table | Power BI type | Columns |
| --- | --- | --- |
| Week | Date | WeekStart, WeekEnd |
| Week | Text | CoverageReason, PriorCoverageReason, ComparisonReason, CoverageMessage |
| Week | Whole Number | IsPartial, PossibleCoverageGap, ObservedDayCount, TrendEligible, ComparisonEligible, InvoiceCount, ScoredInvoiceCount, WatchlistCount |
| Invoice | Text | InvoiceKey, InvoiceID, Class, Country, RuleDriver |
| Invoice | Date | WeekStart |
| Invoice | Date/Time | InvoiceTimestamp |
| Invoice | Whole Number | CountryUnknown, LineCount, GrossUnits, CancellationUnits, NetUnits, WatchlistRank |
| Invoice | Decimal Number | RulesScore, IsolationForestScore |
| Line | Text | LineKey, InvoiceKey, SourceSheet, StockCode, Description, Country |
| Line | Whole Number | SourceRow, StockCodeUnknown, CountryUnknown, Quantity, UnitPriceUnits, GrossUnits, CancellationUnits, NetUnits |
| ProductChange | Date | WeekStart |
| ProductChange | Text | ProductKey, StockCode, ProductLabel |
| ProductChange | Whole Number | StockCodeUnknown, CurrentNetUnits, PriorNetUnits, DeltaNetUnits, DecreaseRank, IncreaseRank |
| CountryChange | Date | WeekStart |
| CountryChange | Text | CountryKey, Country, CountryLabel |
| CountryChange | Whole Number | CountryUnknown, CurrentNetUnits, PriorNetUnits, DeltaNetUnits, DecreaseRank, IncreaseRank |
| BridgeStep | Text | Step |
| BridgeStep | Whole Number | SortOrder |
| Settings | Whole Number | MoneyScale |

| One side | Many side |
| --- | --- |
| Week[WeekStart] | Invoice[WeekStart] |
| Invoice[InvoiceKey] | Line[InvoiceKey] |
| Week[WeekStart] | ProductChange[WeekStart] |
| Week[WeekStart] | CountryChange[WeekStart] |

## Page 1 · Weekly Overview

1. Add a slicer using `Week[WeekStart]` directly. Turn on single select and filter the slicer visual to `ComparisonEligible = 1`. Select the demo Monday from `sql_expectations.json` when present and save it as the default. For an empty eligible set, leave the selection unset and display `Coverage Status`.
2. Place a compact KPI matrix or cards for `Net`, `Prior Net`, `Net Change`, `Net Change Pct`, `Gross`, and `Cancellation`. Include `Coverage Status`. A complete selected week with no invoice rows has zero current money. Prior and change measures depend on comparability.
3. Add a date-axis line chart with `Week[WeekStart]` and `Net`, `Gross`, `Cancellation`. Set the chart's visual filter to `TrendEligible = 1`. Select the slicer, use **Format > Edit interactions**, and set the trend chart to **None**.
4. Select `BridgeStep[Step]` and choose **Sort by column > SortOrder**. Put Step on the waterfall Category and `Bridge Value` on Y with no Breakdown. Sort ascending by Step using its model order. For the selected week verify that the first bar begins at zero with prior net, the two signed changes follow it, and the final Total equals current net. If the installed waterfall cannot render these semantics, use an ordered matrix with Step and Bridge Value and show the current net card as the ending total. Record which visual was used.
5. Add four contribution tables. For products show `ProductLabel`, the corresponding rank and `Product Delta`. For countries use `CountryLabel`, the corresponding rank and `Country Delta`. In each decrease table filter `DecreaseRank` between 1 and 5, inclusive, and sort ascending. Use the same filter and sort on `IncreaseRank` for increase tables. This retains the signs and the SQL key tie-break.
6. Add the watchlist table using `Invoice[InvoiceKey]`, `Invoice[InvoiceID]`, `WatchlistRank`, `Class`, `Invoice Net`, both scores, and `RuleDriver`. Set its visual filter to nonblank `WatchlistRank` and sort rank ascending. Place `Watchlist Status` beside the table for empty weeks.
7. In **Edit interactions**, select each contribution and watchlist visual in turn. Set its interaction with the KPI cards, bridge and trend to **None**. Keep slicer filtering enabled for KPIs, bridge, contribution tables, and watchlist.

## Page 2 · Invoice Investigation

1. Add `Invoice[InvoiceKey]` to the page's **Drill-through** filters. Turn **Keep all filters** off. Use the generated Back button or add **Insert > Buttons > Back**. [Microsoft's drill-through setup and navigation](https://learn.microsoft.com/en-us/power-bi/create-reports/desktop-drillthrough)
2. Add identity cards for invoice ID, key, date, class, and country, with `Invoice Gross`, `Invoice Cancellation`, and `Invoice Net`. Use the unique key as context. Add a line table with `LineKey`, `SourceSheet`, `SourceRow`, `StockCode`, `Description`, `Quantity`, `Line Price`, and `Line Net`. Display price and line net at a readable precision and retain exact source units for audit. Include `LineKey` to keep repeated lines distinct.
3. On Weekly Overview right-click an invoice row and select **Drill through > Invoice Investigation**. In edit mode use Ctrl-click for Back. Verify the line count, exact keys, coordinates and totals against the expectations, then confirm the overview retains its week selection.
4. Run the [checklist](reconciliation.md). Once the workbook report is authorable, save it as `Retail Revenue Investigation Desk.pbix` and capture both report pages from the verified session. Record the Desktop version, waterfall choice, and screenshot paths.
