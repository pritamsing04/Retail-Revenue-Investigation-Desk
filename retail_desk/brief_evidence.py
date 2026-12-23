"""Read the versioned, allowlisted evidence packet from DuckDB."""

from datetime import date, timedelta
from decimal import Decimal, localcontext
from hashlib import sha256
import json
import re
from urllib.parse import quote

import duckdb

from .audit import records
from .build import PRICE_SCALE, SQL_DIR


EVIDENCE_VERSION = "retail-evidence/v1"
RESPONSE_VERSION = "retail-response/v1"
WEEK_METRICS = (
    "current_gross_sales", "current_cancellation_value", "current_net_value",
    "prior_gross_sales", "prior_cancellation_value", "prior_net_value",
    "delta_net", "delta_gross", "delta_cancellation", "cancellation_effect",
    "net_change_basis_points",
)
BASELINE_METRICS = (
    "invoice_count", "cancellation_invoice_count", "eligible_baseline_count",
    "observed_rate_basis_points", "baseline_median_basis_points", "baseline_mad_basis_points",
    "baseline_threshold_basis_points",
)
MISSING_LABELS = {
    "week_not_found": "The selected Monday is outside the audited week spine.",
    "prior_week_missing": "The exact prior Monday has no audited week row.",
    "current_week_ineligible": "The selected week is ineligible under the approved coverage convention.",
    "prior_week_ineligible": "The exact prior week is ineligible under the approved coverage convention.",
    "comparison_unavailable": "Formal week-over-week changes and contribution ranks are unavailable.",
    "bridge_values_missing": "One or more expected weekly values are absent from the approved bridge.",
    "net_change_pct_nonpositive_prior": "The percentage change is unavailable because prior net was nonpositive.",
    "product_changes_missing": "No ranked product changes are available for this eligible comparison.",
    "country_changes_missing": "No ranked country changes are available for this eligible comparison.",
    "no_negative_product_change": "No negative product change appears in the ranked evidence.",
    "no_negative_country_change": "No negative country change appears in the ranked evidence.",
    "baseline_missing": "No cancellation baseline row exists for the selected week.",
    "baseline_values_missing": "The baseline row is missing one or more expected values.",
    "baseline_unassessed": "The cancellation rate was unassessed under the fixed baseline rule.",
    "watchlist_empty": "No eligible watchlist invoices are available for the selected week.",
}
ROUNDED_FIELDS = {
    "net_change_basis_points": "net_change_pct",
    "observed_rate_basis_points": "cancellation_invoice_rate",
    "baseline_median_basis_points": "baseline_median",
    "baseline_mad_basis_points": "baseline_mad",
    "baseline_threshold_basis_points": "threshold",
}
QUERIES = {
    "weekly_bridge": "brief_week.sql", "product_contributions": "brief_product.sql",
    "country_contributions": "brief_country.sql", "cancellation_baseline": "brief_baseline.sql",
    "invoice_watchlist": "brief_watchlist.sql",
}


