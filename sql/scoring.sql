CREATE OR REPLACE MACRO invoice_feature_rows(relation_name) AS TABLE (
    SELECT invoice_key, min(week_start) AS week_start, min(transaction_class) AS transaction_class,
        count(*) AS line_count,
        count(DISTINCT (stock_code, stock_code_unknown)) AS distinct_stock_codes,
        sum(abs(signed_quantity::HUGEINT)) AS total_absolute_quantity,
        max(abs(signed_quantity::HUGEINT)) AS max_absolute_line_quantity,
        max(unit_price) AS max_unit_price,
        sum(abs(net_value)) AS total_absolute_value,
        max(abs(net_value)) AS max_absolute_line_value,
        bool_or(transaction_class = 'cancellation') AS is_cancellation
    FROM query_table(relation_name)
    GROUP BY invoice_key
);

CREATE OR REPLACE VIEW invoice_features AS
SELECT * FROM invoice_feature_rows('transaction_lines');

CREATE TABLE IF NOT EXISTS invoice_scores (
    invoice_key VARCHAR PRIMARY KEY,
    week_start DATE NOT NULL,
    rules_score DOUBLE NOT NULL,
    rule_driver VARCHAR NOT NULL,
    rules_rank BIGINT NOT NULL,
    isolation_forest_score DOUBLE NOT NULL,
    isolation_forest_rank BIGINT NOT NULL,
    week_isolation_forest_rank BIGINT NOT NULL,
    model_version VARCHAR NOT NULL,
    training_cutoff_week_start DATE NOT NULL
);

CREATE OR REPLACE VIEW invoice_watchlist AS
SELECT s.*, i.invoice_id, i.invoice_timestamp, i.transaction_class, i.country, i.country_unknown,
    i.line_count, i.gross_sales, i.cancellation_value, i.net_value AS invoice_net
FROM invoice_scores s
JOIN invoice_summary i USING (invoice_key, week_start)
WHERE s.week_isolation_forest_rank <= 20;
