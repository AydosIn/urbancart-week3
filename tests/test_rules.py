"""Edge cases of the rules in DATASET.md, on small made-up data. The database tests need
URBANCART_TEST_DSN (see test_examples.py): they WIPE the `urbancart` schema of that database."""
import datetime as dt
import os
from decimal import Decimal
from pathlib import Path

import pytest

from urbancart import files, parsing, report, transform, warehouse

D = dt.date.fromisoformat
DAY = D("2027-03-10")
CATALOG = {"SKU-1": "pcs", "SKU-2": "kg"}
HEADER = "receipt_id,line_no,sold_at,sku,qty,unit_price,discount,payment\n"


def put(landing, name, text="x\n", day=DAY):
    path = landing / "sales" / day.isoformat() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_list_sales_files(tmp_path):
    for name in ("S01.csv", "S01_v2.csv", "s01_V10.CSV", "S01_v11.csv.part", "s05.csv", "README.txt",
                 ".DS_Store", "S06_old.csv", "S07.csv.part", "xS08.csv"):
        put(tmp_path, name)
    put(tmp_path, "S05_v2.csv", "")          # empty: version 1 still counts
    put(tmp_path, "S09.csv", "")
    found = files.list_sales_files(tmp_path, DAY)
    assert {s: p.name for s, p in found.items()} == {"S01": "s01_V10.CSV", "S05": "s05.csv"}
    assert files.list_sales_files(tmp_path, D("2027-03-11")) == {}


def test_expected_and_ready(tmp_path):
    (tmp_path / "stores.csv").write_text(
        "store_id,name,city,opened_on,closed_on\nS03,c,x,2027-03-10,\nS02,b,x,2020-01-01,2027-03-10\n"
        "S01,a,x,2020-01-01,2027-03-11\nS04,d,x,2027-03-11,\n")
    assert files.expected_stores(tmp_path, DAY) == ["S01", "S03"]
    put(tmp_path, "S01.csv")
    put(tmp_path, "S02.csv")                 # closed: doesn't count
    assert files.sales_ready(tmp_path, DAY, 0.5) is True
    assert files.sales_ready(tmp_path, DAY, 0.51) is False
    assert files.sales_ready(tmp_path, D("2019-01-01"), 1.0) is True


@pytest.mark.parametrize("text", [
    "", "yesterday", "2026-12-05", "2026-13-05 10:00:00", "2026-12-05 25:00:00", "05.13.2026 10:00:00",
    "2026-12-05 10:00", "2026-12-05T10:00:00+24:00", "2026-12-05T10:00:00+05:60", "5.12.2026 10:00:00",
    "9999-12-31T23:59:59Z"])
def test_bad_timestamps(text):
    with pytest.raises(ValueError):
        parsing.parse_sold_at(text)


def test_offsets_and_business_day():
    assert parsing.parse_sold_at("2026-12-05T23:30:00-03:30").isoformat() == "2026-12-06T08:00:00+05:00"
    assert parsing.business_date_of(parsing.parse_sold_at("2026-12-05T22:59:59Z")) == D("2026-12-05")
    assert parsing.business_date_of(parsing.parse_sold_at("2026-12-05T23:00:00Z")) == D("2026-12-06")


@pytest.mark.parametrize("text", ["", "-", "abc", " 1", "1 ", "1\n", "1 000", "1,000.5", "+1", ".5", "5.", "1e3", "NaN", "٣"])
def test_bad_numbers(text):
    with pytest.raises(ValueError):
        parsing.parse_decimal(text)


def test_discounts():
    assert [parsing.parse_discount(t) for t in ("0,15", "12.5%", "0%", "0.999")] == [
        Decimal("0.15"), Decimal("0.125"), 0, Decimal("0.999")]
    for text in ("1", "100%", "1.5", "-0.1", "-5%", "%", "15%%", "15 %"):
        with pytest.raises(ValueError):
            parsing.parse_discount(text)


def test_read_file_order_duplicates_and_amount(tmp_path):
    t = "2027-03-10 12:00:00"
    path = put(tmp_path, "S01_v2.csv", HEADER + "".join(line + "\n" for line in [
        f"R1,1,{t},SKU-1,0,100,,cash",                       # 2 BAD_QTY; the good R1/1 below is no duplicate
        f"R1,1,{t}, sku - 1 ,1,0.05,0.1,cash",               # 3 ok: 0.045 -> 0.05 (half up)
        f"R1,1,{t},SKU-1,1,0.05,0.1,cash",                   # 4 duplicate
        "R2,1,bad,NOPE,x,x,x,cash",                          # 5 BAD_TIMESTAMP comes first
        "R2,1,2027-03-10 03:59:59,NOPE,x,x,x,cash",          # 6 WRONG_DATE
        f"R2,1,{t},NOPE,x,x,x,cash",                         # 7 UNKNOWN_SKU
        f"R2,1,{t},SKU-1,1.5,x,x,cash",                      # 8 BAD_QTY
        f"R2,1,{t},SKU-2,1.5,-1,x,cash",                     # 9 BAD_PRICE
        f"R2,1,{t},SKU-2,1.5,1,120%,cash",                   # 10 BAD_DISCOUNT
        f"R2R,1,{t},SKU-2,-1.5,10,,Card",                    # 11 refund
        "R3,1,0001-01-01 00:00:00,SKU-1,1,1,,cash",          # 12 WRONG_DATE
    ]))
    b = transform.read_sales_file(path, DAY, CATALOG)
    assert (b.file_name, b.rows_read, b.duplicates) == ("S01_v2.csv", 11, 1)
    assert b.rejects == [(2, "BAD_QTY"), (5, "BAD_TIMESTAMP"), (6, "WRONG_DATE"), (7, "UNKNOWN_SKU"),
                         (8, "BAD_QTY"), (9, "BAD_PRICE"), (10, "BAD_DISCOUNT"), (12, "WRONG_DATE")]
    assert [(r["receipt_id"], r["line_no"], r["sku"], r["amount"], r["payment"]) for r in b.rows] == [
        ("R1", 1, "SKU-1", Decimal("0.05"), "CASH"), ("R2R", 1, "SKU-2", Decimal("-15.00"), "CARD")]


