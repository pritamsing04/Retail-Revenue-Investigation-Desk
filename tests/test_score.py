import csv
import json
from datetime import date, datetime, time, timedelta
from decimal import Decimal

import duckdb
import pytest
from openpyxl import Workbook

pytest.importorskip("sklearn")

from retail_desk.build import build
from retail_desk.investigate import investigate
from retail_desk.score import ARTIFACTS, score_database


START = date(2020, 1, 6)
HEADERS = ("Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country")


def write_workbook(path, complete=True):
    workbook = Workbook()
    lines = workbook.active
    lines.title = "Fixture"
    lines.append(HEADERS)
    weeks = range(-1, 11) if complete else range(3)
    for week in weeks:
        for index in range(28):
            day = index % (7 if complete and week in range(10) else 6)
            timestamp = datetime.combine(START + timedelta(weeks=week, days=day), time(12))
            key = f"{200000 + (week + 1) * 100 + index:06d}"
            price = 2 if week in (7, 9) else 1
            quantity = 1 + index % 4
            lines.append((key, "00101", "Fixture item", quantity, timestamp, price, "00001", "UK"))
        lines.append((f"C{210000 + week:06d}", "00101", "Fixture credit", -1,
                      timestamp, 1, "00001", "UK"))
    workbook.save(path)


def prepare(tmp_path, complete=True):
    path = tmp_path / "fixture.xlsx"
    write_workbook(path, complete=complete)
    database = tmp_path / "fixture.duckdb"
    build(path, database, tmp_path / "audit")
    investigate(database, tmp_path / "analysis")
    return database


def read_json(directory, name):
    return json.loads((directory / name).read_text(encoding="utf-8"))