class BriefError(ValueError):
    """A public, non-secret error with an actionable status code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def parse_week(value):
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError
        week = date.fromisoformat(value)
        if week.weekday() != 0:
            raise ValueError
        week - timedelta(days=7)
    except (ValueError, OverflowError):
        raise BriefError("invalid_week", "Supply a Monday in YYYY-MM-DD format with a valid prior week.") from None
    return week


def query(db, view, week):
    return records(db, (SQL_DIR / QUERIES[view]).read_text(encoding="utf-8"), [week])


def unique_row(rows, view):
    if len(rows) > 1:
        raise BriefError("ambiguous_evidence", f"{view} returned multiple rows for the selected week.")
    return rows[0] if rows else None


def scaled_money(value):
    with localcontext() as context:
        context.prec = 80
        if not isinstance(value, Decimal):
            raise BriefError("money_contract", "Expected exact DuckDB decimal money.")
        units = value.scaleb(PRICE_SCALE)
        if units != units.to_integral_value():
            raise BriefError("money_contract", "Money exceeds the Phase 1 precision contract.")
        return int(units)


def direction(value):
    if value < 0:
        return "negative"
    return "positive" if value > 0 else "zero"


def source(view, week, field, **key):
    return {"view": view, "key": {"week_start": week, **key}, "field": field}


def metric(view, week, kind, value, unit):
    units = scaled_money(value) if unit == "GBP_scaled" else value
    return {"ref": f"{view}/{week}/{kind}", "kind": kind, "value": str(units), "unit": unit,
            "direction": direction(units), "source": source(view, week, ROUNDED_FIELDS.get(kind, kind))}


def week_evidence(row, week, prior):
    pair = {
        "ref": f"weekly_bridge/{week}/comparison_eligible", "prior_week": prior,
        "comparison_eligible": bool(row and row["comparison_eligible"]),
        "comparison_reason": row["comparison_reason"] if row else "week_not_found",
        "coverage_reason": row["coverage_reason"] if row else None,
        "prior_coverage_reason": row["prior_coverage_reason"] if row else None,
        "source": source("weekly_bridge", week, "comparison_eligible"),
    }
    if row is None:
        return pair, [], ["week_not_found", "comparison_unavailable"]
    if str(row["prior_week_start"]) != prior:
        raise BriefError("invalid_week_pair", "The approved bridge did not return the exact prior Monday.")
    eligible = pair["comparison_eligible"]
    gaps = []
    if not eligible:
        gaps.append("comparison_unavailable")
        if not row["prior_week_present"]:
            gaps.append("prior_week_missing")
        if row["coverage_reason"] != "eligible":
            gaps.append("current_week_ineligible")
        if row["prior_week_present"] and row["prior_coverage_reason"] != "eligible":
            gaps.append("prior_week_ineligible")
    metrics = [
        metric("weekly_bridge", week, kind, row[kind],
               "basis_points" if kind == "net_change_basis_points" else "GBP_scaled")
        for index, kind in enumerate(WEEK_METRICS) if row[kind] is not None and (eligible or index < 6)
    ]
    required = WEEK_METRICS[:6] if row["prior_week_present"] else WEEK_METRICS[:3]
    if eligible:
        required = WEEK_METRICS[:-1]
    if any(row[kind] is None for kind in required):
        gaps.append("bridge_values_missing")
    if eligible and row["net_change_basis_points"] is None and row["prior_net_value"] is not None:
        if row["prior_net_value"] <= 0:
            gaps.append("net_change_pct_nonpositive_prior")
        elif "bridge_values_missing" not in gaps:
            gaps.append("bridge_values_missing")
    return pair, metrics, gaps


def contribution_evidence(rows, dimension, week):
    view = f"{dimension}_contributions"
    key_field = "stock_code" if dimension == "product" else "country"
    results = []
    for row in rows:
        key = row["dimension_key"]
        unknown = row["is_unknown"]
        amount = scaled_money(row["delta_net"])
        rank = row["decrease_rank"] if amount < 0 else row["increase_rank"]
        if amount == 0 or rank not in (1, 2, 3):
            raise BriefError("invalid_contribution", "A ranked contribution has inconsistent amount or rank.")
        results.append({
            "ref": f"{view}/{week}/{int(unknown)}/{quote(key, safe='')}", "kind": f"{dimension}_change",
            "dimension_key": key, "is_unknown": unknown, "rank": rank,
            "value": str(amount), "unit": "GBP_scaled", "direction": direction(amount),
            "source": source(view, week, "delta_net", **{key_field: key, f"{key_field}_unknown": unknown}),
        })
    return results


def baseline_evidence(row, week):
    if row is None:
        return None, [], ["baseline_missing"]
    context = {
        "ref": f"cancellation_baseline/{week}/status", "status": row["status"],
        "reason": row["unassessed_reason"], "window_start": str(row["baseline_window_start"]),
        "window_end": str(row["baseline_window_end"]), "source": source("cancellation_baseline", week, "status"),
    }
    units = {
        "invoice_count": "invoice_count", "cancellation_invoice_count": "invoice_count",
        "eligible_baseline_count": "week_count",
    }
    metrics = [
        metric("cancellation_baseline", week, field, row[field], units.get(field, "basis_points"))
        for field in BASELINE_METRICS if row[field] is not None
    ]
    unassessed = row["status"] == "unassessed"
    gaps = ["baseline_unassessed"] if unassessed else []
    required = BASELINE_METRICS[:3] if unassessed else BASELINE_METRICS
    if any(row[field] is None for field in required) or (row["invoice_count"] and row["observed_rate_basis_points"] is None):
        gaps.append("baseline_values_missing")
    return context, metrics, gaps


def invoice_evidence(row, week):
    key = row["invoice_key"]
    return {
        "ref": f"invoice_watchlist/{week}/{quote(key, safe='')}", "invoice_key": key,
        "invoice_id": row["invoice_id"], "rank": row["rank"], "net_units": str(scaled_money(row["invoice_net"])),
        "unit": "GBP_scaled", "transaction_class": row["transaction_class"],
        "source": source("invoice_watchlist", week, "invoice_net", invoice_key=key),
    }


def collect_evidence(db_path, week):
    week_text, prior_text = week.isoformat(), (week - timedelta(days=7)).isoformat()
    try:
        with duckdb.connect(str(db_path), read_only=True, config={"threads": 4}) as db:
            row = unique_row(query(db, "weekly_bridge", week), "weekly_bridge")
            pair, metrics, missing = week_evidence(row, week_text, prior_text)
            contributions = []
            if pair["comparison_eligible"]:
                for dimension in ("product", "country"):
                    items = contribution_evidence(query(db, f"{dimension}_contributions", week), dimension, week_text)
                    contributions.extend(items)
                    if not items:
                        missing.append(f"{dimension}_changes_missing")
                    elif not any(item["direction"] == "negative" for item in items):
                        missing.append(f"no_negative_{dimension}_change")
            baseline, baseline_metrics, baseline_gaps = baseline_evidence(
                unique_row(query(db, "cancellation_baseline", week), "cancellation_baseline"), week_text)
            invoices = [invoice_evidence(row, week_text) for row in query(db, "invoice_watchlist", week)]
    except duckdb.Error:
        raise BriefError("database_evidence", "Cannot read the approved evidence views. Check the database path and run Phases 1–3.") from None
    missing.extend(baseline_gaps)
    if not invoices:
        missing.append("watchlist_empty")
    packet = {
        "schema_version": EVIDENCE_VERSION, "week": week_text, "money_scale": str(10 ** PRICE_SCALE),
        "week_pair": pair, "metrics": metrics + baseline_metrics, "contributions": contributions,
        "baseline": baseline, "invoices": invoices, "missing_evidence": sorted(missing),
    }
    encoded = json.dumps(packet, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    packet["packet_id"] = f"sha256:{sha256(encoded).hexdigest()}"
    return packet
