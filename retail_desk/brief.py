"""Create and publish a validated investigation brief from approved evidence."""

import argparse
import fcntl
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from html import escape
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from jsonschema import Draft202012Validator, FormatChecker

from .audit import write_json
from .brief_evidence import BriefError, MISSING_LABELS, collect_evidence, parse_week
from .brief_provider import allowed_claim, allowed_invoice, fixture_response, openai_response


SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"
MANAGED_FILES = ("evidence.json", "response.json", "brief.md")
KPI_LABELS = {
    "current_gross_sales": "Recorded current gross sales", "current_cancellation_value": "Recorded current cancellation value",
    "current_net_value": "Recorded current net", "prior_gross_sales": "Recorded prior gross sales",
    "prior_cancellation_value": "Recorded prior cancellation value", "prior_net_value": "Recorded prior net",
    "delta_net": "Net change", "net_change_basis_points": "Net change percentage",
}
BASELINE_LABELS = {
    "invoice_count": "Target invoice count", "cancellation_invoice_count": "Cancellation invoice count",
    "eligible_baseline_count": "Qualifying historical weeks", "observed_rate_basis_points": "Observed cancellation invoice rate",
    "baseline_median_basis_points": "Historical median rate", "baseline_mad_basis_points": "Historical median absolute deviation",
    "baseline_threshold_basis_points": "Screening threshold",
}
BASELINE_REASON = {
    "target_ineligible_coverage": "target week is ineligible under the coverage rule",
    "target_below_100_invoices": "target week has fewer than 100 invoices",
    "insufficient_baseline_weeks": "fewer than six historical weeks qualified",
    "zero_baseline_mad": "historical median absolute deviation is zero",
}
COVERAGE_LABELS = {
    "eligible": "eligible under the coverage rule", "partial_boundary": "partial workbook boundary",
    "possible_coverage_gap": "possible coverage gap",
    "partial_boundary_and_possible_gap": "partial workbook boundary and possible coverage gap",
    "missing_week": "no audited week row",
}


def load_schema(name):
    return json.loads((SCHEMA_DIR / f"brief_{name}.v1.json").read_text(encoding="utf-8"))


def check_schema(schema, data, name):
    error = next(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(data), None)
    if error:
        # Error messages and unrecognized keys may contain arbitrary provider text.
        raise BriefError(f"{name}_schema", f"{name.capitalize()} failed schema validation ({error.validator}).")


def validate_response(packet, response, schema=None):
    check_schema(schema or load_schema("response"), response, "response")
    if response["week"] != packet["week"] or response["packet_id"] != packet["packet_id"]:
        raise BriefError("unsupported_scope", "The response week or evidence packet ID does not match.")
    if set(response["missing_evidence"]) != set(packet["missing_evidence"]):
        raise BriefError("missing_coverage", "The response must echo every packet omission exactly.")

    expected = {item["ref"]: allowed_claim(item) for item in packet["metrics"] + packet["contributions"]}
    accepted = validate_citations(response["claims"], expected, "claim")
    required = {item["ref"] for item in packet["metrics"]}
    required.update(item["ref"] for item in packet["contributions"]
                    if item["direction"] == "negative" and item["rank"] == 1)
    if required - accepted:
        raise BriefError("missing_claim", "The response omitted a required metric or leading negative contribution.")

    allowed = {item["ref"]: allowed_invoice(item) for item in packet["invoices"]}
    cited_invoices = validate_citations(response["invoices"], allowed, "invoice")
    if allowed and not cited_invoices:
        raise BriefError("missing_invoice", "The response must cite at least one watchlist invoice when available.")
    # Publish in evidence order so provider ordering cannot alter presentation.
    return {
        **response, "claims": [item for ref, item in expected.items() if ref in accepted],
        "invoices": [item for ref, item in allowed.items() if ref in cited_invoices],
        "missing_evidence": packet["missing_evidence"],
    }


def validate_citations(items, available, label):
    seen = set()
    for item in items:
        ref = item["ref"]
        if ref in seen or available.get(ref) != item:
            raise BriefError(f"unsupported_{label}",
                             f"The response contains a duplicate or unsupported {label} citation. "
                             "Check the exact reference, kind, value, unit, rank and key.")
        seen.add(ref)
    return seen


def safe_text(value):
    cleaned = escape(str(value).replace("\r", " ").replace("\n", " "), quote=False)
    return re.sub(r"([\\`*_{}\[\]()#+.!|~])", r"\\\1", cleaned)


