"""Compare two portfolio runs and publish a compact, checked demo evidence bundle."""

import argparse
import csv
from decimal import Decimal, localcontext
from filecmp import cmp
import json
from pathlib import Path
import shutil

import duckdb
from openpyxl import load_workbook


STAGES = ("audit", "analysis", "model", "powerbi", "brief")
QUERIES = {
    "weekly_metrics": "ORDER BY week_start",
    "weekly_bridge": "ORDER BY week_start",
    "product_contributions": "ORDER BY week_start, stock_code, stock_code_unknown",
    "country_contributions": "ORDER BY week_start, country, country_unknown",
    "cancellation_baseline": "ORDER BY week_start",
    "invoice_scores": "ORDER BY invoice_key",
    "invoice_watchlist": "ORDER BY invoice_key",
}


def json_file(path):
    return json.loads(path.read_text(encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def compare_runs(first, second):
    for stage in STAGES:
        # The executed notebook lives in a separate folder because cell metadata can vary.
        files = sorted(path.name for path in (first / stage).iterdir())
        require(files == sorted(path.name for path in (second / stage).iterdir()), f"Different {stage} files")
        for name in files:
            require(cmp(first / stage / name, second / stage / name, shallow=False), f"Different {stage}/{name}")
        print(f"{first.name}: {len(files)} {stage} files matched byte for byte")
    with duckdb.connect(str(first / "desk.duckdb"), read_only=True) as original, \
         duckdb.connect(str(second / "desk.duckdb"), read_only=True) as rebuilt:
        for relation, order in QUERIES.items():
            query = f"SELECT * FROM {relation} {order}"
            require(original.execute(query).fetchall() == rebuilt.execute(query).fetchall(), relation)
    print(f"{first.name}: {len(QUERIES)} ordered SQL relations matched")


def invoice_trace(db, workbook_path, invoice_key, *, watchlist=False):
    cursor = db.execute("""
        SELECT i.invoice_id, i.invoice_key, i.week_start, i.line_count, i.net_value,
            w.week_isolation_forest_rank AS watchlist_rank,
            l.line_key, l.source_sheet, l.source_row, l.signed_quantity, l.unit_price, l.net_value AS line_net
        FROM invoice_summary i JOIN transaction_lines l USING (invoice_key, week_start)
        LEFT JOIN invoice_watchlist w USING (invoice_key, week_start)
        WHERE i.invoice_key = ? ORDER BY l.source_sheet, l.source_row
    """, [invoice_key])
    columns = [column[0] for column in cursor.description]
    rows = [dict(zip(columns, values)) for values in cursor.fetchall()]
    require(bool(rows), f"Missing invoice {invoice_key}")
    first = rows[0]
    with localcontext() as context:
        context.prec = 80
        require(first["line_count"] == len(rows)
                and first["net_value"] == sum(row["line_net"] for row in rows), "Invoice rollup differs")
        require(not watchlist or first["watchlist_rank"] == 1, "Fixture invoice is not rank one")
        workbook = load_workbook(workbook_path, read_only=True, data_only=True)
        try:
            for row in rows:
                source = next(workbook[row["source_sheet"]].iter_rows(
                    min_row=row["source_row"], max_row=row["source_row"], values_only=True))
                require(str(source[0]).upper() == row["invoice_id"] and source[3] == row["signed_quantity"]
                        and Decimal(str(source[5])) == row["unit_price"], "Workbook line differs from SQL")
        finally:
            workbook.close()
    return rows


def check_comparison(db, sample):
    bridge = sample["bridge_gbp"]
    week, prior = bridge["week_start"], bridge["prior_week_start"]
    current_gross, current_cancel, current_net, prior_gross, prior_cancel, prior_net, delta = db.execute("""
        SELECT current_gross_sales, current_cancellation_value, current_net_value,
            prior_gross_sales, prior_cancellation_value, prior_net_value, delta_net
        FROM weekly_bridge WHERE week_start = ? AND prior_week_start = ? AND comparison_eligible
    """, [week, prior]).fetchone()
    for name, value in (
        ("current_gross_sales", current_gross), ("current_cancellation_value", current_cancel),
        ("current_net_value", current_net), ("prior_gross_sales", prior_gross),
        ("prior_cancellation_value", prior_cancel), ("prior_net_value", prior_net), ("delta_net", delta),
    ):
        require(Decimal(bridge[name]) == value, f"SQL expectations changed for {week} {name}")
    require(delta == current_gross - prior_gross + prior_cancel - current_cancel
            == current_net - prior_net, "Bridge effects do not add to net change")
    with localcontext() as context:
        context.prec = 80
        for table, export, key, flag in (
            ("product_contributions", "ProductChange", "stock_code", "stock_code_unknown"),
            ("country_contributions", "CountryChange", "country", "country_unknown"),
        ):
            totals = db.execute(f"""
                SELECT coalesce(sum(current_net), 0), coalesce(sum(prior_net), 0), coalesce(sum(delta_net), 0)
                FROM {table} WHERE week_start = ?
            """, [week]).fetchone()
            require(totals == (current_net, prior_net, delta), f"{table} does not reconcile for {week}")
            for ranking, direction, inequality in (("decrease", "ASC", "<"), ("increase", "DESC", ">")):
                selected = db.execute(f"""
                    SELECT {key}, {flag}, delta_net, {ranking}_rank
                    FROM {table} WHERE week_start = ? AND delta_net {inequality} 0
                    ORDER BY delta_net {direction}, {key}, {flag} LIMIT 5
                """, [week]).fetchall()
                items = [row for row in sample["top_contributions"][export] if row[f"{ranking.title()}Rank"]]
                label = "StockCode" if export == "ProductChange" else "Country"
                expected = [(row[label], bool(row[f"{label}Unknown"]),
                             Decimal(row["DeltaNetUnits"]).scaleb(-18), row[f"{ranking.title()}Rank"])
                            for row in items]
                require(selected == expected, f"{export} {ranking} ranks differ for {week}")


def verify_demo(root, original_workbook, demo_dir):
    real = root / "workbook"
    fixture = root / "fixture"
    selection = json_file(fixture / "model/demo_selection.json")["selected"]
    expectations = json_file(fixture / "powerbi/sql_expectations.json")
    expected = expectations["demo_week"]
    evidence = json_file(fixture / "brief/evidence.json")
    response = json_file(fixture / "brief/response.json")
    status = json_file(fixture / "brief/run_status.json")
    markdown = (fixture / "brief/brief.md").read_text(encoding="utf-8")
    with duckdb.connect(str(real / "desk.duckdb"), read_only=True) as db:
        real_trace = invoice_trace(db, original_workbook, "489434")
        require(real_trace[0]["watchlist_rank"] is None, "Workbook trace should be an unscored invoice")
    with duckdb.connect(str(fixture / "desk.duckdb"), read_only=True) as db:
        check_comparison(db, expected)
        check_comparison(db, expectations["other_eligible_week"])
        key = selection["drill_through_invoice_key"]
        trace = invoice_trace(db, root / "fixture.xlsx", key, watchlist=True)
        week, prior = selection["week_start"], selection["prior_week_start"]
        delta = db.execute("SELECT delta_net FROM weekly_bridge WHERE week_start = ?", [week]).fetchone()[0]

    require(status["status"] in ("limited", "complete"), "Fixture brief failed")
    require(evidence["week"] == response["week"] == status["week"] == expected["bridge_gbp"]["week_start"]
            == str(trace[0]["week_start"]) == week, "Fixture demo week mismatch")
    require(evidence["week_pair"]["prior_week"] == expected["bridge_gbp"]["prior_week_start"] == prior,
            "Fixture prior week mismatch")
    require(evidence["packet_id"] == response["packet_id"] == status["packet_id"], "Packet ID mismatch")
    metric = next(item for item in evidence["metrics"] if item["kind"] == "delta_net")
    cited_metric = next(item for item in response["claims"] if item["ref"] == metric["ref"])
    invoice = next(item for item in evidence["invoices"] if item["invoice_key"] == key)
    cited_invoice = next(item for item in response["invoices"] if item["ref"] == invoice["ref"])
    scale = int(evidence["money_scale"])
    with localcontext() as context:
        context.prec = 80
        require(metric["value"] == cited_metric["value"] == str(int(delta * scale))
                and delta == Decimal(expected["bridge_gbp"]["delta_net"]), "Demo net change differs")
        expected_invoice = expected["drillthrough"]["invoice"]
        require(invoice["net_units"] == cited_invoice["net_units"] == expected_invoice["NetUnits"]
                == str(int(trace[0]["net_value"] * scale)), "Fixture watchlist net differs")
    require(cited_invoice["invoice_key"] == expected_invoice["InvoiceKey"] == key
            and invoice["invoice_id"] == cited_invoice["invoice_id"] == expected_invoice["InvoiceID"]
            == trace[0]["invoice_id"]
            and invoice["rank"] == cited_invoice["rank"] == expected_invoice["WatchlistRank"]
            == trace[0]["watchlist_rank"] == 1, "Invoice identity or rank differs")
    require([row["LineKey"] for row in expected["drillthrough"]["lines"]] == [row["line_key"] for row in trace],
            "Expected invoice line keys differ")
    require(metric["ref"] in markdown and invoice["ref"] in markdown, "Brief citations missing")

    demo_dir.mkdir(parents=True, exist_ok=True)
    for relative in (
        "powerbi/sql_expectations.json", "model/demo_selection.json", "model/method_comparison.json",
        "brief/evidence.json", "brief/response.json", "brief/brief.md", "brief/run_status.json",
    ):
        shutil.copyfile(fixture / relative, demo_dir / Path(relative).name)
    (demo_dir / "source_trace.json").write_text(json.dumps({
        "fixture_demo_watchlist_invoice": trace, "original_workbook_unscored_invoice": real_trace,
    }, indent=2, default=str) + "\n", encoding="utf-8")
    profile = json_file(real / "audit/source_profile.json")
    reconciliation = json_file(real / "audit/reconciliation.json")
    with (real / "analysis/eda_observed_decline.csv").open(newline="", encoding="utf-8") as file:
        observed = next(csv.DictReader(file))
    (demo_dir / "workbook_summary.json").write_text(json.dumps({
        "workbook_sha256": profile["workbook_sha256"],
        "source_controls": reconciliation["source_controls"],
        "rollups": reconciliation["rollups"],
        "reconciliation_checks": reconciliation["check_failures"],
        "observed_decline_example": observed,
        "demo_selection": json_file(real / "model/demo_selection.json"),
    }, indent=2) + "\n", encoding="utf-8")
    print(f"Fixture: {prior} → {week}, rank 1 key {key}, {len(trace)} source line(s), "
          f"{delta} GBP net change")
    print("Selected and second fixture comparisons matched exact bridge and top contribution expectations")
    print(f"Original workbook: unscored invoice 489434, {len(real_trace)} source lines verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--workbook", required=True, type=Path)
    parser.add_argument("--demo-dir", required=True, type=Path)
    args = parser.parse_args()
    for name in ("workbook", "fixture"):
        compare_runs(args.run / name, args.run / f"{name}-rebuild")
    verify_demo(args.run, args.workbook, args.demo_dir)


if __name__ == "__main__":
    main()
