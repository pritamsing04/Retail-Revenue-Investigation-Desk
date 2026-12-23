"""Register Phase 2 views and export the checked investigation tables."""

import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from .build import SQL_DIR, export_csv


ELIGIBILITY_QUERY = """
    SELECT week_start, week_end, prior_week_start, prior_week_end, prior_week_present,
        is_partial_boundary_week, prior_is_partial_boundary_week,
        possible_coverage_gap, prior_possible_coverage_gap,
        observed_day_count, prior_observed_day_count,
        coverage_eligible, prior_coverage_eligible, coverage_reason, prior_coverage_reason,
        comparison_eligible, comparison_reason
    FROM weekly_bridge ORDER BY week_start
"""

EXPORTS = {
    "weekly_investigation": "SELECT * FROM weekly_investigation ORDER BY week_start",
    "weekly_bridge": "SELECT * FROM weekly_bridge ORDER BY week_start",
    "product_contributions": """
        SELECT * FROM product_contributions
        ORDER BY week_start, decrease_rank NULLS LAST, increase_rank NULLS LAST, stock_code, stock_code_unknown
    """,
    "country_contributions": """
        SELECT * FROM country_contributions
        ORDER BY week_start, decrease_rank NULLS LAST, increase_rank NULLS LAST, country, country_unknown
    """,
    "cancellation_baseline": "SELECT * FROM cancellation_baseline ORDER BY week_start",
    "comparison_eligibility": ELIGIBILITY_QUERY,
    "eda_concentration": "SELECT * FROM eda_concentration ORDER BY dimension, gross_rank",
    "eda_line_distribution": "SELECT * FROM eda_line_distribution ORDER BY transaction_class",
    "eda_line_extremes": """
        SELECT * FROM eda_line_extremes
        ORDER BY least(quantity_rank, unit_price_rank, absolute_value_rank), line_key
    """,
    "eda_observed_decline": "SELECT * FROM eda_observed_decline",
}


def register_views(db):
    for name in ("investigation.sql", "investigation_eda.sql"):
        db.execute((SQL_DIR / name).read_text(encoding="utf-8"))


def verify(db):
    checks = db.execute((SQL_DIR / "investigation_checks.sql").read_text(encoding="utf-8")).fetchall()
    failures = {name: count for name, count in checks if count}
    if failures:
        raise ValueError(f"Investigation reconciliation failed: {failures}")
    return checks


def investigate(db_path, out):
    db_path, out = Path(db_path).resolve(), Path(out).resolve()
    if not db_path.is_file():
        raise FileNotFoundError(f"Phase 1 database not found: {db_path}")
    destinations = {name: out / f"{name}.csv" for name in EXPORTS}
    if db_path in destinations.values():
        raise ValueError("The database path overlaps a CSV destination")
    out.mkdir(parents=True, exist_ok=True)
    for path in destinations.values():
        if path.exists() and not path.is_file():
            raise ValueError(f"Output is not a regular file: {path}")

    with TemporaryDirectory(prefix=".retail-analysis-", dir=out) as temp_dir:
        staged = Path(temp_dir)
        with duckdb.connect(str(db_path), config={"threads": 4}) as db:
            db.execute("BEGIN")
            register_views(db)
            checks = verify(db)
            for name, query in EXPORTS.items():
                export_csv(db, query, staged / destinations[name].name)
            weeks, eligible = db.execute("""
                SELECT count(*), count(*) FILTER (WHERE comparison_eligible) FROM weekly_bridge
            """).fetchone()
            assessed, flagged = db.execute("""
                SELECT count(*) FILTER (WHERE status <> 'unassessed'),
                    count(*) FILTER (WHERE status = 'flagged') FROM cancellation_baseline
            """).fetchone()
            db.execute("COMMIT")
        for path in destinations.values():
            os.replace(staged / path.name, path)
    return weeks, eligible, assessed, flagged, checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    weeks, eligible, assessed, flagged, checks = investigate(args.db, args.out)
    print(f"{weeks} weeks | {eligible} eligible comparisons | {assessed} weeks assessed | {flagged} flagged")
    print(f"{len(checks)} reconciliation checks passed | CSVs in {args.out}")


if __name__ == "__main__":
    main()
