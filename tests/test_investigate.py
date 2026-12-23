from datetime import date, timedelta
from decimal import Decimal

import duckdb
import pytest

from retail_desk.investigate import register_views, verify


START = date(2021, 1, 4)


def week(index):
    return START + timedelta(weeks=index)


@pytest.fixture
def db():
    with duckdb.connect() as connection:
        connection.execute("""
            CREATE TABLE week_input (week_start DATE, partial BOOLEAN, observed_days BIGINT);
            CREATE TABLE transaction_lines (
                line_key VARCHAR, source_sheet VARCHAR, source_row INTEGER, invoice_key VARCHAR,
                week_start DATE, transaction_class VARCHAR, stock_code VARCHAR, stock_code_unknown BOOLEAN,
                country VARCHAR, country_unknown BOOLEAN, signed_quantity BIGINT, unit_price DECIMAL(28,18),
                gross_sales DECIMAL(38,18), cancellation_value DECIMAL(38,18), net_value DECIMAL(38,18)
            );
            CREATE VIEW invoice_summary AS
                SELECT DISTINCT invoice_key, week_start, transaction_class FROM transaction_lines;
            CREATE VIEW weekly_metrics AS
                SELECT w.week_start, w.week_start + 6 AS week_end, partial AS is_partial_boundary_week,
                    observed_days < 7 AS possible_coverage_gap, observed_days AS observed_day_count,
                    count(l.line_key) AS source_dated_row_count, count(l.line_key) AS line_count,
                    count(DISTINCT invoice_key) AS invoice_count,
                    count(DISTINCT invoice_key) FILTER (WHERE transaction_class = 'sale') AS sale_invoice_count,
                    count(DISTINCT invoice_key) FILTER (WHERE transaction_class = 'cancellation')
                        AS cancellation_invoice_count,
                    coalesce(sum(gross_sales), 0) AS gross_sales,
                    coalesce(sum(cancellation_value), 0) AS cancellation_value,
                    coalesce(sum(net_value), 0) AS net_value
                FROM week_input w LEFT JOIN transaction_lines l USING (week_start) GROUP BY ALL;
        """)
        register_views(connection)
        yield connection


