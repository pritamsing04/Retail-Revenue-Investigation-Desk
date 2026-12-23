WITH invoice_from_lines AS (
    SELECT invoice_key, count(*) AS line_count, count(DISTINCT invoice_timestamp) AS timestamps,
        count(DISTINCT week_start) AS weeks, count(DISTINCT transaction_class) AS classes,
        count(DISTINCT country) AS countries, min(invoice_id) AS invoice_id,
        min(invoice_timestamp) AS invoice_timestamp, min(week_start) AS week_start,
        min(transaction_class) AS transaction_class,
        sum(gross_sales) AS gross_sales, sum(cancellation_value) AS cancellation_value,
        sum(net_value) AS net_value
    FROM transaction_lines GROUP BY invoice_key
), weekly_from_lines AS (
    SELECT week_start, count(*) AS line_count, count(DISTINCT invoice_key) AS invoice_count,
        count(DISTINCT invoice_key) FILTER (WHERE transaction_class = 'sale') AS sale_invoice_count,
        count(DISTINCT invoice_key) FILTER (WHERE transaction_class = 'cancellation') AS cancellation_invoice_count,
        sum(gross_sales) AS gross_sales, sum(cancellation_value) AS cancellation_value,
        sum(net_value) AS net_value
    FROM transaction_lines GROUP BY week_start
)
SELECT 'unique_source_location' AS check_name, count(*) - count(DISTINCT (source_sheet, source_row)) AS failures FROM source_rows
UNION ALL
SELECT 'unique_treatment_location', count(*) - count(DISTINCT (source_sheet, source_row)) FROM line_treatment
UNION ALL
SELECT 'source_treatment_bijection', count(*) FROM source_rows s
    FULL JOIN line_treatment t USING (source_sheet, source_row)
    WHERE s.source_row IS NULL OR t.source_row IS NULL
UNION ALL
SELECT 'overlap_copy_link', count(*) FROM sheet_overlap_copies c
    LEFT JOIN source_rows original ON (c.retained_source_sheet, c.retained_source_row)
        = (original.source_sheet, original.source_row)
    LEFT JOIN source_rows copy ON (c.source_sheet, c.source_row) = (copy.source_sheet, copy.source_row)
    LEFT JOIN line_treatment t ON (c.source_sheet, c.source_row) = (t.source_sheet, t.source_row)
    LEFT JOIN sheet_overlap_copies duplicate_original
        ON (c.retained_source_sheet, c.retained_source_row)
        = (duplicate_original.source_sheet, duplicate_original.source_row)
    WHERE original.source_row IS NULL OR copy.source_row IS NULL OR original.raw_values IS DISTINCT FROM copy.raw_values
        OR t.primary_reason IS DISTINCT FROM 'cross_sheet_overlap_copy'
        OR duplicate_original.source_row IS NOT NULL
UNION ALL
SELECT 'line_key_unique', count(*) - count(DISTINCT line_key) FROM transaction_lines
UNION ALL
SELECT 'invoice_key_unique', count(*) - count(DISTINCT invoice_key) FROM invoice_summary
UNION ALL
SELECT 'week_key_unique', count(*) - count(DISTINCT week_start) FROM weekly_metrics
UNION ALL
SELECT 'accepted_source_link', count(*) FROM transaction_lines l
    FULL JOIN (SELECT * FROM line_treatment WHERE primary_reason IS NULL) t
        USING (source_sheet, source_row)
    LEFT JOIN source_rows s USING (source_sheet, source_row)
    WHERE l.line_key IS NULL OR t.source_row IS NULL OR s.source_row IS NULL
        OR l.net_value IS DISTINCT FROM s.source_signed_value
UNION ALL
SELECT 'line_week', count(*) FROM transaction_lines
    WHERE week_start IS DISTINCT FROM date_trunc('week', invoice_timestamp)::DATE
UNION ALL
SELECT 'line_sign_arithmetic_and_class', count(*) FROM transaction_lines
    WHERE unit_price IS NULL OR unit_price <= 0 OR signed_quantity IS NULL
        OR NOT coalesce(
            transaction_class = 'sale' AND signed_quantity > 0
                AND gross_sales > 0 AND cancellation_value = 0 AND regexp_full_match(invoice_id, '[0-9]{6}')
            OR transaction_class = 'cancellation' AND signed_quantity < 0
                AND cancellation_value > 0 AND gross_sales = 0 AND regexp_full_match(invoice_id, 'C[0-9]{6}'),
            false
        )
        OR net_value IS DISTINCT FROM gross_sales - cancellation_value
        OR net_value IS DISTINCT FROM signed_quantity * unit_price
UNION ALL
SELECT 'invoice_grain_and_rollup', count(*) FROM invoice_from_lines l
    FULL JOIN invoice_summary i USING (invoice_key)
    WHERE l.timestamps IS DISTINCT FROM 1 OR l.weeks IS DISTINCT FROM 1 OR l.classes IS DISTINCT FROM 1
        OR l.countries IS DISTINCT FROM 1
        OR l.invoice_id IS DISTINCT FROM i.invoice_id
        OR l.invoice_timestamp IS DISTINCT FROM i.invoice_timestamp
        OR l.week_start IS DISTINCT FROM i.week_start
        OR l.transaction_class IS DISTINCT FROM i.transaction_class
        OR l.line_count IS DISTINCT FROM i.line_count
        OR l.gross_sales IS DISTINCT FROM i.gross_sales
        OR l.cancellation_value IS DISTINCT FROM i.cancellation_value
        OR l.net_value IS DISTINCT FROM i.net_value
        OR i.net_value IS DISTINCT FROM i.gross_sales - i.cancellation_value
UNION ALL
SELECT 'week_rollup', count(*) FROM weekly_from_lines l
    FULL JOIN weekly_metrics w USING (week_start)
    WHERE w.week_start IS NULL OR w.line_count IS DISTINCT FROM coalesce(l.line_count, 0)
        OR w.invoice_count IS DISTINCT FROM coalesce(l.invoice_count, 0)
        OR w.sale_invoice_count IS DISTINCT FROM coalesce(l.sale_invoice_count, 0)
        OR w.cancellation_invoice_count IS DISTINCT FROM coalesce(l.cancellation_invoice_count, 0)
        OR w.gross_sales IS DISTINCT FROM coalesce(l.gross_sales, 0)
        OR w.cancellation_value IS DISTINCT FROM coalesce(l.cancellation_value, 0)
        OR w.net_value IS DISTINCT FROM coalesce(l.net_value, 0)
        OR w.net_value IS DISTINCT FROM w.gross_sales - w.cancellation_value
UNION ALL
SELECT 'week_spine', count(*) FROM (
    SELECT week_start, week_end, lag(week_start) OVER (ORDER BY week_start) AS prior_week
    FROM weekly_metrics
) w WHERE isodow(week_start) != 1 OR week_end != week_start + 6
    OR (prior_week IS NOT NULL AND week_start != prior_week + 7)
ORDER BY check_name;
