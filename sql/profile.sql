CREATE VIEW profiled_source AS
SELECT *,
    upper(regexp_extract(invoice_id, '^[A-Za-z]+')) AS invoice_prefix,
    CASE WHEN regexp_full_match(invoice_id, '[0-9]{6}') THEN 'sale'
         WHEN regexp_full_match(invoice_id, 'C[0-9]{6}') THEN 'cancellation'
    END AS transaction_class,
    CAST(date_trunc('week', invoice_timestamp) AS DATE) AS week_start,
    count(*) OVER (PARTITION BY raw_values) AS duplicate_group_size
FROM source_rows;

CREATE TABLE invoice_id_profile AS
SELECT invoice_id, count(*) AS source_lines, count(DISTINCT source_sheet) AS sheets,
    count(DISTINCT invoice_timestamp) AS timestamps, count(DISTINCT week_start) AS weeks,
    count(DISTINCT coalesce(country, '')) AS countries,
    count(DISTINCT transaction_class) AS classes,
    min(invoice_timestamp) AS first_timestamp, max(invoice_timestamp) AS last_timestamp,
    list(DISTINCT source_sheet ORDER BY source_sheet) AS source_sheets
FROM profiled_source
WHERE invoice_id IS NOT NULL
GROUP BY invoice_id;