def add_line(db, index, row, stock, country, net, unknown=False, invoice=None):
    amount = Decimal(net)
    db.execute("""
        INSERT INTO transaction_lines VALUES (?, 'Fixture', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, [str(row), row, invoice or str(row), week(index), "sale" if amount > 0 else "cancellation",
          stock, unknown, country, unknown, 1 if amount > 0 else -1, abs(amount),
          max(amount, 0), max(-amount, 0), amount])


def test_bridge_and_dimension_presence_ranks_and_reconciliation(db):
    db.executemany("INSERT INTO week_input VALUES (?, ?, ?)", [
        (week(i), i == 6, 6 if i == 4 else 7) for i in (0, 1, 3, 4, 5, 6, 7, 8, 9)
    ])
    add_line(db, 0, 1, "OLD", "DE", "10.001")
    add_line(db, 0, 2, "Unknown", "Unknown", "3", unknown=True)
    add_line(db, 0, 3, "Unknown", "Unknown", "2")
    add_line(db, 1, 4, "Unknown", "Unknown", "3", unknown=True)
    add_line(db, 1, 5, "NEW", "FR", "4", invoice="order")
    add_line(db, 1, 6, "NEW2", "BE", "4", invoice="order")
    add_line(db, 1, 7, "NEW", "FR", "-1")
    add_line(db, 9, 8, "NEW", "FR", "1")

    assert db.execute("""
        SELECT prior_week_start, delta_gross, delta_cancellation, cancellation_effect, delta_net,
            current_net_value, prior_net_value
        FROM weekly_bridge WHERE week_start = ?
    """, [week(1)]).fetchone() == (
        week(0), Decimal("-4.001"), Decimal(1), Decimal(-1), Decimal("-5.001"),
        Decimal(10), Decimal("15.001"),
    )
    for view, key, flag in (
        ("product_contributions", "stock_code", "stock_code_unknown"),
        ("country_contributions", "country", "country_unknown"),
    ):
        rows = db.execute(f"""
            SELECT {key}, {flag}, present_current, present_prior, current_net, prior_net,
                delta_net, decrease_rank, increase_rank
            FROM {view} WHERE week_start = ?
            ORDER BY {key}, {flag}
        """, [week(1)]).fetchall()
        keys = {row[0]: row[2:] for row in rows if row[0] != "Unknown"}
        old, new, new2 = ("OLD", "NEW", "NEW2") if key == "stock_code" else ("DE", "FR", "BE")
        assert keys[old] == (False, True, 0, Decimal("10.001"), Decimal("-10.001"), 1, None)
        assert keys[new] == (True, False, 3, 0, 3, None, 2)
        assert keys[new2] == (True, False, 4, 0, 4, None, 1)
        assert [row[1:] for row in rows if row[0] == "Unknown"] == [
            (False, False, True, 0, 2, -2, 2, None), (True, True, True, 3, 3, 0, None, None),
        ]
    unavailable = db.execute("""
        SELECT week_start, comparison_reason, delta_net FROM weekly_bridge
        WHERE NOT comparison_eligible ORDER BY week_start
    """).fetchall()
    assert unavailable == [
        (week(0), "missing_prior_week", None), (week(3), "missing_prior_week", None),
        (week(4), "current_week_ineligible", None), (week(5), "prior_week_ineligible", None),
        (week(6), "current_week_ineligible", None), (week(7), "prior_week_ineligible", None),
    ]
    assert db.execute("""
        SELECT week_start, net_change_pct FROM weekly_bridge WHERE week_start IN (?, ?) ORDER BY 1
    """, [week(1), week(9)]).fetchall() == [(week(1), pytest.approx(-5.001 / 15.001 * 100)), (week(9), None)]
    assert db.execute("""
        SELECT sale_invoice_count, cancellation_invoice_count, cancellation_invoice_rate
        FROM weekly_investigation WHERE week_start = ?
    """, [week(1)]).fetchone() == (2, 1, pytest.approx(1 / 3))
    assert db.execute("SELECT cancellation_invoice_rate FROM weekly_investigation WHERE week_start = ?",
                      [week(3)]).fetchone() == (None,)
    assert all(failures == 0 for _, failures in verify(db))


def add_rate_week(db, index, total, cancellations, observed_days=7):
    db.execute("INSERT INTO week_input VALUES (?, false, ?)", [week(index), observed_days])
    db.execute("""
        INSERT INTO transaction_lines
        SELECT concat(?::VARCHAR, '_', i), 'Fixture', i::INTEGER, concat(?::VARCHAR, '_', i),
            ?::DATE, CASE WHEN i < ? THEN 'cancellation' ELSE 'sale' END, 'ITEM', false,
            'UK', false, CASE WHEN i < ? THEN -1 ELSE 1 END, 1,
            (i >= ?)::INT, (i < ?)::INT, CASE WHEN i < ? THEN -1 ELSE 1 END
        FROM range(?) r(i)
    """, [index, index, week(index), cancellations, cancellations, cancellations, cancellations, cancellations, total])


def test_screen_uses_previous_eight_calendar_weeks_only(db):
    for index, count in enumerate((90, 90, 10, 90, 11, 12, 49, 13, 14, 15, 35, 90)):
        add_rate_week(db, index, 99 if index == 6 else 100, count, 6 if index == 3 else 7)
    status = db.execute("""
        SELECT baseline_window_start, baseline_window_end, eligible_baseline_count, baseline_median,
            baseline_mad, threshold, status FROM cancellation_baseline WHERE week_start = ?
    """, [week(10)]).fetchone()
    assert status == (week(2), week(9), 6, pytest.approx(.125), pytest.approx(.015),
                      pytest.approx(.125 + 3 * 1.4826 * .015), "flagged")
    assert db.execute("""
        SELECT unassessed_reason FROM cancellation_baseline WHERE week_start IN (?, ?, ?) ORDER BY week_start
    """, [week(2), week(3), week(6)]).fetchall() == [
        ("insufficient_baseline_weeks",), ("target_ineligible_coverage",), ("target_below_100_invoices",),
    ]


def test_screen_marks_zero_mad_unassessed(db):
    for index in range(8):
        add_rate_week(db, index, 100, 20 if index == 7 else 10)
    assert db.execute("""
        SELECT eligible_baseline_count, baseline_median, baseline_mad, threshold, status, unassessed_reason
        FROM cancellation_baseline WHERE week_start = ?
    """, [week(7)]).fetchone() == (7, pytest.approx(.1), 0, None, "unassessed", "zero_baseline_mad")


def test_contribution_ties_use_key_order(db):
    db.executemany("INSERT INTO week_input VALUES (?, false, 7)", [(week(0),), (week(1),)])
    add_line(db, 0, 1, "B", "BE", "2")
    add_line(db, 0, 2, "A", "AT", "2")
    add_line(db, 1, 3, "D", "DE", "3")
    add_line(db, 1, 4, "C", "CY", "3")
    assert db.execute("""
        SELECT stock_code, decrease_rank, increase_rank FROM product_contributions ORDER BY stock_code
    """).fetchall() == [("A", 1, None), ("B", 2, None), ("C", None, 1), ("D", None, 2)]
