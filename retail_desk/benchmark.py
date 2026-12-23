"""Freeze and evaluate the line-level injection benchmark."""

from decimal import localcontext
from random import Random

from .audit import records


DONORS_PER_TYPE = 5
BENCHMARK_SEED = 202603
ALERT_LIMIT = 20
INJECTIONS = (
    ("unit_price_spike", 100, "unit price £1–£25 and quantity 1–10"),
    ("quantity_spike", 50, "unit price £0.50–£5 and quantity 1–24"),
    ("repeated_line_burst", 30, "unit price £0.50–£10 and quantity 1–20"),
)
LINE_COLUMNS = (
    "invoice_key", "week_start", "transaction_class", "stock_code", "stock_code_unknown",
    "signed_quantity", "unit_price", "net_value",
)


def choose_line(kind, line):
    price, quantity = line["unit_price"], line["signed_quantity"]
    if kind == "unit_price_spike":
        return 1 <= price <= 25 and 1 <= quantity <= 10
    if kind == "quantity_spike":
        return 0.5 <= price <= 5 and 1 <= quantity <= 24
    return 0.5 <= price <= 10 and 1 <= quantity <= 20


def edit_invoice(lines, selected_line, kind, factor, key):
    with localcontext() as context:
        context.prec = 80
        copies = [dict(line, invoice_key=key) for line in lines]
        index = next(i for i, line in enumerate(lines) if line["line_key"] == selected_line["line_key"])
        edited = copies[index]
        if kind == "repeated_line_burst":
            copies.extend(edited.copy() for _ in range(factor))
        else:
            field = "unit_price" if kind == "unit_price_spike" else "signed_quantity"
            edited[field] *= factor
            edited["net_value"] = edited["signed_quantity"] * edited["unit_price"]
        if any(line["signed_quantity"] <= 0 or line["unit_price"] <= 0 or line["net_value"] <= 0 for line in copies):
            raise ValueError("Simulation produced an invalid sale line")
        return copies, edited


def freeze_pool(db, evaluation, training, feature_names):
    rng = Random(BENCHMARK_SEED)
    by_key = {row["invoice_key"]: row for row in evaluation}
    suitable = [key for key, row in by_key.items()
                if row["transaction_class"] == "sale" and 1 <= row["line_count"] <= 12]
    lines_by_key = {key: [] for key in suitable}
    if suitable:
        for line in records(db, """
            SELECT invoice_key, week_start, transaction_class, stock_code, stock_code_unknown,
                signed_quantity, unit_price, net_value, line_key, source_sheet, source_row
            FROM transaction_lines
            WHERE invoice_key IN (SELECT unnest(?::VARCHAR[]))
            ORDER BY invoice_key, line_key
        """, [suitable]):
            lines_by_key[line["invoice_key"]].append(line)

    db.execute("""
        CREATE OR REPLACE TEMP TABLE simulated_lines AS
        SELECT invoice_key, week_start, transaction_class, stock_code, stock_code_unknown,
            signed_quantity, unit_price, net_value FROM transaction_lines WHERE false
    """)
    reserved = set(by_key) | {row["invoice_key"] for row in training}
    used, cases, type_counts = set(), [], {}
    for kind, factor, criteria in INJECTIONS:
        candidates = {}
        for key in sorted(lines_by_key.keys() - used):
            selected = next((line for line in lines_by_key[key] if choose_line(kind, line)), None)
            if selected is not None:
                candidates[key] = selected
        selected_keys = sorted(rng.sample(sorted(candidates), min(DONORS_PER_TYPE, len(candidates))))
        type_counts[kind] = {
            "requested": DONORS_PER_TYPE, "available_after_earlier_types": len(candidates),
            "injected": len(selected_keys), "shortfall": DONORS_PER_TYPE - len(selected_keys),
            "suitable_line": criteria,
        }
        for key in selected_keys:
            benchmark_key = f"simulation/{kind}/{key}"
            if benchmark_key in reserved:
                raise ValueError(f"Simulation key collision: {benchmark_key}")
            reserved.add(benchmark_key)
            line = candidates[key]
            copies, edited = edit_invoice(lines_by_key[key], line, kind, factor, benchmark_key)
            db.executemany("INSERT INTO simulated_lines VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [
                tuple(copy[column] for column in LINE_COLUMNS) for copy in copies
            ])
            cases.append({
                "type": kind, "donor_key": key, "benchmark_key": benchmark_key,
                "source_line_key": line["line_key"], "source_sheet": line["source_sheet"],
                "source_row": line["source_row"],
                "edit": {"additional_line_copies": factor} if kind == "repeated_line_burst" else
                    {"multiplier": factor, "field": "unit_price" if kind == "unit_price_spike" else "signed_quantity"},
                "before_line": {field: line[field] for field in ("signed_quantity", "unit_price", "net_value")},
                "after_line": {field: edited[field] for field in ("signed_quantity", "unit_price", "net_value")},
                "before_features": {feature: by_key[key][feature] for feature in feature_names},
            })
            used.add(key)

    injected = records(db, """
        SELECT * FROM invoice_feature_rows('simulated_lines') ORDER BY invoice_key
    """)
    after = {row["invoice_key"]: row for row in injected}
    if len(after) != len(cases):
        raise ValueError("Simulation feature rows do not match injected invoices")
    for case in cases:
        case["after_features"] = {feature: after[case["benchmark_key"]][feature] for feature in feature_names}
        if case["after_features"] == case["before_features"]:
            raise ValueError("Injection did not change invoice features")
    pool = sorted([row for row in evaluation if row["invoice_key"] not in used] + injected,
                  key=lambda row: row["invoice_key"])
    if len(pool) != len(evaluation) or len({row["invoice_key"] for row in pool}) != len(pool):
        raise ValueError("Simulation must replace each donor exactly once")
    return pool, {
        "status": "frozen", "seed": BENCHMARK_SEED,
        "donor_policy": "Held-out sales with 1–12 lines and a suitable line. Fixed type order. "
                        "Sample sorted remaining keys without replacement using one seeded generator. "
                        "Choose first suitable line in line_key order.",
        "types": type_counts, "cases": cases,
        "original_evaluation_count": len(evaluation), "simulated_pool_count": len(pool),
    }


def compare_methods(scores, simulation):
    injected = {case["benchmark_key"]: case["type"] for case in simulation["cases"]}
    comparison = {
        "status": "scored" if scores else "unavailable", "simulated": True,
        "pool_count": len(scores), "injected_count": len(injected), "alert_limit": ALERT_LIMIT,
        "methods": {},
    }
    for method in ("rules", "isolation_forest"):
        alerts = sorted(scores, key=lambda row: row[f"{method}_rank"])[:ALERT_LIMIT]
        hits = [row["invoice_key"] for row in alerts if row["invoice_key"] in injected]
        comparison["methods"][method] = {
            "alert_count": len(alerts), "hits": len(hits),
            "precision": (len(hits) / len(alerts)) if alerts else None,
            "alert_keys": [row["invoice_key"] for row in alerts], "hit_keys": hits,
            "by_type": {
                kind: {"detected": sum(injected[key] == kind for key in hits),
                       "injected": counts["injected"]}
                for kind, counts in simulation["types"].items()
            },
        }
    return comparison