def cite(item):
    return f"[`{item['ref']}`]"


def value_text(value, unit, scale):
    if unit == "GBP_scaled":
        with localcontext() as context:
            context.prec = 80
            number = Decimal(value) / scale
            return f"{'-' if number < 0 else ''}£{abs(number):,.2f}"
    if unit == "basis_points":
        return f"{Decimal(value) / 100:.2f}%"
    return f"{int(value):,}"


def render(packet, validated, mode):
    claims = {item["kind"]: item for item in validated["claims"] if "dimension_key" not in item}
    pair = packet["week_pair"]
    scale = int(packet["money_scale"])
    lines = [
        f"# Retail revenue investigation · {packet['week']}", "",
        "**Fixture mode · Offline response adapter**" if mode == "fixture" else "**Live mode · Validated structured response**",
        "", f"Week pair {pair['prior_week']} → {packet['week']}. Packet `{packet['packet_id']}`.",
        "GBP display is rounded to pennies. Evidence and response retain the exact integer units.", "",
    ]
    if not pair["comparison_eligible"]:
        current = COVERAGE_LABELS.get(pair["coverage_reason"], "no audited week row")
        prior = COVERAGE_LABELS.get(pair["prior_coverage_reason"])
        prior_note = (
            f"Coverage for the exact prior Monday is recorded as {prior}."
            if prior else "The bridge did not supply coverage for the exact prior Monday."
        )
        lines.extend([
            f"**Comparison unavailable.** Coverage for the selected week is recorded as {current}. "
            f"{prior_note} {cite(pair)}", "",
        ])

    def bullet(label, item):
        return f"- {label} {value_text(item['value'], item['unit'], scale)} {cite(item)}"

    lines.extend(["## KPI change", ""])
    lines.extend(bullet(label, claims[kind]) for kind, label in KPI_LABELS.items() if kind in claims)
    if not any(kind in claims for kind in KPI_LABELS):
        lines.append("No approved weekly KPI evidence is available.")
    lines.extend(["", "## Bridge", ""])
    if "delta_gross" in claims:
        lines.append(bullet("Gross change", claims["delta_gross"]))
    if "delta_cancellation" in claims and "cancellation_effect" in claims:
        delta, effect = claims["delta_cancellation"], claims["cancellation_effect"]
        change = int(delta["value"])
        amount = value_text(str(abs(change)), "GBP_scaled", scale)
        if change > 0:
            sentence = f"Cancellation value increased by {amount}, reducing weekly net change by {amount}."
        elif change < 0:
            sentence = f"Cancellation value decreased by {amount}, increasing weekly net change by {amount}."
        else:
            sentence = "Cancellation value was unchanged, with zero effect on weekly net change."
        lines.append(f"- {sentence} {cite(delta)} {cite(effect)}")
    else:
        if "delta_cancellation" in claims:
            lines.append(bullet("Cancellation value change", claims["delta_cancellation"]))
        if "cancellation_effect" in claims:
            lines.append(bullet("Signed cancellation effect", claims["cancellation_effect"]))
    if not any(kind in claims for kind in ("delta_gross", "delta_cancellation", "cancellation_effect")):
        lines.append("No approved bridge effects are available.")

    lines.extend(["", "## Main contributors", ""])
    contributors = [item for item in validated["claims"] if "dimension_key" in item]
    for item in contributors:
        dimension = "Product" if item["kind"] == "product_change" else "Country"
        key = safe_text(item["dimension_key"])
        if item["is_unknown"]:
            key += " (Unknown bucket)"
        movement = "decrease" if item["direction"] == "negative" else "increase"
        lines.append(bullet(f"{dimension} {key}, {movement} rank {item['rank']}", item))
    if contributors:
        lines.extend(["", "Product and country rank the observed changes independently. These rankings describe where value moved."])
    else:
        lines.append("No approved ranked product or country contributions are available.")

    lines.extend(["", "## Cancellation baseline", ""])
    baseline = packet["baseline"]
    if baseline:
        status = baseline["status"].replace("_", " ").capitalize()
        if baseline["reason"]:
            status += f" because the {BASELINE_REASON[baseline['reason']]}"
        lines.append(f"{status}. Historical window {baseline['window_start']} to {baseline['window_end']} {cite(baseline)}.")
        lines.append("")
        lines.extend(bullet(label, claims[kind]) for kind, label in BASELINE_LABELS.items() if kind in claims)
    else:
        lines.append("No baseline row is available for this week.")

    lines.extend(["", "## Invoice review leads", ""])
    for invoice in validated["invoices"]:
        net = value_text(invoice["net_units"], invoice["unit"], scale)
        lines.append(f"- Review lead rank {invoice['rank']}, invoice ID {safe_text(invoice['invoice_id'])}, "
                     f"Power BI key {safe_text(invoice['invoice_key'])}, net {net} {cite(invoice)}.")
    if not validated["invoices"]:
        lines.append("No eligible watchlist invoice is available.")

    lines.extend(["", "## Evidence gaps", ""])
    lines.extend(f"- `{code}` {MISSING_LABELS[code]}" for code in validated["missing_evidence"])
    if not validated["missing_evidence"]:
        lines.append("No omissions under this packet policy.")

    all_items = [pair, *packet["metrics"], *packet["contributions"], *packet["invoices"]]
    if baseline:
        all_items.append(baseline)
    used = {item["ref"] for item in validated["claims"] + validated["invoices"]} | {pair["ref"]}
    if baseline:
        used.add(baseline["ref"])
    lines.extend(["", "## Provenance", ""])
    for item in all_items:
        if item["ref"] in used:
            provenance = item["source"]
            key = ", ".join(f"{field}={safe_text(value)}" for field, value in provenance["key"].items())
            lines.append(f"- {cite(item)} `{provenance['view']}.{provenance['field']}` keyed by {key}.")
    return "\n".join(lines) + "\n"


