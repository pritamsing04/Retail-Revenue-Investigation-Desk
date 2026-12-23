SELECT baseline_window_start, baseline_window_end, status, unassessed_reason,
    invoice_count, cancellation_invoice_count, eligible_baseline_count,
    round(cancellation_invoice_rate * 10000)::BIGINT AS observed_rate_basis_points,
    round(baseline_median * 10000)::BIGINT AS baseline_median_basis_points,
    round(baseline_mad * 10000)::BIGINT AS baseline_mad_basis_points,
    round(threshold * 10000)::BIGINT AS baseline_threshold_basis_points
FROM cancellation_baseline WHERE week_start = ? LIMIT 2;
