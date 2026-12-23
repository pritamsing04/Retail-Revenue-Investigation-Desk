CREATE OR REPLACE VIEW weekly_investigation AS
WITH invoices AS (
    SELECT week_start,
        count(DISTINCT invoice_key) FILTER (WHERE transaction_class = 'sale') AS sale_invoice_count,
        count(DISTINCT invoice_key) FILTER (WHERE transaction_class = 'cancellation') AS cancellation_invoice_count
    FROM invoice_summary GROUP BY week_start
), weekly AS (
    SELECT w.* EXCLUDE (invoice_count, sale_invoice_count, cancellation_invoice_count),
        coalesce(i.sale_invoice_count, 0) AS sale_invoice_count,
        coalesce(i.cancellation_invoice_count, 0) AS cancellation_invoice_count,
        NOT (w.is_partial_boundary_week OR w.possible_coverage_gap) AS coverage_eligible,
        CASE WHEN w.is_partial_boundary_week AND w.possible_coverage_gap THEN 'partial_boundary_and_possible_gap'
             WHEN w.is_partial_boundary_week THEN 'partial_boundary'
             WHEN w.possible_coverage_gap THEN 'possible_coverage_gap'
             ELSE 'eligible' END AS coverage_reason
    FROM weekly_metrics w LEFT JOIN invoices i USING (week_start)
)
SELECT *,
    sale_invoice_count + cancellation_invoice_count AS invoice_count,
    cancellation_invoice_count::DOUBLE / nullif(sale_invoice_count + cancellation_invoice_count, 0)
        AS cancellation_invoice_rate
FROM weekly;

CREATE OR REPLACE VIEW weekly_bridge AS
WITH pairs AS (
    SELECT c.week_start, c.week_end, c.week_start - 7 AS prior_week_start, p.week_end AS prior_week_end,
        p.week_start IS NOT NULL AS prior_week_present,
        c.is_partial_boundary_week, p.is_partial_boundary_week AS prior_is_partial_boundary_week,
        c.possible_coverage_gap, p.possible_coverage_gap AS prior_possible_coverage_gap,
        c.observed_day_count, p.observed_day_count AS prior_observed_day_count,
        c.coverage_eligible, p.coverage_eligible AS prior_coverage_eligible,
        c.coverage_reason, coalesce(p.coverage_reason, 'missing_week') AS prior_coverage_reason,
        c.coverage_eligible AND coalesce(p.coverage_eligible, false) AS comparison_eligible,
        CASE WHEN p.week_start IS NULL THEN 'missing_prior_week'
             WHEN NOT c.coverage_eligible AND NOT p.coverage_eligible THEN 'both_weeks_ineligible'
             WHEN NOT c.coverage_eligible THEN 'current_week_ineligible'
             WHEN NOT p.coverage_eligible THEN 'prior_week_ineligible'
             ELSE 'eligible' END AS comparison_reason,
        c.gross_sales AS current_gross_sales, p.gross_sales AS prior_gross_sales,
        c.cancellation_value AS current_cancellation_value, p.cancellation_value AS prior_cancellation_value,
        c.net_value AS current_net_value, p.net_value AS prior_net_value
    FROM weekly_investigation c
    LEFT JOIN weekly_investigation p ON p.week_start = c.week_start - 7
)
SELECT *,
    CASE WHEN comparison_eligible THEN current_gross_sales - prior_gross_sales END AS delta_gross,
    CASE WHEN comparison_eligible THEN current_cancellation_value - prior_cancellation_value END AS delta_cancellation,
    CASE WHEN comparison_eligible THEN prior_cancellation_value - current_cancellation_value END AS cancellation_effect,
    CASE WHEN comparison_eligible THEN current_net_value - prior_net_value END AS delta_net,
    CASE WHEN comparison_eligible AND prior_net_value > 0
        THEN (current_net_value - prior_net_value)::DOUBLE / prior_net_value * 100 END AS net_change_pct
FROM pairs;

CREATE OR REPLACE VIEW weekly_dimension_values AS
SELECT l.week_start, d.dimension, d.dimension_key, d.is_unknown,
    sum(l.gross_sales) AS gross_sales, sum(l.net_value) AS net_value
FROM transaction_lines l
CROSS JOIN LATERAL (VALUES
    ('product', l.stock_code, l.stock_code_unknown),
    ('country', l.country, l.country_unknown)
) d(dimension, dimension_key, is_unknown)
GROUP BY ALL;

