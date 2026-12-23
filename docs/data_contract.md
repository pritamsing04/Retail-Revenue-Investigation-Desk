# Phase 1 data contract

## Grain and keys

| Relation | Grain and key | Main fields |
| --- | --- | --- |
| `source_rows` | One observed Excel row per `(source_sheet, source_row)` | `raw_values`, normalized IDs, parsed fields, `source_signed_value`, numeric parse issues |
| `line_treatment` | One outcome per source location | Ordered `issues` and nullable `primary_reason`. A null primary reason means accepted. |
| `exclusion_ledger` | One excluded source row | Primary and overlapping reasons, parsed fields, raw payload, and matching source location for overlap copies |
| `transaction_lines` | One accepted source row per `line_key` | Source location, `invoice_key`, `invoice_id`, `invoice_timestamp`, `week_start`, `transaction_class`, stock, country, customer, description, signed quantity, unit price, money values, duplicate flags |
| `invoice_summary` | One accepted invoice per `invoice_key` | Source invoice ID, timestamp, week, class, country, `line_count`, money values |
| `weekly_metrics` | One Monday per `week_start` | `week_end`, coverage flags, source activity, accepted line and invoice counts, invoice class counts, money values |

`line_key` is the JSON array of worksheet name and Excel row number encoded as text, with the row number as a string. It is stable across rebuilds of the same workbook. `invoice_key` is the normalized `invoice_id` after overlap handling and conflict checks. Join lines to invoices on `invoice_key`, and invoices to weeks on `week_start`. The workbook's typed ID is available in `source_rows.raw_values`.

The normalized IDs are text with surrounding whitespace removed. Invoice and stock IDs are uppercased, and the literal zeroes in text IDs are preserved. Numeric integer IDs honor a simple all-zero Excel format such as `000000`. `stock_code` is a stable product identifier and `description` is separate line-level text. Missing customer IDs stay null. Otherwise eligible lines with missing stock or country use the display value `Unknown`. The `stock_code_unknown` and `country_unknown` flags distinguish the missing buckets from a literal source value.

## Source rows and dates

The importer reads every data worksheet, including hidden worksheets, and expects each to have supported headers on Excel row 1. Headers can be reordered. It records the original names and 1-based column positions. Blank rows through the last row present in the worksheet XML are counted as skipped. A row with any typed non-null cell value, including one outside the required fields, is observed. Rows beyond the last represented row lie outside the count.

`raw_values` stores the mapped fields and additional non-null cells by Excel column. Each cell records its Excel type, typed value, and style index. Numeric values are serialized as decimal text in the JSON. Excel dates are decoded with the workbook epoch and serialized as ISO values. Cached values are used for formulas. The pinned openpyxl reader decodes cell types, with numeric cell values taken directly from the underlying OOXML text.

`invoice_timestamp` is the workbook's local wall-clock timestamp without a timezone. The importer also accepts ISO date or timestamp strings without a timezone. A Monday `week_start` and Sunday `week_end` bound each calendar week.

The week spine spans the earliest and latest parseable source dates, including excluded rows. Both boundary weeks are marked `is_partial_boundary_week` because the extract gives no assurance that the full interval was collected. `source_dated_row_count` counts dated source rows, including overlap copies. `observed_day_count` counts distinct dates represented by those rows. `possible_coverage_gap` is true when fewer than seven dates in the week have any source rows. Closures, inactivity, and collection gaps can all produce this flag. Even seven observed dates establish activity on those dates only. Zero-activity weeks remain in the spine. A week with source rows and no accepted lines has zero accepted activity.

## Fixed-point money

| Field | Type and meaning |
| --- | --- |
| `signed_quantity` | `BIGINT`, positive for sales and negative for cancellations |
| `unit_price` | `DECIMAL(28,18)`, source sterling unit price |
| `gross_sales` | `DECIMAL(38,18)`, positive sale value or zero |
| `cancellation_value` | `DECIMAL(38,18)`, positive cancellation magnitude or zero |
| `net_value` | `DECIMAL(38,18)`, gross sales minus cancellation value |
| `source_signed_value` | `DECIMAL(38,22)`, parsed source quantity times source price, including excluded rows and fractional source quantities |

The workbook contains genuine sub-penny values such as £0.001 and OOXML representations such as `4.6500000000000004`. The scale of 18 preserves the maximum stored price precision observed in the original file. Source quantities have a four-place audit scale, so a parseable fractional quantity still contributes to the source control even though it cannot be accepted. Source products are computed exactly before conversion to DuckDB decimals. The importer checks scale and input capacity, and bounds the absolute source product sum so every stored product and aggregate fits. Out-of-contract precision or range fails the build. Display rounding can be applied after aggregation. JSON money values are strings to preserve their exact decimal values.

## Treatment decisions

