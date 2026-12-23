# Retail revenue investigation · 2020-03-02

**Fixture mode · Offline response adapter**

Week pair 2020-02-24 → 2020-03-02. Packet `sha256:e5aa06fd6762a57a8004125dc1c38ee4ec7534b22f8583a662f9589f6e569105`.
GBP display is rounded to pennies. Evidence and response retain the exact integer units.

## KPI change

- Recorded current gross sales £70.00 [`weekly_bridge/2020-03-02/current_gross_sales`]
- Recorded current cancellation value £1.00 [`weekly_bridge/2020-03-02/current_cancellation_value`]
- Recorded current net £69.00 [`weekly_bridge/2020-03-02/current_net_value`]
- Recorded prior gross sales £140.00 [`weekly_bridge/2020-03-02/prior_gross_sales`]
- Recorded prior cancellation value £1.00 [`weekly_bridge/2020-03-02/prior_cancellation_value`]
- Recorded prior net £139.00 [`weekly_bridge/2020-03-02/prior_net_value`]
- Net change -£70.00 [`weekly_bridge/2020-03-02/delta_net`]
- Net change percentage -50.36% [`weekly_bridge/2020-03-02/net_change_basis_points`]

## Bridge

- Gross change -£70.00 [`weekly_bridge/2020-03-02/delta_gross`]
- Cancellation value was unchanged, with zero effect on weekly net change. [`weekly_bridge/2020-03-02/delta_cancellation`] [`weekly_bridge/2020-03-02/cancellation_effect`]

## Main contributors

- Product 00101, decrease rank 1 -£70.00 [`product_contributions/2020-03-02/0/00101`]
- Country UK, decrease rank 1 -£70.00 [`country_contributions/2020-03-02/0/UK`]

Product and country rank the observed changes independently. These rankings describe where value moved.

## Cancellation baseline

Unassessed because the target week has fewer than 100 invoices. Historical window 2020-01-06 to 2020-02-24 [`cancellation_baseline/2020-03-02/status`].

- Target invoice count 29 [`cancellation_baseline/2020-03-02/invoice_count`]
- Cancellation invoice count 1 [`cancellation_baseline/2020-03-02/cancellation_invoice_count`]
- Qualifying historical weeks 0 [`cancellation_baseline/2020-03-02/eligible_baseline_count`]
- Observed cancellation invoice rate 3.45% [`cancellation_baseline/2020-03-02/observed_rate_basis_points`]

## Invoice review leads

- Review lead rank 1, invoice ID C210008, Power BI key C210008, net -£1.00 [`invoice_watchlist/2020-03-02/C210008`].
- Review lead rank 2, invoice ID 200903, Power BI key 200903, net £4.00 [`invoice_watchlist/2020-03-02/200903`].
- Review lead rank 3, invoice ID 200907, Power BI key 200907, net £4.00 [`invoice_watchlist/2020-03-02/200907`].

## Evidence gaps

- `baseline_unassessed` The cancellation rate was unassessed under the fixed baseline rule.

## Provenance

- [`weekly_bridge/2020-03-02/comparison_eligible`] `weekly_bridge.comparison_eligible` keyed by week_start=2020-03-02.
- [`weekly_bridge/2020-03-02/current_gross_sales`] `weekly_bridge.current_gross_sales` keyed by week_start=2020-03-02.
- [`weekly_bridge/2020-03-02/current_cancellation_value`] `weekly_bridge.current_cancellation_value` keyed by week_start=2020-03-02.
- [`weekly_bridge/2020-03-02/current_net_value`] `weekly_bridge.current_net_value` keyed by week_start=2020-03-02.
- [`weekly_bridge/2020-03-02/prior_gross_sales`] `weekly_bridge.prior_gross_sales` keyed by week_start=2020-03-02.
- [`weekly_bridge/2020-03-02/prior_cancellation_value`] `weekly_bridge.prior_cancellation_value` keyed by week_start=2020-03-02.
- [`weekly_bridge/2020-03-02/prior_net_value`] `weekly_bridge.prior_net_value` keyed by week_start=2020-03-02.
- [`weekly_bridge/2020-03-02/delta_net`] `weekly_bridge.delta_net` keyed by week_start=2020-03-02.
- [`weekly_bridge/2020-03-02/delta_gross`] `weekly_bridge.delta_gross` keyed by week_start=2020-03-02.
- [`weekly_bridge/2020-03-02/delta_cancellation`] `weekly_bridge.delta_cancellation` keyed by week_start=2020-03-02.
- [`weekly_bridge/2020-03-02/cancellation_effect`] `weekly_bridge.cancellation_effect` keyed by week_start=2020-03-02.
- [`weekly_bridge/2020-03-02/net_change_basis_points`] `weekly_bridge.net_change_pct` keyed by week_start=2020-03-02.
- [`cancellation_baseline/2020-03-02/invoice_count`] `cancellation_baseline.invoice_count` keyed by week_start=2020-03-02.
- [`cancellation_baseline/2020-03-02/cancellation_invoice_count`] `cancellation_baseline.cancellation_invoice_count` keyed by week_start=2020-03-02.
- [`cancellation_baseline/2020-03-02/eligible_baseline_count`] `cancellation_baseline.eligible_baseline_count` keyed by week_start=2020-03-02.
- [`cancellation_baseline/2020-03-02/observed_rate_basis_points`] `cancellation_baseline.cancellation_invoice_rate` keyed by week_start=2020-03-02.
- [`product_contributions/2020-03-02/0/00101`] `product_contributions.delta_net` keyed by week_start=2020-03-02, stock_code=00101, stock_code_unknown=False.
- [`country_contributions/2020-03-02/0/UK`] `country_contributions.delta_net` keyed by week_start=2020-03-02, country=UK, country_unknown=False.
- [`invoice_watchlist/2020-03-02/C210008`] `invoice_watchlist.invoice_net` keyed by week_start=2020-03-02, invoice_key=C210008.
- [`invoice_watchlist/2020-03-02/200903`] `invoice_watchlist.invoice_net` keyed by week_start=2020-03-02, invoice_key=200903.
- [`invoice_watchlist/2020-03-02/200907`] `invoice_watchlist.invoice_net` keyed by week_start=2020-03-02, invoice_key=200907.
- [`cancellation_baseline/2020-03-02/status`] `cancellation_baseline.status` keyed by week_start=2020-03-02.
