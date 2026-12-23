WITH line_totals AS (
    SELECT InvoiceKey, count(*) AS LineCount, sum(GrossUnits) AS GrossUnits,
        sum(CancellationUnits) AS CancellationUnits, sum(NetUnits) AS NetUnits
    FROM pbi_Line GROUP BY InvoiceKey
), invoice_totals AS (
    SELECT WeekStart, count(*) AS InvoiceCount, sum(GrossUnits) AS GrossUnits,
        sum(CancellationUnits) AS CancellationUnits, sum(NetUnits) AS NetUnits,
        count(WatchlistRank) AS WatchlistCount, count(RulesScore) AS ScoredCount
    FROM pbi_Invoice GROUP BY WeekStart
), dimension_totals AS (
    SELECT 'ProductChange' AS dimension, WeekStart, sum(CurrentNetUnits) AS current_units,
        sum(PriorNetUnits) AS prior_units, sum(DeltaNetUnits) AS delta_units FROM pbi_ProductChange GROUP BY 2
    UNION ALL
    SELECT 'CountryChange', WeekStart, sum(CurrentNetUnits), sum(PriorNetUnits),
        sum(DeltaNetUnits) FROM pbi_CountryChange GROUP BY 2
)
SELECT 'source_row_counts' AS check_name, count(*) AS failures FROM (
    SELECT (SELECT count(*) FROM pbi_Week) <> (SELECT count(*) FROM weekly_metrics) AS failed
    UNION ALL SELECT (SELECT count(*) FROM pbi_Invoice) <> (SELECT count(*) FROM invoice_summary)
    UNION ALL SELECT (SELECT count(*) FROM pbi_Line) <> (SELECT count(*) FROM transaction_lines)
    UNION ALL SELECT (SELECT count(*) FROM pbi_ProductChange) <> (SELECT count(*) FROM product_contributions)
    UNION ALL SELECT (SELECT count(*) FROM pbi_CountryChange) <> (SELECT count(*) FROM country_contributions)
) WHERE failed
UNION ALL
SELECT 'invoice_to_line_exact', count(*) FROM pbi_Invoice i FULL JOIN line_totals l USING (InvoiceKey)
WHERE i.InvoiceKey IS NULL OR l.InvoiceKey IS NULL OR i.LineCount IS DISTINCT FROM l.LineCount
    OR i.GrossUnits IS DISTINCT FROM l.GrossUnits OR i.CancellationUnits IS DISTINCT FROM l.CancellationUnits
    OR i.NetUnits IS DISTINCT FROM l.NetUnits
UNION ALL
SELECT 'weekly_sql_exact', count(*) FROM weekly_metrics w FULL JOIN invoice_totals i
    ON w.week_start = i.WeekStart
WHERE w.week_start IS NULL OR w.invoice_count IS DISTINCT FROM coalesce(i.InvoiceCount, 0)
    OR scaled_units(w.gross_sales) IS DISTINCT FROM coalesce(i.GrossUnits, 0)
    OR scaled_units(w.cancellation_value) IS DISTINCT FROM coalesce(i.CancellationUnits, 0)
    OR scaled_units(w.net_value) IS DISTINCT FROM coalesce(i.NetUnits, 0)
UNION ALL
SELECT 'weekly_watchlist_and_scores', count(*) FROM pbi_Week w LEFT JOIN invoice_totals i USING (WeekStart)
WHERE w.WatchlistCount IS DISTINCT FROM coalesce(i.WatchlistCount, 0)
    OR w.ScoredInvoiceCount IS DISTINCT FROM coalesce(i.ScoredCount, 0)
UNION ALL
SELECT 'eligible_dimension_values', count(*) FROM weekly_bridge b
    CROSS JOIN (VALUES ('ProductChange'), ('CountryChange')) dims(dimension)
    LEFT JOIN dimension_totals d ON d.WeekStart = b.week_start AND d.dimension = dims.dimension
WHERE b.comparison_eligible AND (
    coalesce(d.current_units, 0) IS DISTINCT FROM scaled_units(b.current_net_value)
    OR coalesce(d.prior_units, 0) IS DISTINCT FROM scaled_units(b.prior_net_value)
    OR coalesce(d.delta_units, 0) IS DISTINCT FROM scaled_units(b.delta_net)
)
UNION ALL
SELECT 'dimension_eligibility', count(*) FROM dimension_totals d LEFT JOIN weekly_bridge b
    ON d.WeekStart = b.week_start WHERE b.comparison_eligible IS DISTINCT FROM true;
