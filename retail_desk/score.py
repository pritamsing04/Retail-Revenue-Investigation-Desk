"""Build the invoice watchlist and a chronological, simulated method comparison."""

import argparse
import csv
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import numpy as np
from sklearn import __version__ as sklearn_version
from sklearn.ensemble import IsolationForest

from .audit import records, write_json
from .benchmark import ALERT_LIMIT, BENCHMARK_SEED, DONORS_PER_TYPE, INJECTIONS, compare_methods, freeze_pool
from .build import SQL_DIR, export_csv


MODEL_VERSION = "invoice-watchlist-v1"
SEED = 202604
POSITIVE_FEATURES = (
    "line_count", "distinct_stock_codes", "total_absolute_quantity", "max_absolute_line_quantity",
    "max_unit_price", "total_absolute_value", "max_absolute_line_value",
)
FEATURES = (*POSITIVE_FEATURES, "is_cancellation")
FOREST_PARAMETERS = {
    "n_estimators": 256, "max_samples": 256, "max_features": 1.0, "bootstrap": False,
    "contamination": "auto", "random_state": SEED, "n_jobs": 1,
}
DEMO_RULE = (
    "Among Phase 2 eligible held-out comparisons with delta_net < 0 and an original watchlist invoice, "
    "sort by delta_net ascending then week_start ascending. Drill through to rank 1, then invoice_key."
)
ARTIFACTS = (
    "training_manifest.json", "simulation_manifest.json", "method_comparison.json",
    "simulated_scores.csv", "invoice_scores.csv", "invoice_watchlist.csv",
    "alert_reviews.md", "demo_selection.json", "demo_selection.md",
)


def split_weeks(db):
    weeks = records(db, """
        SELECT w.week_start, b.coverage_eligible, b.coverage_reason, count(i.invoice_key) AS invoices
        FROM weekly_metrics w JOIN weekly_bridge b USING (week_start)
        LEFT JOIN invoice_summary i USING (week_start)
        GROUP BY ALL ORDER BY w.week_start
    """)
    eligible = [row["week_start"] for row in weeks if row["coverage_eligible"]]
    training_count = len(eligible) * 7 // 10
    train_weeks, evaluation_weeks = eligible[:training_count], eligible[training_count:]
    training_set = set(train_weeks)
    for row in weeks:
        if not row["coverage_eligible"]:
            row["assignment"] = "excluded"
        else:
            row["assignment"] = "train" if row["week_start"] in training_set else "evaluation"
    counts = {
        assignment: sum(row["invoices"] for row in weeks if row["assignment"] == assignment)
        for assignment in ("train", "evaluation", "excluded")
    }
    if sum(counts.values()) != db.execute("SELECT count(*) FROM invoice_summary").fetchone()[0]:
        raise ValueError("Phase 2 week coverage does not account for all Phase 1 invoices")
    exclusions = {}
    for row in weeks:
        if row["assignment"] == "excluded":
            reason = exclusions.setdefault(row["coverage_reason"], {"weeks": 0, "invoices": 0})
            reason["weeks"] += 1
            reason["invoices"] += row["invoices"]
    return train_weeks, evaluation_weeks, counts, exclusions, weeks


def feature_rows(db, weeks, expected_count):
    rows = records(db, """
        SELECT f.* FROM invoice_features f
        JOIN invoice_summary i USING (invoice_key, week_start, transaction_class)
        WHERE f.week_start IN (SELECT unnest(?::DATE[]))
        ORDER BY f.invoice_key
    """, [weeks])
    if expected_count != len(rows) or len({row["invoice_key"] for row in rows}) != len(rows):
        raise ValueError("Feature rows do not match their Phase 1 invoice split")
    if any(row[feature] is None for row in rows for feature in FEATURES):
        raise ValueError("Missing feature violates the Phase 1 invoice contract")
    return rows


def predictors(rows):
    positive = np.array([[row[name] for name in POSITIVE_FEATURES] for row in rows], dtype=float)
    cancellation = np.array([row["is_cancellation"] for row in rows], dtype=float)
    return positive, np.column_stack((np.log1p(positive), cancellation))


def fit_methods(train):
    positive, transformed = predictors(train)
    thresholds = np.quantile(positive, .99, axis=0, method="linear")
    if not np.any(thresholds > 0):
        raise ValueError("No positive training threshold is available")
    params = dict(FOREST_PARAMETERS, max_samples=min(len(train), FOREST_PARAMETERS["max_samples"]))
    return thresholds, IsolationForest(**params).fit(transformed)


