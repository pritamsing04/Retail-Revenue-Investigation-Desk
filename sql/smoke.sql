SELECT week_start, week_end, is_partial_boundary_week, possible_coverage_gap,
       line_count, invoice_count, gross_sales, cancellation_value, net_value
FROM weekly_metrics
ORDER BY week_start;

SELECT l.line_key, l.source_sheet, l.source_row, l.invoice_id, l.invoice_key,
       l.stock_code, l.transaction_class, l.signed_quantity, l.unit_price,
       l.net_value AS line_net, i.line_count AS invoice_lines, i.net_value AS invoice_net,
       w.week_start, w.net_value AS week_net
FROM transaction_lines l
JOIN invoice_summary i USING (invoice_key)
JOIN weekly_metrics w ON i.week_start = w.week_start
ORDER BY l.source_sheet, l.source_row
LIMIT 1;
