SELECT week_start, prior_week_start, prior_week_present, coverage_reason, prior_coverage_reason,
    comparison_reason, comparison_eligible,
    current_gross_sales, current_cancellation_value, current_net_value,
    prior_gross_sales, prior_cancellation_value, prior_net_value,
    delta_gross, delta_cancellation, cancellation_effect, delta_net,
    round(net_change_pct * 100)::BIGINT AS net_change_basis_points
FROM weekly_bridge WHERE week_start = ? LIMIT 2;