def score_pool(rows, thresholds, forest):
    positive, transformed = predictors(rows)
    ratios = np.divide(positive, thresholds, out=np.full_like(positive, -np.inf), where=thresholds > 0)
    drivers = np.argmax(ratios, axis=1)
    forest_scores = -forest.score_samples(transformed)
    scored = [
        {"invoice_key": row["invoice_key"], "week_start": row["week_start"],
         "rules_score": float(ratios[i, drivers[i]]), "rule_driver": POSITIVE_FEATURES[drivers[i]],
         "isolation_forest_score": float(forest_scores[i])}
        for i, row in enumerate(rows)
    ]
    for method in ("rules", "isolation_forest"):
        for rank, row in enumerate(sorted(scored, key=lambda r: (-r[f"{method}_score"], r["invoice_key"])), 1):
            row[f"{method}_rank"] = rank
    weekly = {}
    for row in sorted(scored, key=lambda r: r["isolation_forest_rank"]):
        week = row["week_start"]
        weekly[week] = weekly.get(week, 0) + 1
        row["week_isolation_forest_rank"] = weekly[week]
    return scored


def select_demo(db, evaluation_weeks):
    candidates = records(db, """
        SELECT b.week_start, b.prior_week_start, b.current_gross_sales, b.prior_gross_sales,
            b.current_cancellation_value, b.prior_cancellation_value, b.current_net_value,
            b.prior_net_value, b.delta_gross, b.delta_cancellation, b.cancellation_effect, b.delta_net,
            a.invoice_key AS drill_through_invoice_key,
            a.week_isolation_forest_rank AS drill_through_rank
        FROM weekly_bridge b
        JOIN (
            SELECT invoice_key, week_start, week_isolation_forest_rank FROM invoice_watchlist
            QUALIFY row_number() OVER (PARTITION BY week_start ORDER BY week_isolation_forest_rank, invoice_key) = 1
        ) a USING (week_start)
        WHERE b.comparison_eligible AND b.delta_net < 0
            AND b.week_start IN (SELECT unnest(?::DATE[]))
        ORDER BY b.delta_net, b.week_start
    """, [evaluation_weeks])
    counts = records(db, """
        SELECT count(*) AS observed_weeks, count(*) FILTER (WHERE comparison_eligible) AS eligible_comparisons,
            count(*) FILTER (WHERE comparison_eligible AND week_start IN (SELECT unnest(?::DATE[])))
                AS heldout_eligible_comparisons,
            count(*) FILTER (WHERE comparison_eligible AND delta_net < 0
                AND week_start IN (SELECT unnest(?::DATE[]))) AS heldout_eligible_declines
        FROM weekly_bridge
    """, [evaluation_weeks, evaluation_weeks])[0]
    if candidates:
        blocker = None
    elif not counts["eligible_comparisons"]:
        blocker = "no_phase_2_eligible_comparisons"
    elif not counts["heldout_eligible_comparisons"]:
        blocker = "no_heldout_eligible_comparisons"
    elif not counts["heldout_eligible_declines"]:
        blocker = "no_heldout_eligible_declines"
    else:
        blocker = "no_original_watchlist_invoice_in_decline_weeks"
    return {
        "status": "selected" if candidates else "unavailable", "rule": DEMO_RULE,
        **counts, "heldout_weeks": len(evaluation_weeks), "candidate_count": len(candidates),
        "blocker": blocker, "selected": candidates[0] if candidates else None,
    }


