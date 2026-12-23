"""Generate the synthetic workbook used for the reproducible portfolio demo."""

import argparse
from datetime import date, datetime, time, timedelta
from pathlib import Path

from openpyxl import Workbook


START = date(2020, 1, 6)
HEADERS = ("Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country")


def write_workbook(path, complete=True):
    workbook = Workbook()
    lines = workbook.active
    lines.title = "Fixture"
    lines.append(HEADERS)
    weeks = range(-1, 11) if complete else range(3)
    for week in weeks:
        for index in range(28):
            day = index % (7 if complete and week in range(10) else 6)
            timestamp = datetime.combine(START + timedelta(weeks=week, days=day), time(12))
            key = f"{200000 + (week + 1) * 100 + index:06d}"
            price = 2 if week in (7, 9) else 1
            quantity = 1 + index % 4
            lines.append((key, "00101", "Fixture item", quantity, timestamp, price, "00001", "UK"))
        lines.append((f"C{210000 + week:06d}", "00101", "Fixture credit", -1,
                      timestamp, 1, "00001", "UK"))
    workbook.save(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.exists():
        parser.error("The fixture path already exists. Choose a new output path.")
    write_workbook(args.out)
    print(f"Synthetic test workbook: {args.out}")


if __name__ == "__main__":
    main()
