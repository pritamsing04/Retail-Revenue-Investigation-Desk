WITH product AS (
    SELECT week_start, sum(current_net) AS current_net, sum(prior_net) AS prior_net, sum(delta_net) AS delta_net
    FROM product_contributions GROUP BY week_start
), country AS (
    SELECT week_start, sum(current_net) AS current_net, sum(prior_net) AS prior_net, sum(delta_net) AS delta_net
    FROM country_contributions GROUP BY week_start
)
SELECT 'bridge_arithmetic' AS check_name, count(*) AS failures FROM weekly_bridge
WHERE comparison_eligible AND (
    delta_net IS DISTINCT FROM delta_gross + cancellation_effect
    OR cancellation_effect IS DISTINCT FROM -delta_cancellation
    OR delta_net IS DISTINCT FROM current_net_value - prior_net_value
    OR delta_gross IS DISTINCT FROM current_gross_sales - prior_gross_sales
    OR delta_cancellation IS DISTINCT FROM current_cancellation_value - prior_cancellation_value
)
UNION ALL
SELECT 'unavailable_bridge', count(*) FROM weekly_bridge
WHERE NOT comparison_eligible AND (
    delta_net IS NOT NULL OR delta_gross IS NOT NULL OR delta_cancellation IS NOT NULL
    OR cancellation_effect IS NOT NULL OR net_change_pct IS NOT NULL
)
UNION ALL
SELECT 'product_reconciliation', count(*) FROM weekly_bridge b FULL JOIN product p USING (week_start)
WHERE (b.comparison_eligible AND (
    coalesce(p.current_net, 0) IS DISTINCT FROM b.current_net_value
    OR coalesce(p.prior_net, 0) IS DISTINCT FROM b.prior_net_value
    OR coalesce(p.delta_net, 0) IS DISTINCT FROM b.delta_net
)) OR (NOT coalesce(b.comparison_eligible, false) AND p.week_start IS NOT NULL)
UNION ALL
SELECT 'country_reconciliation', count(*) FROM weekly_bridge b FULL JOIN country c USING (week_start)
WHERE (b.comparison_eligible AND (
    coalesce(c.current_net, 0) IS DISTINCT FROM b.current_net_value
    OR coalesce(c.prior_net, 0) IS DISTINCT FROM b.prior_net_value
    OR coalesce(c.delta_net, 0) IS DISTINCT FROM b.delta_net
)) OR (NOT coalesce(b.comparison_eligible, false) AND c.week_start IS NOT NULL)
UNION ALL
SELECT 'phase_1_invoice_counts', count(*) FROM weekly_investigation i JOIN weekly_metrics w USING (week_start)
WHERE (i.invoice_count, i.sale_invoice_count, i.cancellation_invoice_count)
    IS DISTINCT FROM (w.invoice_count, w.sale_invoice_count, w.cancellation_invoice_count)
ORDER BY check_name;
