-- Gross shares over the entire audited period, including marked boundary and possible-gap weeks.
CREATE OR REPLACE VIEW eda_concentration AS
WITH totals AS (
    SELECT dimension, dimension_key, is_unknown, sum(gross_sales) AS gross_sales
    FROM weekly_dimension_values GROUP BY 1, 2, 3
), coverage AS (
    SELECT min(week_start) AS period_start, max(week_end) AS period_end,
        count(*) FILTER (WHERE is_partial_boundary_week) AS partial_week_count,
        count(*) FILTER (WHERE possible_coverage_gap) AS possible_gap_week_count
    FROM weekly_metrics
)
SELECT t.*, c.*,
    gross_sales::DOUBLE / nullif(sum(gross_sales) OVER (PARTITION BY dimension), 0) AS gross_share,
    row_number() OVER (PARTITION BY dimension ORDER BY gross_sales DESC, dimension_key, is_unknown) AS gross_rank
FROM totals t CROSS JOIN coverage c;

CREATE OR REPLACE VIEW eda_line_distribution AS
SELECT transaction_class, count(*) AS line_count,
    quantile_disc(abs(signed_quantity), [0.5, 0.95, 0.99]) AS absolute_quantity_quantiles,
    quantile_disc(unit_price, [0.5, 0.95, 0.99]) AS unit_price_gbp_quantiles,
    quantile_disc(abs(net_value), [0.5, 0.95, 0.99]) AS absolute_line_gbp_quantiles,
    max(abs(signed_quantity)) AS max_absolute_quantity,
    max(unit_price) AS max_unit_price_gbp, max(abs(net_value)) AS max_absolute_line_gbp
FROM transaction_lines GROUP BY transaction_class;

CREATE OR REPLACE VIEW eda_line_extremes AS
WITH ranked AS (
    SELECT l.line_key, l.source_sheet, l.source_row, l.invoice_key, l.week_start, l.transaction_class,
        l.stock_code, l.country, l.signed_quantity, l.unit_price, l.net_value,
        w.is_partial_boundary_week, w.possible_coverage_gap,
        row_number() OVER (ORDER BY abs(l.signed_quantity) DESC, l.line_key) AS quantity_rank,
        row_number() OVER (ORDER BY l.unit_price DESC, l.line_key) AS unit_price_rank,
        row_number() OVER (ORDER BY abs(l.net_value) DESC, l.line_key) AS absolute_value_rank
    FROM transaction_lines l JOIN weekly_metrics w USING (week_start)
)
SELECT * FROM ranked WHERE least(quantity_rank, unit_price_rank, absolute_value_rank) <= 5;

-- Illustrative observation. Keep it separate from the eligible Phase 3 comparison set.
CREATE OR REPLACE VIEW eda_observed_decline AS
SELECT week_start, prior_week_start, comparison_eligible, comparison_reason,
    coverage_reason, prior_coverage_reason, observed_day_count, prior_observed_day_count,
    current_gross_sales, prior_gross_sales, current_cancellation_value, prior_cancellation_value,
    current_net_value, prior_net_value,
    current_gross_sales - prior_gross_sales AS observed_delta_gross,
    prior_cancellation_value - current_cancellation_value AS observed_cancellation_effect,
    current_net_value - prior_net_value AS observed_delta_net
FROM weekly_bridge
WHERE NOT is_partial_boundary_week AND NOT prior_is_partial_boundary_week
    AND observed_day_count = prior_observed_day_count AND observed_day_count > 0
    AND current_net_value < prior_net_value
ORDER BY comparison_eligible DESC, week_start
LIMIT 1;