def generate(db_path, week_text, out, mode="fixture", provider="openai", model=None, timeout=30):
    out = Path(out).resolve()
    db_path = Path(db_path).resolve()
    if db_path in {out / name for name in (*MANAGED_FILES, "run_status.json")}:
        raise BriefError("output_conflict", "The output directory would replace the source database.")
    out.mkdir(parents=True, exist_ok=True)
    fd = os.open(out, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        return publish_run(db_path, week_text, out, mode, provider, model, timeout)
    finally:
        os.close(fd)


def publish_run(db_path, week_text, out, mode, provider, model, timeout):
    with TemporaryDirectory(prefix=".retail-brief-", dir=out) as temp:
        staged = Path(temp)
        status = {"mode": mode, "status": "running"}
        if mode == "live":
            status["run_date_utc"] = datetime.now(timezone.utc).date().isoformat()

        def publish_status():
            write_json(staged / "run_status.json", status)
            os.replace(staged / "run_status.json", out / "run_status.json")

        publish_status()
        for name in MANAGED_FILES:
            (out / name).unlink(missing_ok=True)
        try:
            week = parse_week(week_text)
            status["week"] = week.isoformat()
            packet = collect_evidence(db_path, week)
            check_schema(load_schema("evidence"), packet, "evidence")
            schema = load_schema("response")
            if mode == "fixture":
                raw = fixture_response(packet)
            elif mode == "live":
                raw = openai_response(packet, schema, provider, model, timeout)
                status.update({"provider": provider, "model": model})
            else:
                raise BriefError("invalid_mode", "Select fixture or live mode.")
            validated = validate_response(packet, raw, schema)
            write_json(staged / "evidence.json", packet)
            write_json(staged / "response.json", validated)
            (staged / "brief.md").write_text(render(packet, validated, mode), encoding="utf-8")
            for name in MANAGED_FILES:
                os.replace(staged / name, out / name)
            status.update({
                "status": "limited" if packet["missing_evidence"] else "complete",
                "packet_id": packet["packet_id"], "missing_evidence": packet["missing_evidence"],
            })
            publish_status()
        except (BriefError, OSError) as error:
            for name in MANAGED_FILES:
                (out / name).unlink(missing_ok=True)
            status.update({"status": "failed", "error_code": getattr(error, "code", "output_error")})
            publish_status()
            raise
    return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--week", required=True)
    parser.add_argument("--mode", choices=("fixture", "live"), required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--provider", default=os.getenv("RETAIL_BRIEF_PROVIDER", "openai"))
    parser.add_argument("--model", default=os.getenv("RETAIL_BRIEF_MODEL"))
    parser.add_argument("--timeout", type=float, default=30)
    args = parser.parse_args()
    try:
        status = generate(args.db, args.week, args.out, args.mode, args.provider, args.model, args.timeout)
    except BriefError as error:
        parser.exit(1, f"{error.code}: {error}\n")
    except OSError:
        parser.exit(1, "output_error: Check that the output directory is writable and has free space.\n")
    print(f"{status['status']} {args.mode} brief | {status['week']} | {args.out}")


if __name__ == "__main__":
    main()
