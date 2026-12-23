-- All money inputs are checked against the Phase 1 scale before these views are registered.
CREATE TEMP MACRO scaled_units(amount) AS replace(amount::VARCHAR, '.', '')::HUGEINT;

CREATE TEMP VIEW pbi_Week AS
WITH scored AS (
    SELECT week_start, count(*) AS invoices FROM invoice_scores GROUP BY 1
), alerts AS (
    SELECT week_start, count(*) AS invoices FROM invoice_watchlist GROUP BY 1
)
SELECT w.week_start AS WeekStart, w.week_end AS WeekEnd, w.is_partial_boundary_week::BIGINT AS IsPartial,
    w.possible_coverage_gap::BIGINT AS PossibleCoverageGap, w.observed_day_count AS ObservedDayCount,
    b.coverage_eligible::BIGINT AS TrendEligible, b.comparison_eligible::BIGINT AS ComparisonEligible,
    b.coverage_reason AS CoverageReason, b.prior_coverage_reason AS PriorCoverageReason,
    b.comparison_reason AS ComparisonReason,
    CASE b.comparison_reason WHEN 'eligible' THEN 'Comparable with the prior Monday.'
        WHEN 'missing_prior_week' THEN 'The prior Monday is outside the source week spine.'
        ELSE 'Prior-week comparison unavailable under the coverage rule.' END AS CoverageMessage,
    w.invoice_count AS InvoiceCount, coalesce(s.invoices, 0) AS ScoredInvoiceCount,
    coalesce(a.invoices, 0) AS WatchlistCount
FROM weekly_metrics w JOIN weekly_bridge b USING (week_start)
LEFT JOIN scored s USING (week_start) LEFT JOIN alerts a USING (week_start);

CREATE TEMP VIEW pbi_Invoice AS
SELECT i.invoice_key AS InvoiceKey, i.invoice_id AS InvoiceID, i.week_start AS WeekStart,
    i.invoice_timestamp AS InvoiceTimestamp, i.transaction_class AS Class, i.country AS Country,
    i.country_unknown::BIGINT AS CountryUnknown, i.line_count AS LineCount,
    scaled_units(i.gross_sales) AS GrossUnits, scaled_units(i.cancellation_value) AS CancellationUnits,
    scaled_units(i.net_value) AS NetUnits, a.week_isolation_forest_rank AS WatchlistRank,
    s.rules_score AS RulesScore, s.isolation_forest_score AS IsolationForestScore, s.rule_driver AS RuleDriver
FROM invoice_summary i LEFT JOIN invoice_scores s USING (invoice_key, week_start)
LEFT JOIN invoice_watchlist a USING (invoice_key, week_start);

CREATE TEMP VIEW pbi_Line AS
SELECT line_key AS LineKey, invoice_key AS InvoiceKey, source_sheet AS SourceSheet, source_row AS SourceRow,
    stock_code AS StockCode, stock_code_unknown::BIGINT AS StockCodeUnknown, description AS Description,
    country AS Country, country_unknown::BIGINT AS CountryUnknown, signed_quantity AS Quantity,
    scaled_units(unit_price) AS UnitPriceUnits, scaled_units(gross_sales) AS GrossUnits,
    scaled_units(cancellation_value) AS CancellationUnits, scaled_units(net_value) AS NetUnits
FROM transaction_lines;

CREATE TEMP VIEW pbi_ProductChange AS
WITH labels AS (
    SELECT stock_code, stock_code_unknown, min(nullif(trim(description), '')) AS label
    FROM transaction_lines GROUP BY 1, 2
)
SELECT p.week_start AS WeekStart,
    CASE WHEN p.stock_code_unknown THEN 'missing:' ELSE 'stock:' END || p.stock_code AS ProductKey,
    p.stock_code AS StockCode, p.stock_code_unknown::BIGINT AS StockCodeUnknown,
    CASE WHEN p.stock_code_unknown THEN '[Missing stock code]'
         ELSE '[' || p.stock_code || ']' || coalesce(' ' || l.label, '') END AS ProductLabel,
    scaled_units(p.current_net) AS CurrentNetUnits, scaled_units(p.prior_net) AS PriorNetUnits,
    scaled_units(p.delta_net) AS DeltaNetUnits, p.decrease_rank AS DecreaseRank, p.increase_rank AS IncreaseRank
FROM product_contributions p LEFT JOIN labels l USING (stock_code, stock_code_unknown);

CREATE TEMP VIEW pbi_CountryChange AS
SELECT week_start AS WeekStart,
    CASE WHEN country_unknown THEN 'missing:' ELSE 'country:' END || country AS CountryKey,
    country AS Country, country_unknown::BIGINT AS CountryUnknown,
    CASE WHEN country_unknown THEN '[Missing country]' ELSE country END AS CountryLabel,
    scaled_units(current_net) AS CurrentNetUnits, scaled_units(prior_net) AS PriorNetUnits,
    scaled_units(delta_net) AS DeltaNetUnits, decrease_rank AS DecreaseRank, increase_rank AS IncreaseRank
FROM country_contributions;

CREATE TEMP VIEW pbi_BridgeStep AS
SELECT * FROM (VALUES (1, 'Prior net'), (2, 'Gross change'), (3, 'Cancellation effect')) b(SortOrder, Step);
