import csv
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import duckdb
from openpyxl import Workbook

from retail_desk.build import SQL_DIR, build
from retail_desk.export_powerbi import FILES, MONEY_SCALE, export_powerbi
from retail_desk.investigate import investigate


def fixture_database(tmp_path, boundary_price="0.01"):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Fixture"
    sheet.append(("Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country"))
    start = datetime(2020, 1, 6, 10)
    for week, price in enumerate((boundary_price, "0.02", "0.03", "0.012345678901234567", "0.01")):
        for day in range(7 if week in (1, 2, 3) else 1):
            row = (f"{week * 10 + day + 1:06}", "00042", 'Widget, "blue"\nsecond line', 1,
                   start + timedelta(weeks=week, days=day), price, None, None)
            sheet.append(row)
            if week == 3 and day == 0:
                sheet.append(row)
    workbook.save(tmp_path / "fixture.xlsx")
    database = tmp_path / "fixture.duckdb"
    build(tmp_path / "fixture.xlsx", database, tmp_path / "audit")
    investigate(database, tmp_path / "analysis")
    with duckdb.connect(str(database)) as db:
        db.execute((SQL_DIR / "scoring.sql").read_text(encoding="utf-8"))
        db.execute("""
            INSERT INTO invoice_scores VALUES ('000031', '2020-01-27', 2.0, 'line_count',
                1, 0.7, 1, 1, 'test-fixture', '2020-01-20')
        """)
    demo = tmp_path / "demo_selection.json"
    demo.write_text(json.dumps({
        "status": "selected", "selected": {
            "week_start": "2020-01-27", "prior_week_start": "2020-01-20",
            "drill_through_invoice_key": "000031",
        }
    }), encoding="utf-8")
    return database, demo


def test_powerbi_export_reconciles_and_preserves_exact_csv(tmp_path):
    database, demo = fixture_database(tmp_path)
    out, rebuilt = tmp_path / "export", tmp_path / "rebuild"
    manifest = export_powerbi(database, out, demo)
    export_powerbi(database, rebuilt, demo)
    assert all((out / name).read_bytes() == (rebuilt / name).read_bytes() for name in FILES)
    assert manifest["desktop_import_ready"] is True
    assert manifest["tables"]["Week"]["row_count"] == 5
    assert manifest["tables"]["Invoice"]["row_count"] == 23
    assert manifest["tables"]["Line"]["row_count"] == 24
    assert manifest["money_scale"] == str(MONEY_SCALE)
    assert manifest["disconnected"] == ["BridgeStep", "Settings"]
    assert {(r["from_table"], r["from_column"], r["to_table"], r["to_column"])
            for r in manifest["relationships"]} == {
                ("Week", "WeekStart", "Invoice", "WeekStart"),
                ("Invoice", "InvoiceKey", "Line", "InvoiceKey"),
                ("Week", "WeekStart", "ProductChange", "WeekStart"),
                ("Week", "WeekStart", "CountryChange", "WeekStart"),
            }
    dax = (Path(__file__).resolve().parent.parent / "powerbi" / "measures.dax").read_text(encoding="utf-8")
    fields = {name: {column["name"] for column in table["columns"]}
              for name, table in manifest["tables"].items()}
    for quoted, unquoted, column in re.findall(r"(?:'([^']+)'|\b([A-Za-z]\w*))\[([A-Za-z]\w*)\]", dax):
        assert column in fields[quoted or unquoted]
    with (out / "Invoice.csv").open(newline="", encoding="utf-8") as stream:
        invoices = {row["InvoiceKey"]: row for row in csv.DictReader(stream)}
    assert invoices["000031"]["InvoiceID"] == "000031"
    assert invoices["000031"]["WatchlistRank"] == "1"
    assert invoices["000001"]["WatchlistRank"] == invoices["000001"]["RulesScore"] == ""
    with (out / "Line.csv").open(newline="", encoding="utf-8") as stream:
        lines = [row for row in csv.DictReader(stream) if row["InvoiceKey"] == "000031"]
    assert len({row["LineKey"] for row in lines}) == 2
    assert {row["UnitPriceUnits"] for row in lines} == {"12345678901234567"}
    assert {row["Description"] for row in lines} == {'Widget, "blue"\nsecond line'}
    sample = json.loads((out / "sql_expectations.json").read_text(encoding="utf-8"))
    assert sample["demo_week"]["drillthrough"]["line_totals"]["NetUnits"] == "24691357802469134"
    assert sample["demo_week"]["top_contributions"]["ProductChange"][0]["StockCode"] == "00042"
    assert sample["demo_week"]["top_contributions"]["CountryChange"][0]["CountryUnknown"] == 1
    assert sample["other_eligible_week"]["bridge_gbp"]["week_start"] == "2020-01-20"
    assert sample["unavailable_comparison"]["bridge_gbp"]["delta_net"] is None


def test_powerbi_blocks_filter_subtotals_even_when_rows_fit(tmp_path):
    database, demo = fixture_database(tmp_path, boundary_price="9")
    manifest = export_powerbi(database, tmp_path / "export", demo)
    assert manifest["desktop_import_ready"] is False
    assert "Invoice.NetUnits" in manifest["desktop_import_blocked_columns"]
    stats = next(c["whole_number_check"] for c in manifest["tables"]["Invoice"]["columns"]
                 if c["name"] == "NetUnits")
    assert stats["rows_outside_range"] == 0
    assert stats["safe_subtotals"] is False