def review_alerts(db, destination):
    alerts = records(db, """
        SELECT s.*, i.transaction_class, i.net_value, i.line_count
        FROM invoice_scores s JOIN invoice_summary i USING (invoice_key, week_start)
        WHERE s.rules_rank <= 3 OR s.isolation_forest_rank <= 3
        ORDER BY least(s.rules_rank, s.isolation_forest_rank), s.invoice_key
    """)
    notes = ["# Original invoice alert review", "",
             "These cases are unverified observations. Ranks prioritize analyst review.", ""]
    if not alerts:
        notes.append("No original held-out alerts are available under the complete-week split.")
    for alert in alerts:
        key = alert["invoice_key"]
        lines = records(db, """
            SELECT source_sheet, source_row, stock_code, signed_quantity, unit_price, net_value
            FROM transaction_lines WHERE invoice_key = ?
            ORDER BY abs(net_value) DESC, line_key LIMIT 3
        """, [key])
        if not lines:
            raise ValueError(f"Watchlist invoice has no original lines: {key}")
        notes.extend([
            f"## Invoice `{key}`", "",
            f"Week {alert['week_start']}. {alert['transaction_class'].capitalize()} with "
            f"{alert['line_count']} lines and £{alert['net_value']:,.2f} signed net. "
            f"Rules rank {alert['rules_rank']}, Isolation Forest rank {alert['isolation_forest_rank']}. "
            f"The largest rules ratio is for `{alert['rule_driver']}` ({alert['rules_score']:.2f}×).", "",
        ])
        notes.extend(
            f"- {line['source_sheet']} row {line['source_row']}, stock `{line['stock_code']}`, "
            f"{line['signed_quantity']:,} units at £{line['unit_price']:,.2f}, "
            f"£{line['net_value']:,.2f} signed line value." for line in lines
        )
        followup = {
            "max_unit_price": "Check the original unit, price basis and any manual fee description.",
            "line_count": "Check the invoice for expected repeated lines and compare the order document.",
            "distinct_stock_codes": "Check the order document for the expected item assortment.",
            "total_absolute_quantity": "Check pack sizes and verify whether the order was wholesale.",
            "max_absolute_line_quantity": "Confirm the unit of measure and quantity against the order.",
            "total_absolute_value": "Compare the total and item breakdown with the order or credit documentation.",
            "max_absolute_line_value": "Verify the largest line's quantity and unit price against source documentation.",
        }[alert["rule_driver"]]
        notes.extend(["", f"Proposed follow-up. {followup}", ""])
    destination.write_text("\n".join(notes) + "\n", encoding="utf-8")


def write_demo(destination, selection):
    lines = ["# Demo week selection", "", DEMO_RULE, "",
             f"Eligible pairs {selection['eligible_comparisons']}, held-out eligible pairs "
             f"{selection['heldout_eligible_comparisons']}, held-out eligible declines "
             f"{selection['heldout_eligible_declines']}, final candidates {selection['candidate_count']}.", ""]
    chosen = selection["selected"]
    if chosen:
        lines.extend([
            f"Selected {chosen['week_start']} against {chosen['prior_week_start']}.",
            "",
            "| Value (GBP) | Prior week | Selected week |",
            "| --- | ---: | ---: |",
            f"| Gross sales | {chosen['prior_gross_sales']:,.2f} | {chosen['current_gross_sales']:,.2f} |",
            f"| Cancellation magnitude | {chosen['prior_cancellation_value']:,.2f} | "
            f"{chosen['current_cancellation_value']:,.2f} |",
            f"| Net | {chosen['prior_net_value']:,.2f} | {chosen['current_net_value']:,.2f} |",
            "",
            f"Net change £{chosen['delta_net']:,.2f}. Drill through to "
            f"`{chosen['drill_through_invoice_key']}` at watchlist rank {chosen['drill_through_rank']}.",
        ])
    else:
        lines.append(f"No week selected. Blocker `{selection['blocker']}`.")
    destination.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_simulated_scores(destination, scores, simulation):
    types = {case["benchmark_key"]: case["type"] for case in simulation["cases"]}
    fields = ("invoice_key", "week_start", "injection_type", "rules_score", "rule_driver", "rules_rank",
              "isolation_forest_score", "isolation_forest_rank", "week_isolation_forest_rank")
    with destination.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        writer.writerows(dict(row, injection_type=types.get(row["invoice_key"], "")) for row in scores)


def score_database(db_path, out):
    db_path, out = Path(db_path).resolve(), Path(out).resolve()
    if not db_path.is_file():
        raise FileNotFoundError(f"Audited DuckDB database not found: {db_path}")
    if db_path in {out / name for name in ARTIFACTS}:
        raise ValueError("The database path overlaps a Phase 3 artifact")
    out.mkdir(parents=True, exist_ok=True)
    for name in ARTIFACTS:
        if (out / name).exists() and not (out / name).is_file():
            raise ValueError(f"Output is not a regular file: {out / name}")
    with TemporaryDirectory(prefix=".retail-scoring-", dir=out) as temp:
        staged = Path(temp)
        with duckdb.connect(str(db_path), config={"threads": 4}) as db:
            db.execute("BEGIN")
            db.execute((SQL_DIR / "scoring.sql").read_text(encoding="utf-8"))
            db.execute("DELETE FROM invoice_scores")
            manifest, demo = run_scoring(db, staged)
            db.execute("COMMIT")
        for name in ARTIFACTS:
            os.replace(staged / name, out / name)
    return manifest, demo


