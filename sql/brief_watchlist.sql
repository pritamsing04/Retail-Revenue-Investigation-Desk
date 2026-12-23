SELECT invoice_key, invoice_id, invoice_net, transaction_class, week_isolation_forest_rank AS rank
FROM invoice_watchlist WHERE week_start = ?
ORDER BY week_isolation_forest_rank, invoice_key LIMIT 3;
