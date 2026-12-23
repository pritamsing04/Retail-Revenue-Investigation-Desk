from datetime import date, datetime
from decimal import Decimal

import duckdb
import pytest
from openpyxl import Workbook

from retail_desk.build import AUDIT_FILES, build


HEADERS = ("Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country")


@pytest.fixture
def workbook(tmp_path):
    path = tmp_path / "fixture.xlsx"
    book = Workbook()
    first = book.active
    first.title = "First"
    first.append(HEADERS)
    monday = datetime(2010, 1, 4, 10)
    row = (123, "00001", "Widget", 2, monday, "0.123456789012345678", None, "UK")
    first.append(row)
    first.append(row)
    first["A2"].number_format = first["A3"].number_format = "000000"
    first.append((123, "POST", "Postage", 1, monday, 1.25, "00099", "UK"))
    first["A4"].number_format = "000000"
    first.append(("c000124", None, "Credit", -1, monday, "0.001", None, None))
    first.append(("C000125", "00001", None, 1, monday, 0, None, "UK"))
    first.append(("A000126", "B", "Adjustment", -2, monday, "-1", None, "UK"))
    first.append(("000127", "00001", None, "-0.5", monday, "1.3", None, "UK"))
    first.append(("000128", "00001", None, "bad", monday, "oops", None, "UK"))
    first.append(("000129", "00001", None, 1, "bad date", 10, None, "UK"))
    first.append(("000130", "00001", None, 1, monday, 10, None, "UK"))
    first.append([])
    first.append(("12345", "00001", None, 1, monday, 1, None, "UK"))
    second = book.create_sheet("Second")
    second.append(("InvoiceNo", *HEADERS[1:5], "UnitPrice", "CustomerID", "Country"))
    second.append(("000130", "00001", None, 1, datetime(2010, 1, 19), 10, None, "US"))
    second.append(("000131", "00001", None, 3, datetime(2010, 1, 19), 2, None, "UK"))
    book.save(path)
    return path


def test_model_and_rebuild(workbook, tmp_path):
    db_path = tmp_path / "desk.duckdb"
    audit = tmp_path / "audit"
    first = build(workbook, db_path, audit)
    second = build(workbook, tmp_path / "rebuild.duckdb", tmp_path / "rebuild")
    assert first == second
    assert all((audit / name).read_bytes() == (tmp_path / "rebuild" / name).read_bytes()
               for name in AUDIT_FILES)
    assert first["source_controls"][-1]["source_rows"] == 13
    assert first["source_controls"][-1]["accepted_rows"] == 5
    assert first["source_controls"][-1]["unvalued_rows"] == 1
    assert first["source_controls"][-1]["excluded_signed_value"] == Decimal("32.35")
    with duckdb.connect(str(db_path), read_only=True) as db:
        weekly = db.execute("""
            SELECT week_start, is_partial_boundary_week, line_count, invoice_count, net_value
            FROM weekly_metrics ORDER BY week_start
        """).fetchall()
        assert weekly == [
            (date(2010, 1, 4), True, 4, 2, Decimal("1.742827156049382712")),
            (date(2010, 1, 11), False, 0, 0, Decimal(0)),
            (date(2010, 1, 18), True, 1, 1, Decimal(6)),
        ]
        assert db.execute("""
            SELECT invoice_key, stock_code, customer_id, apparent_duplicate
            FROM transaction_lines WHERE source_sheet = 'First' ORDER BY source_row
        """).fetchall() == [
            ("000123", "00001", None, True), ("000123", "00001", None, True),
            ("000123", "POST", "00099", False), ("C000124", "Unknown", None, False),
        ]
        assert db.execute("""
            SELECT primary_reason, issues FROM exclusion_ledger
            WHERE source_sheet = 'First' AND source_row = 6
        """).fetchone() == ("nonpositive_price", ["nonpositive_price", "positive_c_quantity"])
        assert db.execute("""
            SELECT raw_values->>'$.fields.invoice_id.value', raw_values->>'$.fields.invoice_id.type'
            FROM source_rows WHERE source_sheet = 'First' AND source_row = 2
        """).fetchone() == ("123", "n")
        assert db.execute("""
            SELECT count(*) FROM exclusion_ledger WHERE primary_reason = 'ambiguous_invoice_id'
        """).fetchone() == (2,)


def test_failed_build_keeps_existing_database(workbook, tmp_path):
    db_path, audit = tmp_path / "desk.duckdb", tmp_path / "audit"
    build(workbook, db_path, audit)
    original = db_path.read_bytes()
    book = Workbook()
    book.active.append(HEADERS)
    book.active.append(("000123", "X", None, 1, datetime(2010, 1, 1), "0.0000000000000000001", None, None))
    book.save(workbook)
    with pytest.raises(ValueError, match="unit price exceeds scale 18"):
        build(workbook, db_path, audit)
    assert db_path.read_bytes() == original


def test_exact_overlap_keeps_within_sheet_multiplicity(tmp_path):
    workbook = tmp_path / "overlap.xlsx"
    book = Workbook()
    earlier = book.active
    earlier.title = "Earlier"
    later = book.create_sheet("Later")
    for sheet in book.worksheets:
        sheet.append(HEADERS)
    monday = datetime(2010, 1, 4)
    first = ("000001", "00001", "Widget", 1, monday, 1, None, "UK")
    second = ("000002", "00002", "Widget", 1, monday, 2, None, "UK")
    earlier.append(("000003", *first[1:]))
    for row in (first, first, second):
        earlier.append(row)
    for row in (second, first, first):
        later.append(row)
    later.append(("000004", *second[1:]))
    book.save(workbook)

    db_path = tmp_path / "overlap.duckdb"
    summary = build(workbook, db_path, tmp_path / "audit")
    assert summary["source_controls"][-1]["accepted_rows"] == 5
    assert [row["primary_reason"] for row in summary["primary_reasons"]] == ["cross_sheet_overlap_copy"]
    with duckdb.connect(str(db_path), read_only=True) as db:
        assert db.execute("""
            SELECT source_row, retained_source_sheet, retained_source_row FROM exclusion_ledger ORDER BY source_row
        """).fetchall() == [(2, "Earlier", 5), (3, "Earlier", 3), (4, "Earlier", 4)]
        assert db.execute("SELECT line_count FROM invoice_summary WHERE invoice_key = '000001'").fetchone() == (2,)
