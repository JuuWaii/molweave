"""Calendar bounds for local filtering only. Never substitute bounds for publication dates."""

import re
from calendar import monthrange
from datetime import date


def date_bounds(value: str) -> tuple[str, str]:
    """Return inclusive ISO bounds for a valid year, month or day in a normalized citation."""
    if type(value) is not str or not re.fullmatch("[12][0-9]{3}(?:-[0-9]{2}(?:-[0-9]{2})?)?", value):
        raise ValueError("题录发表日期无效。")
    if len(value) == 4:
        return value + "-01-01", value + "-12-31"
    if len(value) == 7:
        last = monthrange(int(value[:4]), int(value[5:]))[1]
        return value + "-01", f"{value}-{last:02d}"
    date.fromisoformat(value)
    return value, value
