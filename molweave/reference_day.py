"""One service-local calendar day per operation, independent of UTC event times."""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date

_day: ContextVar[date | None] = ContextVar("reference_day", default=None)
HEADER = "X-MolWeave-Reference-Day"
STALE = "本机核对日已变化，请在“文献与导出”按今天重新核对文献及已选条目。原检索范围不变。"


def local_day() -> date:
    """Read the clock, including for final expiry checks on dated previews."""
    return date.today()


def current() -> date:
    return _day.get() or local_day()


@contextmanager
def operation():
    """The ASGI request and its worker threads share a day, never other requests."""
    day = local_day()
    token = _day.set(day)
    try:
        yield day
    finally:
        _day.reset(token)


def window_start(today: date) -> date:
    """Two calendar years, inclusive. Clamp the missing anniversary of leap day."""
    if today.month == 2 and today.day == 29:
        return date(today.year - 2, 2, 28)
    return today.replace(year=today.year - 2)


def window(day: date) -> dict[str, str]:
    return {"as_of": day.isoformat(), "window_start": window_start(day).isoformat()}


def date_status(raw: str, start: str, end: str) -> str:
    """Describe the supplied precision. Never impute an exact publication day."""
    if len(raw) != 10:
        label = "日期不完整"
    elif raw > end:
        label = "窗口外，晚于核对日"
    elif raw < start:
        label = "窗口外，早于起始日"
    else:
        label = "窗口内"
    return f"发表 {raw or '日期未知'}，{label}（{start} 至 {end}，含两端）"
