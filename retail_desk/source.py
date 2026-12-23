"""Read typed Excel rows and stage them with source coordinates."""

import csv
import json
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation, localcontext

from openpyxl import load_workbook
from openpyxl.styles.numbers import BUILTIN_FORMATS
from openpyxl.worksheet._reader import WorkSheetParser


HEADERS = {
    "invoice_id": ("Invoice", "InvoiceNo"),
    "stock_code": ("StockCode",),
    "description": ("Description",),
    "quantity": ("Quantity",),
    "invoice_timestamp": ("InvoiceDate",),
    "unit_price": ("Price", "UnitPrice"),
    "customer_id": ("Customer ID", "CustomerID"),
    "country": ("Country",),
}
STAGE_COLUMNS = (
    "source_sheet", "source_row", "raw_values", "invoice_id", "stock_code",
    "description", "quantity", "invoice_timestamp", "unit_price",
    "customer_id", "country", "source_signed_value", "parse_issues",
)
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


class ExactWorksheetParser(WorkSheetParser):
    """Keep the OOXML decimal for numeric cells after Excel date decoding."""

    def parse_cell(self, element):
        cell = super().parse_cell(element)
        if cell["data_type"] == "n" and cell["value"] is not None:
            cell["value"] = Decimal(element.findtext(
                "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}v"
            ))
        return cell


def raw_cell(cell):
    value = cell["value"]
    if isinstance(value, Decimal):
        value = str(value)
    elif hasattr(value, "isoformat"):
        value = value.isoformat()
    elif cell["data_type"] == "d" and value is not None:
        value = str(value)
    return {"type": cell["data_type"], "value": value, "style": cell["style_id"]}


def identifier(cell, workbook):
    value = cell["value"]
    if isinstance(value, Decimal) and value == value.to_integral_value():
        number_format_id = workbook._cell_styles[cell["style_id"]].numFmtId
        if number_format_id >= 164:
            number_format = workbook._number_formats[number_format_id - 164]
        else:
            number_format = BUILTIN_FORMATS.get(number_format_id, "")
        result = str(int(value))
        if re.fullmatch(r"0+", number_format):
            result = result.zfill(len(number_format))
        return result
    return clean_text(value)


def clean_text(value):
    return None if value is None else str(value).strip() or None


def numeric(cell):
    value = cell["value"]
    if isinstance(value, Decimal):
        return value
    if isinstance(value, str) and NUMBER.fullmatch(value.strip()):
        try:
            return Decimal(value.strip())
        except InvalidOperation:
            pass
    return None


def timestamp(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    if isinstance(value, datetime) and value.tzinfo is None:
        return value
    return None


def fixed(value, scale, location, field):
    if value is None:
        return None
    if not value.is_finite() or value.adjusted() >= 28 - scale:
        raise ValueError(f"{location}: {field} exceeds DECIMAL(28,{scale}) capacity")
    if value != value.quantize(Decimal(1).scaleb(-scale)):
        raise ValueError(f"{location}: {field} exceeds scale {scale}")
    return format(value, "f")


def header_mapping(cells, sheet):
    result = {}
    for field, names in HEADERS.items():
        matches = [index for index, cell in cells.items()
                   if isinstance(cell["value"], str)
                   and cell["value"].strip().casefold() in {name.casefold() for name in names}]
        if len(matches) != 1:
            raise ValueError(f"{sheet}: expected one header for {field}, found {len(matches)}")
        result[field] = {"column": matches[0], "header": cells[matches[0]]["value"]}
    return result


def stage_workbook(path, destination, price_scale, quantity_scale):
    workbook = load_workbook(path, read_only=True, data_only=True)
    sheets = []
    try:
        with destination.open("w", newline="", encoding="utf-8") as stream, localcontext() as context:
            context.prec = 100
            writer = csv.writer(stream)
            writer.writerow(STAGE_COLUMNS)
            absolute_total = Decimal(0)
            for sheet in workbook.worksheets:
                with sheet._get_source() as xml:
                    parser = ExactWorksheetParser(
                        xml, sheet._shared_strings, data_only=True, epoch=workbook.epoch,
                        date_formats=workbook._date_formats,
                        timedelta_formats=workbook._timedelta_formats,
                    )
                    rows = iter(parser.parse())
                    first = next(rows, None)
                    if first is None or first[0] != 1:
                        raise ValueError(f"{sheet.title}: missing header on Excel row 1")
                    mapping = header_mapping({cell["column"]: cell for cell in first[1]}, sheet.title)
                    observed = 0
                    last_row = 1
                    for row_number, cells in rows:
                        last_row = row_number
                        if not any(cell["value"] is not None for cell in cells):
                            continue
                        absolute_total += stage_row(
                            writer, workbook, sheet.title, row_number, cells, mapping,
                            price_scale, quantity_scale,
                        )
                        observed += 1
                    sheets.append({
                        "sheet": sheet.title, "header_mapping": mapping, "observed_rows": observed,
                        "last_xml_row": last_row, "skipped_blank_rows": last_row - 1 - observed,
                    })
            if absolute_total >= Decimal(10) ** (38 - price_scale - quantity_scale):
                raise ValueError("Absolute source-value sum exceeds the reconciliation decimal capacity")
    finally:
        workbook.close()
    return sheets


def stage_row(writer, workbook, sheet, row, cells, mapping, price_scale, quantity_scale):
    by_column = {cell["column"]: cell for cell in cells}
    blank = {"data_type": "n", "value": None, "style_id": 0}
    fields = {name: by_column.get(info["column"], blank) for name, info in mapping.items()}
    raw_values = {
        "fields": {name: raw_cell(cell) for name, cell in fields.items()},
        "other_columns": {cell["column"]: raw_cell(cell) for cell in cells
                          if cell["column"] not in {info["column"] for info in mapping.values()}
                          and cell["value"] is not None},
    }
    invoice = identifier(fields["invoice_id"], workbook)
    stock = identifier(fields["stock_code"], workbook)
    customer = identifier(fields["customer_id"], workbook)
    quantity = numeric(fields["quantity"])
    price = numeric(fields["unit_price"])
    location = f"{sheet} row {row}"
    quantity_text = fixed(quantity, quantity_scale, location, "quantity")
    price_text = fixed(price, price_scale, location, "unit price")
    amount = None if quantity is None or price is None else quantity * price
    issues = []
    for name, parsed in (("quantity", quantity), ("price", price)):
        if parsed is None:
            field = "unit_price" if name == "price" else name
            prefix = "missing" if fields[field]["value"] is None else "unparseable"
            issues.append(f"{prefix}_{name}")
    writer.writerow((
        sheet, row, json.dumps(raw_values, ensure_ascii=False, separators=(",", ":")),
        invoice.upper() if invoice else None, stock.upper() if stock else None,
        clean_text(fields["description"]["value"]), quantity_text,
        timestamp(fields["invoice_timestamp"]["value"]), price_text, customer,
        clean_text(fields["country"]["value"]), format(amount, "f") if amount is not None else None,
        "|".join(issues),
    ))
    return abs(amount) if amount is not None else Decimal(0)
