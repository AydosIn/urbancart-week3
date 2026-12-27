"""T3: parse the POS values. Every function raises ValueError for a value it can't accept."""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Tashkent")
DAY_START = dt.timedelta(hours=4)      # a business day starts at 04:00

# [0-9] and not \d: \d also matches digits of other alphabets.
_TIME = r"(?P<hour>[0-9]{2}):(?P<minute>[0-9]{2}):(?P<second>[0-9]{2})"
_ISO_DATE = r"(?P<year>[0-9]{4})-(?P<month>[0-9]{2})-(?P<day>[0-9]{2})"
SOLD_AT_FORMATS = (
    re.compile(_ISO_DATE + " " + _TIME),                                                  # local time
    re.compile(r"(?P<day>[0-9]{2})\.(?P<month>[0-9]{2})\.(?P<year>[0-9]{4}) " + _TIME),   # local time, EU
    re.compile(_ISO_DATE + "T" + _TIME + r"(?P<offset>Z|[+-][0-9]{2}:[0-9]{2})"),         # with an offset
)
NUMBER = re.compile(r"-?[0-9]+(?:[.,][0-9]+)?")


def parse_sold_at(text: str) -> dt.datetime:
    """'2026-12-05 14:40:47', '05.12.2026 14:40:47' (Tashkent), '2026-12-05T09:40:47Z',
    '2026-12-05T14:40:47+05:00'  ->  timezone-aware datetime in Asia/Tashkent."""
    for pattern in SOLD_AT_FORMATS:
        match = pattern.fullmatch(text)
        if match:
            break
    else:
        raise ValueError(f"unknown timestamp format: {text!r}")

    parts = match.groupdict()
    offset = parts.pop("offset", None)
    # datetime() raises ValueError for impossible values such as month 13 or 25:61:00
    local = dt.datetime(**{name: int(value) for name, value in parts.items()})
    if offset is None:
        return local.replace(tzinfo=TZ)
    try:
        return local.replace(tzinfo=_parse_offset(offset)).astimezone(TZ)
    except OverflowError as e:         # year 1 or 9999, pushed out of range by the conversion
        raise ValueError(f"timestamp out of range: {text!r}") from e


def _parse_offset(text: str) -> dt.timezone:
    """'Z' or '+05:00' -> timezone."""
    if text == "Z":
        return dt.timezone.utc
    hours, minutes = int(text[1:3]), int(text[4:6])
    if minutes > 59:
        raise ValueError(f"bad UTC offset: {text!r}")
    offset = dt.timedelta(hours=hours, minutes=minutes)
    return dt.timezone(-offset if text[0] == "-" else offset)      # ValueError for 24 hours or more


def business_date_of(ts: dt.datetime) -> dt.date:
    """The business day of a timestamp: it runs from 04:00 to 03:59:59 next day, Tashkent time."""
    return (ts.astimezone(TZ) - DAY_START).date()


def parse_decimal(text: str) -> Decimal:
    """'12500' -> 12500, '0,848' -> 0.848, '-2' -> -2. Anything else -> ValueError."""
    if not NUMBER.fullmatch(text):
        raise ValueError(f"not a number: {text!r}")
    return Decimal(text.replace(",", "."))


def parse_qty(text: str, unit: str) -> Decimal:
    """Not 0; a whole number when unit == 'pcs'. Negative = refund."""
    qty = parse_decimal(text)
    if qty == 0:
        raise ValueError("qty is 0")
    if unit == "pcs" and qty != qty.to_integral_value():
        raise ValueError(f"fraction of a piece: {text!r}")
    return qty


def parse_price(text: str) -> Decimal:
    """Greater than 0."""
    price = parse_decimal(text)
    if price <= 0:
        raise ValueError(f"price must be greater than 0: {text!r}")
    return price


def parse_discount(text: str) -> Decimal:
    """'' -> 0, '0.15' / '0,15' / '15%' -> 0.15. Must be >= 0 and < 1."""
    if text == "":
        return Decimal(0)
    if text.endswith("%"):
        discount = parse_decimal(text[:-1]) / 100
    else:
        discount = parse_decimal(text)
    if not 0 <= discount < 1:
        raise ValueError(f"discount outside [0, 1): {text!r}")
    return discount