def test_chronology_simulation_watchlist_demo_and_rerun(tmp_path):
    database = prepare(tmp_path)
    output, second = tmp_path / "model", tmp_path / "rebuild"
    with duckdb.connect(str(database), read_only=True) as db:
        originals = db.execute("SELECT * FROM transaction_lines ORDER BY line_key").fetchall()
        invoices = db.execute("SELECT * FROM invoice_summary ORDER BY invoice_key").fetchall()
    manifest, demo = score_database(database, output)
    score_database(database, second)

    assert all((output / name).read_bytes() == (second / name).read_bytes() for name in ARTIFACTS)
    assert manifest["eligible_complete_weeks"] == 10
    assert manifest["training_cutoff_week_start"] == START + timedelta(weeks=6)
    assert max(manifest["train_weeks"]) < min(manifest["evaluation_weeks"])
    assert manifest["invoice_counts"] == {"train": 203, "evaluation": 87, "excluded": 58}
    assert manifest["rule_thresholds"]["max_unit_price"] == 1.0

    simulation = read_json(output, "simulation_manifest.json")
    assert {kind: info["injected"] for kind, info in simulation["types"].items()} == {
        "unit_price_spike": 5, "quantity_spike": 5, "repeated_line_burst": 5,
    }
    donor_keys, injected_keys = set(), set()
    for case in simulation["cases"]:
        donor_keys.add(case["donor_key"])
        injected_keys.add(case["benchmark_key"])
        before, after = case["before_features"], case["after_features"]
        multiplier = {"unit_price_spike": 100, "quantity_spike": 50, "repeated_line_burst": 31}[case["type"]]
        assert Decimal(after["total_absolute_value"]) == Decimal(before["total_absolute_value"]) * multiplier
        if case["type"] == "unit_price_spike":
            assert Decimal(after["max_unit_price"]) == Decimal(before["max_unit_price"]) * 100
            assert before["total_absolute_quantity"] == after["total_absolute_quantity"]
        elif case["type"] == "quantity_spike":
            assert after["max_absolute_line_quantity"] == before["max_absolute_line_quantity"] * 50
            assert Decimal(before["max_unit_price"]) == Decimal(after["max_unit_price"])
        else:
            assert after["line_count"] == before["line_count"] + 30
            assert after["distinct_stock_codes"] == before["distinct_stock_codes"]
            assert Decimal(before["max_absolute_line_value"]) == Decimal(after["max_absolute_line_value"])
        assert Decimal(case["after_line"]["net_value"]) == (
            case["after_line"]["signed_quantity"] * Decimal(case["after_line"]["unit_price"])
        )
    assert len(donor_keys) == len(injected_keys) == 15

    with (output / "simulated_scores.csv").open(newline="", encoding="utf-8") as file:
        simulated_rows = list(csv.DictReader(file))
    simulated_keys = {row["invoice_key"] for row in simulated_rows}
    assert len(simulated_keys) == len(simulated_rows) == 87
    comparison = read_json(output, "method_comparison.json")
    assert comparison["simulated"] is True
    for method, stats in comparison["methods"].items():
        evaluated = sorted(simulated_rows, key=lambda row: int(row[f"{method}_rank"]))
        assert [int(row[f"{method}_rank"]) for row in evaluated] == list(range(1, 88))
        expected_hits = [row["invoice_key"] for row in evaluated[:20] if row["invoice_key"] in injected_keys]
        assert expected_hits == stats["hit_keys"]
        assert stats["alert_count"] == 20
        assert stats["precision"] == len(expected_hits) / 20
        assert sum(item["detected"] for item in stats["by_type"].values()) == len(expected_hits)

    assert demo["candidate_count"] == 1
    assert demo["selected"]["week_start"] == START + timedelta(weeks=8)
    assert demo["selected"]["delta_net"] == -70
    key = demo["selected"]["drill_through_invoice_key"]
    with duckdb.connect(str(database), read_only=True) as db:
        assert db.execute("SELECT * FROM transaction_lines ORDER BY line_key").fetchall() == originals
        assert db.execute("SELECT * FROM invoice_summary ORDER BY invoice_key").fetchall() == invoices
        scored = db.execute("SELECT invoice_key, week_start FROM invoice_scores").fetchall()
        original_keys = {row[0] for row in scored}
        assert all(row[1] > manifest["training_cutoff_week_start"] for row in scored)
        assert simulated_keys == (original_keys - donor_keys) | injected_keys
        assert db.execute("""
            SELECT count(*), min(week_isolation_forest_rank), max(week_isolation_forest_rank)
            FROM invoice_watchlist GROUP BY week_start ORDER BY week_start
        """).fetchall() == [(20, 1, 20)] * 3
        assert db.execute("""
            SELECT w.invoice_key, t.source_sheet, t.source_row
            FROM invoice_watchlist w
            JOIN invoice_summary i USING (invoice_key, week_start)
            JOIN transaction_lines t USING (invoice_key, week_start)
            WHERE w.invoice_key = ? AND w.week_isolation_forest_rank = 1
        """, [key]).fetchone()[:2] == (key, "Fixture")
    assert key in (output / "invoice_watchlist.csv").read_text(encoding="utf-8")


def test_no_complete_weeks_publishes_blocker_and_empty_watchlist(tmp_path):
    database = prepare(tmp_path, complete=False)
    output = tmp_path / "model"
    manifest, demo = score_database(database, output)
    assert manifest["blocker"] == "no_complete_weeks"
    assert manifest["invoice_counts"] == {"train": 0, "evaluation": 0, "excluded": 87}
    assert demo["candidate_count"] == 0
    assert demo["blocker"] == "no_phase_2_eligible_comparisons"
    assert read_json(output, "method_comparison.json")["methods"]["rules"]["precision"] is None
    with duckdb.connect(str(database), read_only=True) as db:
        assert db.execute("SELECT count(*) FROM invoice_watchlist").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM invoice_summary").fetchone() == (87,)


def test_donor_shortfall_is_explicit(tmp_path):
    database = prepare(tmp_path)
    with duckdb.connect(str(database)) as db:
        db.execute("""
            UPDATE transaction_lines SET unit_price = 500, net_value = signed_quantity * 500,
                gross_sales = signed_quantity * 500
            WHERE week_start > ? AND transaction_class = 'sale'
        """, [START + timedelta(weeks=6)])
    output = tmp_path / "shortfall"
    score_database(database, output)
    simulation = read_json(output, "simulation_manifest.json")
    assert not simulation["cases"]
    assert simulation["simulated_pool_count"] == simulation["original_evaluation_count"] == 87
    assert all(row["shortfall"] == 5 for row in simulation["types"].values())