def test_read_header_only_and_eu(tmp_path):
    b = transform.read_sales_file(put(tmp_path, "S01.csv", HEADER), DAY, CATALOG)
    assert (b.rows, b.rejects, b.rows_read, b.duplicates) == ([], [], 0, 0)
    path = put(tmp_path, "S02.csv", "payment;sku;qty;x;unit_price;discount;line_no;receipt_id;sold_at\r\n"
                                    "card;SKU-2;0,848;?;10,5;0,15;7;A;11.03.2027 01:30:00\r\n")
    row = transform.read_sales_file(path, DAY, CATALOG).rows[0]
    assert row["line_no"] == 7 and row["amount"] == Decimal("7.57")


# ---------------------------------------------------------------- database
DSN = os.environ.get("URBANCART_TEST_DSN")
needs_db = pytest.mark.skipif(not DSN, reason="set URBANCART_TEST_DSN to run the database tests")


@pytest.fixture
def conn():
    import psycopg2
    conn = psycopg2.connect(DSN)
    with conn.cursor() as cur:
        cur.execute("DROP SCHEMA IF EXISTS urbancart CASCADE")
    conn.commit()
    warehouse.create_tables(conn)
    yield conn
    conn.close()


def batch(store, day, qtys, rejects=0, file_name=None):
    rows = [dict(receipt_id=f"{store}-{day}-{i}", line_no=1, sku="SKU-2", qty=Decimal(q), unit_price=Decimal(10),
                 sold_at=dt.datetime.combine(day, dt.time(12), parsing.TZ), discount=Decimal(0),
                 amount=Decimal(q) * 10, payment="CASH") for i, q in enumerate(qtys)]
    return transform.Batch(file_name or f"{store}.csv", rows, [(i + 2, "BAD_QTY") for i in range(rejects)],
                           len(rows) + rejects)


def dump(conn):
    result = {}
    with conn.cursor() as cur:
        for table, columns in {
            "sales_lines": "*", "rejects": "*", "daily_store_sales": "*",
            "load_audit": "business_date, store_id, file_name, rows_read, rows_loaded, rows_rejected, duplicates",
        }.items():
            cur.execute(f"SELECT {columns} FROM urbancart.{table}")
            result[table] = sorted(cur.fetchall())
    conn.commit()
    return result


@needs_db
def test_rerun_replaces_only_that_day(conn):
    other = D("2027-03-09")
    second = {"S01": batch("S01", DAY, ["3"]), "S03": batch("S03", DAY, ["1"], rejects=1)}
    warehouse.load_sales(conn, other, {"S01": batch("S01", other, ["1"], rejects=1)})
    warehouse.load_sales(conn, DAY, second)
    want = dump(conn)
    warehouse.load_sales(conn, DAY, {"S01": batch("S01", DAY, ["1", "2"], rejects=2), "S02": batch("S02", DAY, ["1"])})
    warehouse.load_sales(conn, DAY, second)
    assert dump(conn) == want

    broken = batch("S01", DAY, ["5", "6"])
    broken.rows[1] = broken.rows[0]                          # breaks the primary key halfway
    with pytest.raises(Exception):
        warehouse.load_sales(conn, DAY, {"S01": broken})
    assert dump(conn) == want                                # rolled back

    warehouse.load_sales(conn, DAY, {})
    assert {row[0] for row in dump(conn)["load_audit"]} == {other}


@needs_db
def test_mart_quality_and_report(conn):
    assert warehouse.check_quality(conn, DAY, 0.05) == ["NO_DATA"]
    warehouse.load_sales(conn, DAY, {
        "S03": batch("S03", DAY, ["1"], rejects=1), "S01": batch("S01", DAY, ["1.5", "2", "-1"]),
        "S02": batch("S02", DAY, []), "S04": batch("S04", DAY, ["1"] * 19, rejects=1)})
    assert warehouse.check_quality(conn, DAY, 0.05) == ["HIGH_REJECTS:S03"]      # S04 has exactly 5 %
    warehouse.build_daily_summary(conn, DAY)
    warehouse.build_daily_summary(conn, DAY)
    mart = dump(conn)["daily_store_sales"]
    assert mart[0][1:] == ("S01", 2, Decimal("3.5"), 35, 10, 25)
    assert mart[1][1:] == ("S02", 0, 0, 0, 0, 0)
    found = {s: Path(f"{s}.csv") for s in ("S01", "S02", "S03", "S04", "S99")}
    assert report.build_report(conn, DAY, ["S01", "S02", "S03", "S04", "S05"], found) == {
        "business_date": "2027-03-10", "expected_stores": ["S01", "S02", "S03", "S04", "S05"],
        "loaded_stores": ["S01", "S02", "S03", "S04"], "missing_stores": ["S05"], "ignored_files": ["S99.csv"],
        "rows_loaded": 23, "rows_rejected": 2, "duplicates": 0, "rejects_by_reason": {"BAD_QTY": 2},
        "net_amount": "225.00"}
