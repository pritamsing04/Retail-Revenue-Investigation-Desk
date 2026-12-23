CREATE TABLE line_treatment AS
WITH rules AS (
    SELECT s.source_sheet, s.source_row,
        list_filter([
            CASE WHEN c.source_row IS NOT NULL THEN 'cross_sheet_overlap_copy' END,
            nullif(split_part(s.parse_issues, '|', 1), ''),
            nullif(split_part(s.parse_issues, '|', 2), ''),
            CASE WHEN s.invoice_id IS NULL THEN 'missing_invoice_id'
                 WHEN s.transaction_class IS NULL AND s.invoice_prefix NOT IN ('', 'C')
                    THEN 'unsupported_invoice_prefix'
                 WHEN s.transaction_class IS NULL THEN 'invalid_invoice_id' END,
            CASE WHEN s.invoice_timestamp IS NULL THEN 'invalid_invoice_date' END,
            CASE WHEN s.unit_price <= 0 THEN 'nonpositive_price' END,
            CASE WHEN s.quantity = 0 THEN 'zero_quantity' END,
            CASE WHEN s.quantity != trunc(s.quantity) THEN 'nonintegral_quantity' END,
            CASE WHEN s.quantity < 0 AND NOT starts_with(coalesce(s.invoice_id, ''), 'C')
                THEN 'negative_non_c_quantity' END,
            CASE WHEN s.quantity > 0 AND starts_with(s.invoice_id, 'C')
                THEN 'positive_c_quantity' END,
            CASE WHEN s.transaction_class IS NOT NULL
                    AND (i.timestamps > 1 OR i.weeks > 1 OR i.countries > 1 OR i.classes > 1)
                THEN 'ambiguous_invoice_id' END
        ], issue -> issue IS NOT NULL) AS issues
    FROM profiled_source s
    LEFT JOIN invoice_id_profile i USING (invoice_id)
    LEFT JOIN sheet_overlap_copies c USING (source_sheet, source_row)
)
SELECT *, list_extract(issues, 1) AS primary_reason
FROM rules;

CREATE VIEW exclusion_ledger AS
SELECT s.source_sheet, s.source_row, s.invoice_id, s.invoice_timestamp, s.stock_code,
    s.country, s.quantity, s.unit_price, s.source_signed_value, t.primary_reason,
    t.issues, c.retained_source_sheet, c.retained_source_row, s.raw_values
FROM source_rows s
JOIN line_treatment t USING (source_sheet, source_row)
LEFT JOIN sheet_overlap_copies c USING (source_sheet, source_row)
WHERE t.primary_reason IS NOT NULL;

CREATE TABLE transaction_lines AS
SELECT to_json([s.source_sheet, s.source_row::VARCHAR])::VARCHAR AS line_key,
    s.source_sheet, s.source_row,
    s.invoice_id AS invoice_key, s.invoice_id, s.invoice_timestamp, s.week_start,
    s.transaction_class,
    coalesce(s.stock_code, 'Unknown') AS stock_code, s.stock_code IS NULL AS stock_code_unknown,
    coalesce(s.country, 'Unknown') AS country, s.country IS NULL AS country_unknown,
    s.customer_id, s.description, s.quantity::BIGINT AS signed_quantity, s.unit_price,
    s.duplicate_group_size, s.duplicate_group_size > 1 AS apparent_duplicate,
    CASE WHEN s.transaction_class = 'sale' THEN s.source_signed_value ELSE 0 END::DECIMAL(38, @PRICE_SCALE@)
        AS gross_sales,
    CASE WHEN s.transaction_class = 'cancellation' THEN -s.source_signed_value ELSE 0 END::DECIMAL(38, @PRICE_SCALE@)
        AS cancellation_value,
    s.source_signed_value::DECIMAL(38, @PRICE_SCALE@) AS net_value
FROM profiled_source s
JOIN line_treatment t USING (source_sheet, source_row)
WHERE t.primary_reason IS NULL;

CREATE TABLE invoice_summary AS
SELECT invoice_key, min(invoice_id) AS invoice_id, min(invoice_timestamp) AS invoice_timestamp,
    min(week_start) AS week_start, min(transaction_class) AS transaction_class,
    coalesce(min(country) FILTER (WHERE NOT country_unknown), 'Unknown') AS country,
    bool_and(country_unknown) AS country_unknown, count(*) AS line_count,
    sum(gross_sales) AS gross_sales, sum(cancellation_value) AS cancellation_value,
    sum(net_value) AS net_value
FROM transaction_lines
GROUP BY invoice_key;

CREATE TABLE weekly_metrics AS
WITH bounds AS (
    SELECT min(invoice_timestamp)::DATE AS first_day, max(invoice_timestamp)::DATE AS last_day
    FROM source_rows
), spine AS (
    SELECT unnest(generate_series(date_trunc('week', first_day),
        date_trunc('week', last_day), INTERVAL 7 DAY))::DATE AS week_start, first_day, last_day
    FROM bounds
), activity AS (
    SELECT date_trunc('week', invoice_timestamp)::DATE AS week_start,
        count(*) AS source_dated_row_count, count(DISTINCT invoice_timestamp::DATE) AS observed_day_count
    FROM source_rows
    WHERE invoice_timestamp IS NOT NULL
    GROUP BY 1
), weekly AS (
    SELECT week_start, sum(line_count)::BIGINT AS line_count, count(*) AS invoice_count,
        count(*) FILTER (WHERE transaction_class = 'sale') AS sale_invoice_count,
        count(*) FILTER (WHERE transaction_class = 'cancellation') AS cancellation_invoice_count,
        sum(gross_sales) AS gross_sales, sum(cancellation_value) AS cancellation_value,
        sum(net_value) AS net_value
    FROM invoice_summary GROUP BY week_start
)
SELECT week_start, week_start + 6 AS week_end,
    week_start = date_trunc('week', first_day) OR week_start = date_trunc('week', last_day)
        AS is_partial_boundary_week,
    coalesce(a.observed_day_count, 0) < 7 AS possible_coverage_gap,
    coalesce(a.source_dated_row_count, 0) AS source_dated_row_count,
    coalesce(a.observed_day_count, 0) AS observed_day_count,
    coalesce(w.line_count, 0) AS line_count, coalesce(w.invoice_count, 0) AS invoice_count,
    coalesce(w.sale_invoice_count, 0) AS sale_invoice_count,
    coalesce(w.cancellation_invoice_count, 0) AS cancellation_invoice_count,
    coalesce(w.gross_sales, 0) AS gross_sales, coalesce(w.cancellation_value, 0) AS cancellation_value,
    coalesce(w.net_value, 0) AS net_value
FROM spine
LEFT JOIN activity a USING (week_start)
LEFT JOIN weekly w USING (week_start);
