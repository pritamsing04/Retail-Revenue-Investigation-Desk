"""Build the Phase 1 DuckDB model and its workbook audit."""

import argparse
import fcntl
import hashlib
import os
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from .audit import reconciliation, source_profile, write_json
from .source import stage_workbook


SQL_DIR = Path(__file__).resolve().parent.parent / "sql"
PRICE_SCALE = 18
QUANTITY_SCALE = 4
AUDIT_FILES = (
    "source_profile.json", "reconciliation.json", "exclusion_ledger.csv",
    "invoice_exceptions.csv", "duplicate_groups.csv",
)


def sql_file(name):
    return (SQL_DIR / name).read_text().replace("@PRICE_SCALE@", str(PRICE_SCALE))


def export_csv(db, query, destination):
    db.execute(f"COPY ({query}) TO ? (FORMAT CSV, HEADER TRUE)", [str(destination)])


def build(workbook, db_path, out):
    workbook, db_path, out = (Path(path).resolve() for path in (workbook, db_path, out))
    if not workbook.is_file():
        raise FileNotFoundError(f"Workbook not found: {workbook}")
    if db_path == workbook or db_path == out or db_path in {out / name for name in AUDIT_FILES}:
        raise ValueError("Workbook, database and audit files must have distinct paths")
    if workbook in {out / name for name in AUDIT_FILES}:
        raise ValueError("Workbook path overlaps an audit file")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    for destination in (db_path, *(out / name for name in AUDIT_FILES)):
        if destination.exists() and not destination.is_file():
            raise ValueError(f"Output is not a regular file: {destination}")
    if Path(f"{db_path}.wal").exists():
        raise ValueError(f"Database has an active or unrecovered WAL: {db_path}")

    with TemporaryDirectory(prefix=".retail-build-", dir=db_path.parent) as work_dir, \
            TemporaryDirectory(prefix=".retail-audit-", dir=out) as audit_dir:
        work = Path(work_dir)
        audit = Path(audit_dir)
        staged_rows = work / "source.csv"
        staged_db = work / "desk.duckdb"
        with workbook.open("rb") as stream:
            fingerprint = hashlib.file_digest(stream, "sha256").hexdigest()
        sheets = stage_workbook(workbook, staged_rows, PRICE_SCALE, QUANTITY_SCALE)
        with duckdb.connect(str(staged_db), config={"threads": 4}) as db:
            load_source(db, staged_rows)
            db.execute(sql_file("profile.sql"))
            db.execute(sql_file("overlap.sql"))
            db.execute(sql_file("model.sql"))
            summary = reconciliation(db, sheets, sql_file("checks.sql"))
            profile = source_profile(db, sheets, fingerprint, PRICE_SCALE, QUANTITY_SCALE)
            write_json(audit / "source_profile.json", profile)
            write_json(audit / "reconciliation.json", summary)
            export_csv(db, """
                SELECT * FROM exclusion_ledger ORDER BY source_sheet, source_row
            """, audit / "exclusion_ledger.csv")
            export_csv(db, """
                SELECT p.*, sum(s.source_signed_value) AS source_signed_value,
                    count(t.primary_reason) AS excluded_rows
                FROM invoice_id_profile p JOIN source_rows s USING (invoice_id)
                JOIN line_treatment t USING (source_sheet, source_row)
                WHERE p.timestamps > 1 OR p.weeks > 1 OR p.countries > 1 OR p.classes > 1 OR p.sheets > 1
                GROUP BY ALL ORDER BY p.invoice_id
            """, audit / "invoice_exceptions.csv")
            export_csv(db, """
                SELECT sha256(raw_values::VARCHAR) AS duplicate_group,
                    min(invoice_id) AS invoice_id, count(*) AS rows,
                    count(DISTINCT source_sheet) AS sheets,
                    list(to_json([source_sheet, source_row::VARCHAR])::VARCHAR
                        ORDER BY source_sheet, source_row) AS source_locations,
                    sum(source_signed_value) AS source_signed_value,
                    count(*) FILTER (WHERE primary_reason IS NULL) AS accepted_rows,
                    sum(source_signed_value) FILTER (WHERE primary_reason IS NULL) AS accepted_net_value
                FROM profiled_source JOIN line_treatment USING (source_sheet, source_row)
                WHERE duplicate_group_size > 1
                GROUP BY raw_values ORDER BY duplicate_group
            """, audit / "duplicate_groups.csv")
            db.execute("CHECKPOINT")
        publish(staged_db, db_path, audit, out)
    return summary


def publish(staged_db, db_path, audit, out):
    with ExitStack() as locks:
        for directory in sorted({db_path.parent, out}):
            fd = os.open(directory, os.O_RDONLY)
            locks.callback(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX)
        if Path(f"{db_path}.wal").exists():
            raise ValueError(f"Database has an active or unrecovered WAL: {db_path}")

        backups = audit / "prior"
        backups.mkdir()
        for name in AUDIT_FILES:
            if (out / name).exists() or (out / name).is_symlink():
                os.link(out / name, backups / name, follow_symlinks=False)
        published = []
        try:
            for name in AUDIT_FILES:
                os.replace(audit / name, out / name)
                published.append(name)
            os.replace(staged_db, db_path)
        except OSError:
            for name in published:
                if (backups / name).exists() or (backups / name).is_symlink():
                    os.replace(backups / name, out / name)
                else:
                    (out / name).unlink()
            raise


def load_source(db, staged_rows):
    db.execute("""
        CREATE TABLE source_rows AS
        SELECT source_sheet, source_row::INTEGER AS source_row, raw_values::JSON AS raw_values,
            invoice_id, stock_code, description, quantity::DECIMAL(28, @QUANTITY_SCALE@) AS quantity,
            invoice_timestamp::TIMESTAMP AS invoice_timestamp,
            unit_price::DECIMAL(28, @PRICE_SCALE@) AS unit_price, customer_id, country,
            source_signed_value::DECIMAL(38, @AUDIT_SCALE@) AS source_signed_value, parse_issues
        FROM read_csv(?, all_varchar=true, auto_detect=false, header=true, delim=',',
            quote='"', escape='"', columns={
                'source_sheet':'VARCHAR', 'source_row':'VARCHAR', 'raw_values':'VARCHAR',
                'invoice_id':'VARCHAR', 'stock_code':'VARCHAR', 'description':'VARCHAR',
                'quantity':'VARCHAR', 'invoice_timestamp':'VARCHAR', 'unit_price':'VARCHAR',
                'customer_id':'VARCHAR', 'country':'VARCHAR', 'source_signed_value':'VARCHAR',
                'parse_issues':'VARCHAR'
            })
    """.replace("@QUANTITY_SCALE@", str(QUANTITY_SCALE)).replace("@PRICE_SCALE@", str(PRICE_SCALE))
        .replace("@AUDIT_SCALE@", str(PRICE_SCALE + QUANTITY_SCALE)), [str(staged_rows)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workbook", required=True, type=Path)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    summary = build(args.workbook, args.db, args.out)
    total = summary["source_controls"][-1]
    print(f"{total['source_rows']:,} source rows | {total['accepted_rows']:,} accepted | "
          f"{total['excluded_rows']:,} excluded")
    print(f"Database {args.db} | Audits {args.out}")


if __name__ == "__main__":
    main()
