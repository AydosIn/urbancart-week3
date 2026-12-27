"""T4: read one POS file into valid rows and rejects."""
from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Iterator

from . import parsing


@dataclass
class Batch:
    """The result of reading one POS file (given: don't change it)."""
    file_name: str
    rows: list[dict] = field(default_factory=list)       # valid, de-duplicated lines
    rejects: list[tuple[int, str]] = field(default_factory=list)   # (line_number, reason)
    rows_read: int = 0
    duplicates: int = 0


def load_catalog(landing_dir) -> dict[str, str]:
    """sku -> unit ('pcs' or 'kg'). Given."""
    with open(Path(landing_dir) / "catalog" / "products.csv", newline="", encoding="utf-8") as f:
        return {r["sku"].strip().upper(): r["unit"].strip() for r in csv.DictReader(f)}


class RejectedRow(Exception):
    """A data row that breaks a rule; the message is the reject reason."""


def _data_rows(path) -> Iterator[tuple[int, dict[str, str]]]:
    """(line number, {column: text}) for every data row of a POS file, whatever its firmware."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        delimiter = ";" if ";" in f.readline() else ","
        f.seek(0)
        reader = csv.reader(f, delimiter=delimiter)
        header = [name.strip() for name in next(reader, [])]
        previous_line = reader.line_num
        for values in reader:
            # The line the row starts on (a quoted value may span several lines).
            line_number, previous_line = previous_line + 1, reader.line_num
            if not values:                                  # an empty line is not a data row
                continue
            values += [""] * (len(header) - len(values))    # a cut-off row: missing values are empty
            yield line_number, dict(zip(header, values))


def _parse_row(raw: dict[str, str], business_date: dt.date, catalog: dict[str, str]) -> dict:
    """Validate one row in the order of DATASET.md §2; RejectedRow has the first reason that applies."""
    try:
        sold_at = parsing.parse_sold_at(raw["sold_at"])
    except ValueError:
        raise RejectedRow("BAD_TIMESTAMP") from None
    try:
        right_day = parsing.business_date_of(sold_at) == business_date
    except OverflowError:                                   # 0001-01-01 00:00:00, an unset POS clock
        right_day = False
    if not right_day:
        raise RejectedRow("WRONG_DATE")
    sku = "".join(raw["sku"].split()).upper()
    if sku not in catalog:
        raise RejectedRow("UNKNOWN_SKU")
    try:
        qty = parsing.parse_qty(raw["qty"], catalog[sku])
    except ValueError:
        raise RejectedRow("BAD_QTY") from None
    try:
        unit_price = parsing.parse_price(raw["unit_price"])
    except ValueError:
        raise RejectedRow("BAD_PRICE") from None
    try:
        discount = parsing.parse_discount(raw["discount"])
    except ValueError:
        raise RejectedRow("BAD_DISCOUNT") from None

    return {
        "receipt_id": raw["receipt_id"],
        "line_no": int(raw["line_no"]),
        "sold_at": sold_at,
        "sku": sku,
        "qty": qty,
        "unit_price": unit_price,
        "discount": discount,
        "amount": (qty * unit_price * (1 - discount)).quantize(Decimal("0.01"), ROUND_HALF_UP),
        "payment": raw["payment"].upper(),
    }


def read_sales_file(path, business_date: dt.date, catalog: dict[str, str]) -> Batch:
    """T4. Read one POS file: valid de-duplicated rows, rejects with line numbers (DATASET.md §2)."""
    batch = Batch(file_name=Path(path).name)
    seen: set[tuple[str, int]] = set()
    for line_number, raw in _data_rows(path):
        batch.rows_read += 1
        try:
            row = _parse_row(raw, business_date, catalog)
        except RejectedRow as rejected:
            batch.rejects.append((line_number, str(rejected)))
            continue
        key = (row["receipt_id"], row["line_no"])
        if key in seen:                 # only valid rows get here, so a reject never hides a good line
            batch.duplicates += 1
            continue
        seen.add(key)
        batch.rows.append(row)
    return batch
