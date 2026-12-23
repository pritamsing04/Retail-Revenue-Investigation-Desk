"""Query evidence and validate exact control totals before publication."""

import json
from decimal import localcontext


def records(db, sql, parameters=None):
    cursor = db.execute(sql, parameters or [])
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def write_json(path, value):
    path.write_text(json.dumps(value, default=str, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")


def source_profile(db, sheets, workbook_sha256, price_scale, quantity_scale):
    for sheet in sheets:
        sheet.update(records(db, """
            SELECT count(*) AS staged_rows, min(invoice_timestamp) AS first_timestamp,
                max(invoice_timestamp) AS last_timestamp,
                count(*) FILTER (WHERE invoice_id IS NULL) AS null_invoice_ids,
                count(*) FILTER (WHERE stock_code IS NULL) AS null_stock_codes,
                count(*) FILTER (WHERE customer_id IS NULL) AS null_customer_ids,
                count(*) FILTER (WHERE country IS NULL) AS null_countries,
                count(*) FILTER (WHERE description IS NULL) AS null_descriptions,
                count(*) FILTER (WHERE quantity IS NULL) AS null_parsed_quantities,
                count(*) FILTER (WHERE unit_price IS NULL) AS null_parsed_prices,
                count(*) FILTER (WHERE invoice_timestamp IS NULL) AS null_parsed_timestamps
            FROM source_rows WHERE source_sheet = ?
        """, [sheet["sheet"]])[0])
    return {
        "workbook_sha256": workbook_sha256,
        "price_scale": price_scale,
        "quantity_audit_scale": quantity_scale,
        "sheets": sheets,
        "typed_source_nulls": records(db, """
            SELECT source_sheet, f.key AS field, count(*) AS missing_rows
            FROM source_rows, LATERAL json_each(raw_values, '$.fields') f
            WHERE json_type(f.value, '$.value') = 'NULL'
            GROUP BY ALL ORDER BY 1, 2
        """),
        "identifier_formats": records(db, """
            WITH ids AS (
                SELECT source_sheet, invoice_id, stock_code, customer_id FROM source_rows
            )
            SELECT source_sheet, field, regexp_replace(regexp_replace(identifier, '[0-9]', '9', 'g'),
                '[A-Za-z]', 'A', 'g') AS format, count(*) AS rows, min(identifier) AS example
            FROM (UNPIVOT ids ON invoice_id, stock_code, customer_id INTO NAME field VALUE identifier)
            GROUP BY ALL ORDER BY 1, 2, 4 DESC, 3
        """),
        "sign_crosstab": records(db, """
            SELECT source_sheet, invoice_prefix, sign(quantity) AS quantity_sign, sign(unit_price) AS price_sign,
                count(*) AS rows, count(source_signed_value) AS valued_rows,
                sum(source_signed_value) AS signed_value
            FROM profiled_source GROUP BY ALL ORDER BY 1, 2 NULLS FIRST, 3 NULLS FIRST, 4 NULLS FIRST
        """),
        "observed_precision_and_capacity": records(db, """
            SELECT source_sheet,
                max(length(split_part(rtrim(unit_price::VARCHAR, '0'), '.', 2))) AS max_price_scale,
                max(abs(unit_price)) AS max_absolute_price, max(abs(quantity)) AS max_absolute_quantity,
                sum(abs(source_signed_value)) AS absolute_value_sum
            FROM source_rows GROUP BY ALL ORDER BY 1
        """),
        "duplicates": records(db, """
            WITH ranked AS (
                SELECT s.*, t.primary_reason,
                    row_number() OVER (PARTITION BY raw_values ORDER BY source_sheet, source_row) AS copy,
                    row_number() OVER (PARTITION BY raw_values
                        ORDER BY (t.primary_reason IS NOT NULL), source_sheet, source_row) AS accepted_copy
                FROM profiled_source s JOIN line_treatment t USING (source_sheet, source_row)
            )
            SELECT count(*) FILTER (WHERE duplicate_group_size > 1 AND copy = 1) AS groups,
                count(*) FILTER (WHERE duplicate_group_size > 1) AS flagged_rows,
                count(*) FILTER (WHERE copy > 1) AS additional_rows,
                sum(source_signed_value) FILTER (WHERE copy > 1) AS additional_source_signed_value,
                count(*) FILTER (WHERE accepted_copy > 1 AND primary_reason IS NULL) AS additional_accepted_rows,
                sum(source_signed_value) FILTER (WHERE accepted_copy > 1 AND primary_reason IS NULL)
                    AS additional_accepted_net_value
            FROM ranked
        """),
        "invoice_id_conflicts": records(db, """
            SELECT count(*) AS normalized_ids, count(*) FILTER (WHERE timestamps > 1) AS time_conflicts,
                count(*) FILTER (WHERE weeks > 1) AS week_conflicts,
                count(*) FILTER (WHERE countries > 1) AS country_conflicts,
                count(*) FILTER (WHERE classes > 1) AS class_conflicts,
                count(*) FILTER (WHERE sheets > 1) AS cross_sheet_ids,
                count(*) FILTER (WHERE sheets > 1 AND timestamps = 1 AND countries = 1)
                    AS cross_sheet_same_timestamp_country_ids
            FROM invoice_id_profile
        """),
        "matched_overlap_blocks": records(db, """
            SELECT b.*, min(s.invoice_timestamp) AS first_timestamp, max(s.invoice_timestamp) AS last_timestamp,
                sum(s.source_signed_value) AS copied_signed_value
            FROM sheet_overlap_blocks b JOIN source_rows s
                ON s.source_sheet = b.copied_sheet AND s.source_row BETWEEN b.copied_start AND b.copied_end
            GROUP BY ALL ORDER BY b.kept_sheet, b.copied_sheet
        """),
        "invoice_timestamp_conflict_spans": records(db, """
            SELECT date_diff('second', first_timestamp, last_timestamp) AS span_seconds,
                count(*) AS invoice_ids, sum(source_lines) AS source_lines
            FROM invoice_id_profile WHERE timestamps > 1 GROUP BY 1 ORDER BY 1
        """),
        "stock_code_treatment": records(db, """
            SELECT stock_code, transaction_class, count(*) AS line_count,
                sum(gross_sales) AS gross_sales, sum(cancellation_value) AS cancellation_value,
                sum(net_value) AS net_value, min(description) AS example_description
            FROM transaction_lines
            WHERE NOT regexp_full_match(stock_code, '[0-9]{5}[A-Z]*')
            GROUP BY ALL ORDER BY 1, 2
        """),
        "retained_unknown_dimensions": records(db, """
            SELECT count(*) FILTER (WHERE customer_id IS NULL) AS missing_customer_lines,
                sum(net_value) FILTER (WHERE customer_id IS NULL) AS missing_customer_net_value,
                count(*) FILTER (WHERE stock_code_unknown) AS unknown_stock_lines,
                sum(net_value) FILTER (WHERE stock_code_unknown) AS unknown_stock_net_value,
                count(*) FILTER (WHERE country_unknown) AS unknown_country_lines,
                sum(net_value) FILTER (WHERE country_unknown) AS unknown_country_net_value
            FROM transaction_lines
        """),
    }


def reconciliation(db, sheets, checks_sql):
    checks = {row["check_name"]: row["failures"] for row in records(db, checks_sql)}
    controls = records(db, """
        SELECT source_sheet, count(*) AS source_rows,
            count(*) FILTER (WHERE primary_reason IS NULL) AS accepted_rows,
            count(primary_reason) AS excluded_rows,
            count(*) FILTER (WHERE source_signed_value IS NULL) AS unvalued_rows,
            count(*) FILTER (WHERE source_signed_value IS NULL AND primary_reason IS NULL) AS accepted_unvalued_rows,
            count(*) FILTER (WHERE source_signed_value IS NULL AND primary_reason IS NOT NULL) AS excluded_unvalued_rows,
            coalesce(sum(source_signed_value), 0) AS source_signed_value,
            coalesce(sum(source_signed_value) FILTER (WHERE primary_reason IS NULL), 0) AS accepted_signed_value,
            coalesce(sum(source_signed_value) FILTER (WHERE primary_reason IS NOT NULL), 0) AS excluded_signed_value
        FROM source_rows JOIN line_treatment USING (source_sheet, source_row)
        GROUP BY GROUPING SETS ((source_sheet), ()) ORDER BY source_sheet NULLS LAST
    """)
    expected = {sheet["sheet"]: sheet["observed_rows"] for sheet in sheets}
    controls = [row for row in controls if row["source_sheet"] is None or row["source_rows"]]
    for name in sorted(expected.keys() - {row["source_sheet"] for row in controls}):
        zero = dict.fromkeys(controls[-1], 0)
        controls.insert(-1, dict(zero, source_sheet=name))
    rollups = records(db, """
        SELECT 'line' AS grain, count(*) AS grain_rows, count(*) AS line_count,
            count(DISTINCT invoice_key) AS invoice_count,
            sum(gross_sales) AS gross_sales, sum(cancellation_value) AS cancellation_value, sum(net_value) AS net_value
        FROM transaction_lines
        UNION ALL SELECT 'invoice', count(*), coalesce(sum(line_count), 0), count(*),
            sum(gross_sales), sum(cancellation_value), sum(net_value) FROM invoice_summary
        UNION ALL SELECT 'week', count(*), coalesce(sum(line_count), 0), coalesce(sum(invoice_count), 0),
            sum(gross_sales), sum(cancellation_value), sum(net_value) FROM weekly_metrics
    """)
    with localcontext() as context:
        context.prec = 80
        checks["source_counts_and_value"] = sum(
            row["source_rows"] != expected.get(row["source_sheet"], sum(expected.values()))
            or row["source_rows"] != row["accepted_rows"] + row["excluded_rows"]
            or row["unvalued_rows"] != row["excluded_unvalued_rows"]
            or row["accepted_unvalued_rows"] != 0
            or row["source_signed_value"] != row["accepted_signed_value"] + row["excluded_signed_value"]
            for row in controls
        )
    total = controls[-1]
    line = rollups[0]
    checks["accepted_totals"] = int(
        total["accepted_rows"] != line["line_count"]
        or total["accepted_signed_value"] != (line["net_value"] or 0)
    )
    checks["rollup_totals"] = sum(
        (row[key] or 0) != (line[key] or 0)
        for row in rollups[1:] for key in ("line_count", "invoice_count", "gross_sales", "cancellation_value", "net_value")
    )
    if any(checks.values()):
        raise ValueError(f"Acceptance checks failed: { {name: n for name, n in checks.items() if n} }")
    return {
        "source_controls": controls, "rollups": rollups, "check_failures": checks,
        "primary_reasons": records(db, """
            SELECT primary_reason, count(*) AS rows, count(source_signed_value) AS valued_rows,
                count(*) - count(source_signed_value) AS unvalued_rows,
                sum(source_signed_value) AS signed_value
            FROM exclusion_ledger GROUP BY 1 ORDER BY 1
        """),
        "exclusion_examples": records(db, """
            SELECT source_sheet, source_row, invoice_id, stock_code, quantity, unit_price,
                source_signed_value, primary_reason, issues,
                raw_values->>'$.fields.description.value' AS description
            FROM exclusion_ledger
            QUALIFY row_number() OVER (PARTITION BY primary_reason ORDER BY source_sheet, source_row) <= 3
            ORDER BY primary_reason, source_sheet, source_row
        """),
        "overlapping_issues": records(db, """
            SELECT issue, count(*) AS rows, sum(source_signed_value) AS signed_value
            FROM exclusion_ledger, unnest(issues) AS u(issue) GROUP BY 1 ORDER BY 1
        """),
    }