CREATE OR REPLACE VIEW dimension_contributions AS
WITH changes AS (
    SELECT b.week_start, b.prior_week_start, d.dimension, d.dimension_key, d.is_unknown,
        count(*) FILTER (WHERE d.week_start = b.week_start) > 0 AS present_current,
        count(*) FILTER (WHERE d.week_start = b.prior_week_start) > 0 AS present_prior,
        coalesce(sum(d.net_value) FILTER (WHERE d.week_start = b.week_start), 0) AS current_net,
        coalesce(sum(d.net_value) FILTER (WHERE d.week_start = b.prior_week_start), 0) AS prior_net,
        current_net - prior_net AS delta_net
    FROM weekly_bridge b
    JOIN weekly_dimension_values d ON d.week_start IN (b.week_start, b.prior_week_start)
    WHERE b.comparison_eligible
    GROUP BY 1, 2, 3, 4, 5
)
SELECT *,
    CASE WHEN delta_net < 0 THEN row_number() OVER (
        PARTITION BY week_start, dimension ORDER BY delta_net, dimension_key, is_unknown
    ) END AS decrease_rank,
    CASE WHEN delta_net > 0 THEN row_number() OVER (
        PARTITION BY week_start, dimension ORDER BY delta_net DESC, dimension_key, is_unknown
    ) END AS increase_rank
FROM changes;

CREATE OR REPLACE VIEW product_contributions AS
SELECT week_start, prior_week_start, dimension_key AS stock_code, is_unknown AS stock_code_unknown,
    present_current, present_prior, current_net, prior_net, delta_net, decrease_rank, increase_rank
FROM dimension_contributions WHERE dimension = 'product';

CREATE OR REPLACE VIEW country_contributions AS
SELECT week_start, prior_week_start, dimension_key AS country, is_unknown AS country_unknown,
    present_current, present_prior, current_net, prior_net, delta_net, decrease_rank, increase_rank
FROM dimension_contributions WHERE dimension = 'country';

CREATE OR REPLACE VIEW cancellation_baseline AS
WITH history AS (
    SELECT c.week_start, h.week_start AS historical_week_start, h.cancellation_invoice_rate AS historical_rate
    FROM weekly_investigation c
    JOIN weekly_investigation h ON h.week_start BETWEEN c.week_start - 56 AND c.week_start - 7
        AND h.coverage_eligible AND h.invoice_count >= 100
), medians AS (
    SELECT week_start, count(*) AS eligible_baseline_count, median(historical_rate) AS baseline_median
    FROM history GROUP BY week_start
), deviations AS (
    SELECT h.week_start, median(abs(h.historical_rate - m.baseline_median)) AS baseline_mad
    FROM history h JOIN medians m USING (week_start) GROUP BY h.week_start
), classified AS (
    SELECT w.week_start, w.week_end, w.is_partial_boundary_week, w.possible_coverage_gap,
        w.coverage_eligible, w.coverage_reason, w.sale_invoice_count, w.cancellation_invoice_count,
        w.invoice_count, w.cancellation_invoice_rate,
        w.week_start - 56 AS baseline_window_start, w.week_start - 7 AS baseline_window_end,
        coalesce(m.eligible_baseline_count, 0) AS eligible_baseline_count,
        m.baseline_median, d.baseline_mad,
        CASE WHEN NOT w.coverage_eligible THEN 'target_ineligible_coverage'
             WHEN w.invoice_count < 100 THEN 'target_below_100_invoices'
             WHEN coalesce(m.eligible_baseline_count, 0) < 6 THEN 'insufficient_baseline_weeks'
             WHEN d.baseline_mad = 0 THEN 'zero_baseline_mad' END AS unassessed_reason
    FROM weekly_investigation w LEFT JOIN medians m USING (week_start)
    LEFT JOIN deviations d USING (week_start)
), screened AS (
    SELECT *, CASE WHEN unassessed_reason IS NULL
        THEN baseline_median + 3 * 1.4826 * baseline_mad END AS threshold
    FROM classified
)
SELECT *, CASE WHEN unassessed_reason IS NOT NULL THEN 'unassessed'
    WHEN cancellation_invoice_rate > threshold THEN 'flagged'
    ELSE 'within_threshold' END AS status
FROM screened;
