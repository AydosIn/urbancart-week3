from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

SALES_FILE = re.compile(r"(S[0-9]+)(?:_v([0-9]+))?\.csv", re.IGNORECASE)


def list_sales_files(landing_dir, business_date: dt.date) -> dict[str, Path]:
    folder = Path(landing_dir) / "sales" / business_date.isoformat()
    if not folder.is_dir():
        return {}

    best: dict[str, tuple[int, Path]] = {}
    for path in folder.iterdir():
        match = SALES_FILE.fullmatch(path.name)
        if not match or not path.is_file() or path.stat().st_size == 0:
            continue
        store_id = match.group(1).upper()
        version = int(match.group(2) or 1)
        if store_id not in best or version > best[store_id][0]:
            best[store_id] = (version, path)

    return {store_id: path for store_id, (_, path) in sorted(best.items())}


def expected_stores(landing_dir, business_date: dt.date) -> list[str]:
    raise NotImplementedError


def sales_ready(landing_dir, business_date: dt.date, min_share: float) -> bool:
    raise NotImplementedError