def run_scoring(db, staged):
    train_weeks, evaluation_weeks, counts, exclusions, weeks = split_weeks(db)
    cutoff = train_weeks[-1] if train_weeks else None
    eligible_weeks = len(train_weeks) + len(evaluation_weeks)
    if not eligible_weeks:
        blocker = "no_complete_weeks"
    elif not counts["train"]:
        blocker = "no_training_invoices"
    elif not counts["evaluation"]:
        blocker = "no_evaluation_invoices"
    else:
        blocker = None
    manifest = {
        "status": "blocked" if blocker else "scored", "blocker": blocker, "model_version": MODEL_VERSION,
        "eligible_complete_weeks": eligible_weeks,
        "train_weeks": train_weeks, "evaluation_weeks": evaluation_weeks, "training_cutoff_week_start": cutoff,
        "invoice_counts": counts, "excluded_by_coverage_reason": exclusions, "week_assignments": weeks,
        "features": FEATURES, "rule_quantile": .99, "rule_thresholds": None,
        "isolation_forest_parameters": FOREST_PARAMETERS, "effective_max_samples": None,
        "numpy_version": np.__version__, "scikit_learn_version": sklearn_version,
    }
    simulation = {
        "status": "blocked", "blocker": blocker, "seed": BENCHMARK_SEED, "cases": [],
        "original_evaluation_count": counts["evaluation"], "simulated_pool_count": 0,
        "types": {kind: {"requested": DONORS_PER_TYPE, "injected": 0, "shortfall": None}
                  for kind, _, _ in INJECTIONS},
    }
    simulated_scores = []
    if blocker is None:
        training = feature_rows(db, train_weeks, counts["train"])
        evaluation = feature_rows(db, evaluation_weeks, counts["evaluation"])
        if max(row["week_start"] for row in training) >= min(row["week_start"] for row in evaluation):
            raise ValueError("Training must precede every held-out invoice")
        thresholds, forest = fit_methods(training)
        manifest["rule_thresholds"] = dict(zip(POSITIVE_FEATURES, thresholds.tolist()))
        manifest["effective_max_samples"] = forest.max_samples_
        pool, simulation = freeze_pool(db, evaluation, training, FEATURES)
        write_json(staged / "simulation_manifest.json", simulation)
        originals = score_pool(evaluation, thresholds, forest)
        simulated_scores = score_pool(pool, thresholds, forest)
        db.executemany("""
            INSERT INTO invoice_scores VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [
            (row["invoice_key"], row["week_start"], row["rules_score"], row["rule_driver"], row["rules_rank"],
             row["isolation_forest_score"], row["isolation_forest_rank"], row["week_isolation_forest_rank"],
             MODEL_VERSION, cutoff) for row in originals
        ])
    else:
        write_json(staged / "simulation_manifest.json", simulation)

    write_json(staged / "training_manifest.json", manifest)
    write_json(staged / "method_comparison.json", compare_methods(simulated_scores, simulation))
    write_simulated_scores(staged / "simulated_scores.csv", simulated_scores, simulation)
    export_csv(db, "SELECT * FROM invoice_scores ORDER BY week_start, week_isolation_forest_rank, invoice_key",
               staged / "invoice_scores.csv")
    export_csv(db, "SELECT * FROM invoice_watchlist ORDER BY week_start, week_isolation_forest_rank, invoice_key",
               staged / "invoice_watchlist.csv")
    review_alerts(db, staged / "alert_reviews.md")
    demo = select_demo(db, evaluation_weeks)
    write_json(staged / "demo_selection.json", demo)
    write_demo(staged / "demo_selection.md", demo)
    return manifest, demo


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    manifest, demo = score_database(args.db, args.out)
    counts = manifest["invoice_counts"]
    print(f"{manifest['status']} | {manifest['eligible_complete_weeks']} complete weeks | "
          f"{counts['train']} training invoices | {counts['evaluation']} held-out invoices | "
          f"{demo['candidate_count']} demo candidates")
    if manifest["blocker"]:
        print(f"Blocker: {manifest['blocker']}")
    print(f"Artifacts: {args.out}")


if __name__ == "__main__":
    main()
