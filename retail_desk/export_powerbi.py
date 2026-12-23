"""Export and reconcile exact CSVs for the Power BI authoring package."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from .audit import records, write_json
from .build import PRICE_SCALE, SQL_DIR, export_csv


MONEY_SCALE = 10 ** PRICE_SCALE
# Microsoft documents reserved endpoints for the Power BI model's Int64 type.
WHOLE_MIN, WHOLE_MAX = -(2 ** 63) + 1, 2 ** 63 - 2
KEYS = {
    "Week": ("WeekStart",), "Invoice": ("InvoiceKey",), "Line": ("LineKey",),
    "ProductChange": ("WeekStart", "ProductKey"), "CountryChange": ("WeekStart", "CountryKey"),
    "BridgeStep": ("SortOrder",), "Settings": ("MoneyScale",),
}
RELATIONSHIPS = (
    ("Week", "WeekStart", "Invoice", "WeekStart"),
    ("Invoice", "InvoiceKey", "Line", "InvoiceKey"),
    ("Week", "WeekStart", "ProductChange", "WeekStart"),
    ("Week", "WeekStart", "CountryChange", "WeekStart"),
)
BI_TYPES = {
    "VARCHAR": "Text", "DATE": "Date", "TIMESTAMP": "Date/Time", "DOUBLE": "Decimal Number",
    "INTEGER": "Whole Number", "BIGINT": "Whole Number", "HUGEINT": "Whole Number",
}
SOURCE_MONEY = {
    "weekly_metrics": ("gross_sales", "cancellation_value", "net_value"),
    "weekly_bridge": ("current_net_value", "prior_net_value", "delta_net"),
    "invoice_summary": ("gross_sales", "cancellation_value", "net_value"),
    "transaction_lines": ("unit_price", "gross_sales", "cancellation_value", "net_value"),
    "product_contributions": ("current_net", "prior_net", "delta_net"),
    "country_contributions": ("current_net", "prior_net", "delta_net"),
}
FILES = (*(f"{table}.csv" for table in KEYS), "manifest.json", "sql_expectations.json")


def check_source_types(db):
    for relation, columns in SOURCE_MONEY.items():
        types = {row[0]: row[1] for row in db.execute(f"DESCRIBE {relation}").fetchall()}
        for name in columns:
            if not types[name].startswith("DECIMAL(") or not types[name].endswith(f",{PRICE_SCALE})"):
                raise ValueError(f"{relation}.{name} violates the Phase 1 money scale: {types[name]}")


def register_export_views(db):
    check_source_types(db)
    db.execute((SQL_DIR / "powerbi.sql").read_text(encoding="utf-8"))
    db.execute(f"CREATE TEMP VIEW pbi_Settings AS SELECT {MONEY_SCALE}::BIGINT AS MoneyScale")


def model_checks(db):
    results = records(db, (SQL_DIR / "powerbi_checks.sql").read_text(encoding="utf-8"))
    for table, keys in KEYS.items():
        key_tuple = ", ".join(keys)
        null_expression = " OR ".join(f"{key} IS NULL" for key in keys)
        failures = db.execute(f"""
            SELECT count(*) - count(DISTINCT ({key_tuple})) + count(*) FILTER (WHERE {null_expression})
            FROM pbi_{table}
        """).fetchone()[0]
        results.append({"check_name": f"{table}_key_unique_nonnull", "failures": failures})
    for parent, parent_key, child, child_key in RELATIONSHIPS:
        failures = db.execute(f"""
            SELECT count(*) FROM pbi_{child} c
            WHERE NOT EXISTS (SELECT 1 FROM pbi_{parent} p WHERE p.{parent_key} = c.{child_key})
        """).fetchone()[0]
        results.append({"check_name": f"{child}_{child_key}_to_{parent}_{parent_key}", "failures": failures})
    if any(row["failures"] for row in results):
        raise ValueError(f"Power BI export reconciliation failed: {results}")
    return results


def whole_number_stats(db, table, name, money):
    amounts = f'"{name}"'
    sums = f"""
        , coalesce(sum({amounts}) FILTER (WHERE {amounts} > 0), 0) AS positive_subtotal
        , coalesce(sum({amounts}) FILTER (WHERE {amounts} < 0), 0) AS negative_subtotal
        , coalesce(sum({amounts}), 0) AS exact_sum
    """ if money else ""
    result = records(db, f"""
        SELECT min({amounts}) AS min_units, max({amounts}) AS max_units,
            count(*) FILTER (WHERE {amounts} < {WHOLE_MIN} OR {amounts} > {WHOLE_MAX}) AS rows_outside_range
            {sums}
        FROM pbi_{table}
    """)[0]
    result["safe_subtotals"] = not money or name == "UnitPriceUnits" or (
        result["positive_subtotal"] <= WHOLE_MAX and result["negative_subtotal"] >= WHOLE_MIN
    )
    for key in ("min_units", "max_units", "positive_subtotal", "negative_subtotal", "exact_sum"):
        if key in result and result[key] is not None:
            result[key] = str(result[key])
    return result


def export_table(db, table, staged):
    raw_schema = db.execute(f"DESCRIBE pbi_{table}").fetchall()
    columns = []
    for name, sql_type, *_ in raw_schema:
        column = {"name": name, "duckdb_type": sql_type, "power_bi_type": BI_TYPES[sql_type]}
        if column["power_bi_type"] == "Whole Number":
            column["whole_number_check"] = whole_number_stats(db, table, name, name.endswith("Units"))
        columns.append(column)
    order = ", ".join(KEYS[table])
    path = staged / f"{table}.csv"
    export_csv(db, f"SELECT * FROM pbi_{table} ORDER BY {order}", path)
    schema_literal = ", ".join(f"'{name}': '{sql_type}'" for name, sql_type, *_ in raw_schema)
    # Read exact decimal integer strings into HUGEINT, never through floating point.
    db.execute(f"""
        CREATE OR REPLACE TEMP TABLE pbi_csv_readback AS
        SELECT * FROM read_csv(?, auto_detect=false, header=true, delim=',', quote='"', escape='"',
            columns={{{schema_literal}}})
    """, [str(path)])
    failures = db.execute(f"""
        SELECT count(*) FROM (
            (SELECT * FROM pbi_{table} EXCEPT ALL SELECT * FROM pbi_csv_readback)
            UNION ALL
            (SELECT * FROM pbi_csv_readback EXCEPT ALL SELECT * FROM pbi_{table})
        )
    """).fetchone()[0]
    if failures:
        raise ValueError(f"{table}.csv differs from SQL in {failures} rows")
    row_count = db.execute("SELECT count(*) FROM pbi_csv_readback").fetchone()[0]
    return {"file": path.name, "key": KEYS[table], "row_count": row_count, "columns": columns,
            "csv_sql_roundtrip": "Pass"}


def invoice_expectation(db, key, *, watchlist=False):
    invoices = records(db, "SELECT * FROM pbi_Invoice WHERE InvoiceKey = ?", [key])
    if len(invoices) != 1 or (watchlist and invoices[0]["WatchlistRank"] != 1):
        raise ValueError(f"Expected one {'rank-one watchlist ' if watchlist else ''}invoice: {key}")
    lines = records(db, """
        SELECT * FROM pbi_Line WHERE InvoiceKey = ? ORDER BY SourceSheet, SourceRow, LineKey
    """, [key])
    money = ("GrossUnits", "CancellationUnits", "NetUnits")
    totals = {column: sum(line[column] for line in lines) for column in money}
    if len(lines) != invoices[0]["LineCount"] or any(totals[name] != invoices[0][name] for name in money):
        raise ValueError(f"Invoice drill-through source totals differ: {key}")
    for row in [*invoices, *lines, totals]:
        row.update({name: str(value) for name, value in row.items() if name.endswith("Units")})
    return {"invoice": invoices[0], "lines": lines, "line_totals": totals}


def week_expectation(db, bridge, key=None):
    if bridge is None:
        return None
    week = bridge["week_start"]
    dimensions = {}
    for name in ("ProductChange", "CountryChange"):
        key_name = KEYS[name][1]
        top = records(db, f"""
            SELECT * FROM pbi_{name} WHERE WeekStart = ? AND (DecreaseRank <= 5 OR IncreaseRank <= 5)
            ORDER BY DecreaseRank NULLS LAST, IncreaseRank NULLS LAST, {key_name}
        """, [week])
        for row in top:
            row.update({column: str(value) for column, value in row.items() if column.endswith("Units")})
        dimensions[name] = top
    reference = db.execute("""
        SELECT InvoiceKey FROM pbi_Invoice WHERE WeekStart = ? ORDER BY InvoiceKey LIMIT 1
    """, [week]).fetchone() if key is None else None
    return {
        "bridge_gbp": bridge, "top_contributions": dimensions,
        "watchlist_members": records(db, """
            SELECT InvoiceKey, InvoiceID, WatchlistRank, Class, NetUnits::VARCHAR AS NetUnits,
                RulesScore, IsolationForestScore, RuleDriver
            FROM pbi_Invoice WHERE WeekStart = ? AND WatchlistRank IS NOT NULL
            ORDER BY WatchlistRank, InvoiceKey
        """, [week]),
        "drillthrough": invoice_expectation(db, key, watchlist=True) if key else None,
        "reference_invoice": invoice_expectation(db, reference[0]) if reference else None,
    }


def select_expectations(db, demo):
    chosen = demo.get("selected")
    best = db.execute("""
        SELECT b.week_start FROM weekly_bridge b
        WHERE b.comparison_eligible AND b.delta_net < 0 AND EXISTS (
            SELECT 1 FROM invoice_watchlist w WHERE w.week_start = b.week_start
        )
        ORDER BY b.delta_net, b.week_start LIMIT 1
    """).fetchone()
    if (chosen["week_start"] if chosen else None) != (str(best[0]) if best else None):
        raise ValueError("Phase 3 demo record differs from the database demo candidates")
    selected, key = None, None
    if chosen:
        rows = records(db, """
            SELECT * FROM weekly_bridge WHERE week_start = ?::DATE AND comparison_eligible AND delta_net < 0
        """, [chosen["week_start"]])
        if len(rows) != 1 or str(rows[0]["prior_week_start"]) != chosen["prior_week_start"]:
            raise ValueError("Demo selection does not match an eligible decline in the database")
        selected = rows[0]
        key = chosen["drill_through_invoice_key"]
        if not db.execute("""
            SELECT count(*) FROM invoice_watchlist WHERE invoice_key = ? AND week_start = ? AND week_isolation_forest_rank = 1
        """, [key, selected["week_start"]]).fetchone()[0]:
            raise ValueError("Demo drill-through invoice does not match the week and rank")
    alternatives = records(db, """
        SELECT * FROM weekly_bridge WHERE comparison_eligible AND week_start IS DISTINCT FROM ?::DATE
        ORDER BY week_start LIMIT 1
    """, [selected["week_start"] if selected else None])
    unavailable = records(db, """
        SELECT * FROM weekly_bridge WHERE NOT comparison_eligible
        ORDER BY prior_week_present DESC, week_start LIMIT 1
    """)
    reference = db.execute("""
        SELECT InvoiceKey FROM pbi_Invoice
        ORDER BY CASE WHEN Class = 'sale' THEN 0 ELSE 1 END, WeekStart, InvoiceKey LIMIT 1
    """).fetchone()
    second = alternatives[0] if alternatives else None
    second_key = db.execute("""
        SELECT invoice_key FROM invoice_watchlist WHERE week_isolation_forest_rank = 1 AND week_start = ?
    """, [second["week_start"]]).fetchone() if second else None
    return {
        "demo_selection": demo, "demo_week": week_expectation(db, selected, key),
        "other_eligible_week": week_expectation(db, second, second_key[0] if second_key else None),
        "unavailable_comparison": week_expectation(db, unavailable[0] if unavailable else None),
        "reference_invoice": invoice_expectation(db, reference[0]) if reference else None,
    }


def export_powerbi(db_path, out, demo_path=None):
    db_path, out = Path(db_path).resolve(), Path(out).resolve()
    demo_path = Path(demo_path).resolve() if demo_path else db_path.parent / "model" / "demo_selection.json"
    if not db_path.is_file():
        raise FileNotFoundError(f"Audited DuckDB database not found: {db_path}")
    if not demo_path.is_file():
        raise FileNotFoundError(f"Phase 3 demo record not found: {demo_path}. Supply --demo.")
    demo = json.loads(demo_path.read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        if (out / name) in (db_path, demo_path) or ((out / name).exists() and not (out / name).is_file()):
            raise ValueError(f"Invalid output destination: {out / name}")
    with TemporaryDirectory(prefix=".retail-powerbi-", dir=out) as temp:
        staged = Path(temp)
        with duckdb.connect(str(db_path), read_only=True, config={"threads": 4}) as db:
            register_export_views(db)
            checks = model_checks(db)
            tables = {name: export_table(db, name, staged) for name in KEYS}
            expected = select_expectations(db, demo)
        blockers = [
            f"{table}.{column['name']}"
            for table, spec in tables.items() for column in spec["columns"]
            if (check := column.get("whole_number_check")) and
            (check["rows_outside_range"] or not check["safe_subtotals"])
        ]
        manifest = {
            "schema_version": 1, "encoding": "UTF-8", "delimiter": ",", "null": "empty field",
            "asset_preparation": "Pass", "desktop_import_ready": not blockers,
            "desktop_import_blocked_columns": blockers,
            "money_decimal_places": PRICE_SCALE, "money_scale": str(MONEY_SCALE),
            "whole_number_min": str(WHOLE_MIN), "whole_number_max": str(WHOLE_MAX),
            "tables": tables, "reconciliation_checks": checks,
            "relationships": [
                {"from_table": p, "from_column": pk, "to_table": c, "to_column": ck,
                 "cardinality": "one-to-many", "filter_direction": "single", "active": True}
                for p, pk, c, ck in RELATIONSHIPS
            ],
            "disconnected": ["BridgeStep", "Settings"],
            "demo_status": demo["status"],
        }
        write_json(staged / "manifest.json", manifest)
        write_json(staged / "sql_expectations.json", expected)
        for name in FILES:
            os.replace(staged / name, out / name)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--demo", type=Path, help="Phase 3 demo_selection.json path")
    args = parser.parse_args()
    manifest = export_powerbi(args.db, args.out, args.demo)
    print(f"Verified {len(manifest['tables'])} exact CSVs | assets {args.out}")
    if manifest["desktop_import_ready"]:
        print("Power BI Whole Number capacity check passed.")
    else:
        print("Power BI import blocked by Whole Number capacity: "
              + ", ".join(manifest["desktop_import_blocked_columns"]))


if __name__ == "__main__":
    main()
