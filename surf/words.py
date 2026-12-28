"""Plain wording for dates, times and stars."""
import datetime as dt


def clock(x):
    total = int(round(x * 60))
    h, m = divmod(total, 60)
    return f"{h % 12 or 12}{f':{m:02d}' if m else ''} {'am' if h % 24 < 12 else 'pm'}"


def span(w):
    a, b = clock(w[0]), clock(w[1])
    return f"{a[:-3]} to {b}" if a[-2:] == b[-2:] else f"{a} to {b}"


def stars(s):
    return f"{s:g} star" + ("" if s == 1 else "s")


def day(d, month=True):
    d = dt.date.fromisoformat(d) if isinstance(d, str) else d
    return f"{d:%a} {d.day}" + (f" {d:%b}" if month else "")


def days(ds):
    ds = [dt.date.fromisoformat(d) if isinstance(d, str) else d for d in ds]
    if len(ds) == 1:
        return day(ds[0])
    same = len({d.month for d in ds}) == 1
    parts = [day(d, month=not same or d is ds[-1]) for d in ds]
    return ", ".join(parts[:-1]) + " and " + parts[-1]
