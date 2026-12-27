from __future__ import annotations

import csv
import datetime as dt
import re
from pathlib import Path

SALES_FILE = re.compile(r"(S[0-9]+)(?:_v([0-9]+))?\.csv", re.IGNORECASE)


def list_sales_files(landing_dir, business_date: dt.date) -> dict[str, Path]:
    """store_id -> the file that counts for that day: the highest version, fully uploaded, not empty."""
    folder = Path(landing_dir) / "sales" / business_date.isoformat()
    if not folder.is_dir():
        return {}

    best: dict[str, tuple[int, Path]] = {}
    for path in sorted(folder.iterdir()):
        match = SALES_FILE.fullmatch(path.name)
        if not match or not path.is_file() or path.stat().st_size == 0:
            continue
        store_id = match.group(1).upper()
        version = int(match.group(2) or 1)
        if store_id not in best or version > best[store_id][0]:
            best[store_id] = (version, path)

    return {store_id: path for store_id, (_, path) in sorted(best.items())}


def expected_stores(landing_dir, business_date: dt.date) -> list[str]:
    """Stores that are open on this business day: opened_on <= day < closed_on (empty = still open)."""
    expected = set()
    with open(Path(landing_dir) / "stores.csv", newline="", encoding="utf-8-sig") as f:
        for store in csv.DictReader(f):
            opened_on = dt.date.fromisoformat(store["opened_on"].strip())
            closed_text = (store["closed_on"] or "").strip()
            closed_on = dt.date.fromisoformat(closed_text) if closed_text else None
            if opened_on <= business_date and (closed_on is None or business_date < closed_on):
                expected.add(store["store_id"].strip().upper())
    return sorted(expected)


def sales_ready(landing_dir, business_date: dt.date, min_share: float) -> bool:
    """True when at least min_share of the expected stores have uploaded a file that counts."""
    expected = expected_stores(landing_dir, business_date)
    if not expected:
        return True
    found = list_sales_files(landing_dir, business_date)
    arrived = sum(store_id in found for store_id in expected)
    # Compare the quotient, not arrived >= min_share * expected: 0.07 * 100 is 7.000000000000001.
    return arrived / len(expected) >= min_share