- A six-digit invoice ID with positive integral quantity and positive unit price is a sale. A case-insensitive `C` followed by six digits with negative integral quantity and positive unit price is a cancellation. The measured value includes otherwise qualifying carriage, discounts, fees, and manual adjustments, as well as goods. Examples are `POST`, `DOT`, `D`, `M`, and `ADJUST`. The stock code profile quantifies these codes by class. The measure is net transaction value of accepted workbook lines.
- The six `A`-prefixed invoices carry stock code `B` and description `Adjust bad debt`. Their source signed value is −£147,614.0800000000030000000000. They remain outside both transaction classes. Non-C negative quantities, C-positive quantities, and nonpositive prices are separately visible in overlapping issues.
- Exact typed-row repeats are flagged using the full raw payload, including style and any extra cells. The two original worksheets contain a verified duplicated block. The final 22,523 rows of `Year 2009-2010` (502940–525462) match the first 22,523 rows of `Year 2010-2011` (2–22524) as a multiset with identical typed rows and multiplicities. Their dates span 2010-12-01 through 2010-12-09. The copied block carries £377,488.4499999999984276800000 in source signed value. The rule checks that all shared IDs occupy a contiguous suffix and prefix, that both sheets have rows outside the overlap, that multiple IDs are shared, and that every typed row has equal multiplicity. It keeps the suffix and links each excluded copy to its corresponding typed-row occurrence in the suffix. Repeated lines within the retained source block and elsewhere stay if they qualify.
- The original workbook profiles 83 IDs with differing timestamps by 1–9 minutes. These groups share their week and country, and the cross-sheet member has matching copies in the verified overlap. Many groups are contiguous and look like one invoice recorded over several minutes, but the workbook supplies no authoritative invoice time or reuse key. Conflicting groups are quarantined to avoid fabricating an invoice timestamp or splitting one order. Same-ID lines with one valid timestamp, country, and class are grouped as one invoice regardless of line count. Any conflicting valid time, week, country, or class is treated as ambiguous. Missing or invalid dates are addressed by line-level exclusion.

### Primary reason order

Every excluded row has the first applicable reason in this order. Additional reasons remain in `issues`.

1. `cross_sheet_overlap_copy`
2. `missing_quantity` or `unparseable_quantity`, then `missing_price` or `unparseable_price`
3. `missing_invoice_id`, `unsupported_invoice_prefix`, or `invalid_invoice_id`
4. `invalid_invoice_date`
5. `nonpositive_price`
6. `zero_quantity`
7. `nonintegral_quantity`
8. `negative_non_c_quantity`
9. `positive_c_quantity`
10. `ambiguous_invoice_id`

## Audit outputs

| File | Contents |
| --- | --- |
| `source_profile.json` | Workbook fingerprint, sheet mappings and counts, typed nulls, date bounds, ID shapes, prefix/sign cross-tab, precision and capacity, duplicates, invoice conflicts, overlap blocks, and dimension/code treatment |
| `exclusion_ledger.csv` | Every excluded source location, primary and overlapping issues, parseable signed value, overlap link where applicable, and typed source data |
| `reconciliation.json` | Per-sheet and total source controls, unvalued counts, primary reason counts and signed values, overlapping issues, examples, line/invoice/week rollups, check results |
| `invoice_exceptions.csv` | IDs with conflicts or cross-sheet appearances, counts, sheets, timestamps, signed source value, and excluded row counts |
| `duplicate_groups.csv` | Exact-repeat signatures, source coordinates, multiplicity, affected source value, and accepted value |

The build checks source locations, one treatment per source row, accepted-source links, overlap-copy links, key uniqueness, expected signs, money arithmetic, invoice grain, and the Monday week spine and rollups. Source row counts and parseable signed values reconcile by worksheet and overall. Any uncomputable product is counted separately. The database and audit files are staged until all checks pass. Database publication replaces the file atomically after the audit files are written.

## Original workbook verification

The source contains 525,461 and 541,910 rows in workbook order, with zero skipped blank rows and zero unvalued products. Phase 1 accepts 1,033,061 rows across 48,284 invoices and 106 weeks. The 34,310 primary exclusions comprise 22,523 verified overlap copies, 6,024 nonpositive prices, 5,756 rows with ambiguous invoice IDs, six unsupported prefixes, and one C-prefixed positive quantity. The retained population includes 11,767 additional exact-repeat lines worth approximately £54,073.92 net.

Accepted totals at the stored scale are £20,424,399.027999999923162516 gross, £1,465,621.129999999992705114 cancellation magnitude, and £18,958,777.897999999930457402 net. The week spine runs from 2009-11-30 through 2011-12-05. The interior weeks starting 2009-12-28 and 2010-12-27 have zero observed source rows.

The SQL smoke check traces `Year 2009-2010` row 2 to sale invoice `489434`. The line has 12 units of stock `85048` priced at £6.95, yielding £83.40. The invoice has eight lines and £505.30 net. Its week begins 2009-11-30 and has £258,496.319999999998778340 net.
