"""Replays archived forecasts to see how often the rules would have said yes.

The archive holds short-range forecasts, so this tests how picky the rules are.
It does not test how good a forecast is five days out, or whether a beach was really that size.
"""
import datetime as dt
from collections import Counter, defaultdict

from . import fetch
from .alerts import trip
from .config import NAMES, SET
from .score import rank, score_day


def months(start, end):
    a = start
    while a <= end:
        b = min(end, (a.replace(day=1) + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1))
        yield a, b
        a = b + dt.timedelta(days=1)


def load(start, end, cache=None):
    """Forecast objects by month. Asks a day either side because local days straddle UTC."""
    for a, b in months(start, end):
        path = cache / f"past-{a}-{b}.json.gz" if cache else None
        if path and path.exists():
            raw = fetch.load_raw(path)
        else:
            raw = fetch.fetch_raw((a - dt.timedelta(days=1)).isoformat(), (b + dt.timedelta(days=1)).isoformat())
            if path:
                fetch.save_raw(raw, path)
        yield a, b, fetch.Forecast(raw)


def replay(start, end, cache=None):
    """(day, ranked from home as a night-before call, ranked from base as a five-day call)."""
    rows, problems = [], []
    for a, b, fc in load(start, end, cache):
        problems += [f"{a:%b %Y}: {p}" for p in fc.problems]
        day = a
        while day <= b:
            rows.append((day, rank([score_day(fc, n, day, 1, "home") for n in NAMES], "home"), rank([score_day(fc, n, day, 5, "base") for n in NAMES], "base")))
            day += dt.timedelta(days=1)
    return rows, problems


def summarise(rows, problems=()):
    """Counts using the same rules as the alerts."""
    go = SET["alerts"]["go"]
    months_, trips, beach, stars = defaultdict(lambda: [0, 0]), defaultdict(list), Counter(), Counter()
    missing = 0
    for day, home, base in rows:
        if home[0]["missing"]:
            missing += 1
            continue
        yes = [r for r in home if not r["missing"] and r["window"] and r["stars"] >= go["stars"] and r["likely"] >= go["likely"]]
        months_[f"{day:%b %Y}"][0] += bool(yes)
        months_[f"{day:%b %Y}"][1] += 1
        stars[home[0]["stars"]] += 1
        for r in yes:
            beach[r["beach"]] += 1
        if day.weekday() >= 5:
            trips[day - dt.timedelta(days=day.weekday() - 5)].append(base[0])
    full = {k: v for k, v in trips.items() if len(v) == 2}
    booked = [k.isoformat() for k, v in sorted(full.items()) if trip(v, SET["alerts"]["book"], guard=True)]
    return {"days": sum(v[1] for v in months_.values()), "missing": missing, "go_days": sum(v[0] for v in months_.values()),
            "go_days_by_month": {k: f"{v[0]} of {v[1]}" for k, v in months_.items()}, "weekends": len(full), "book_weekends": len(booked), "booked": booked,
            "go_days_by_beach": {n: beach[n] for n in NAMES}, "best_stars_by_day": {f"{k:g}": v for k, v in sorted(stars.items())}, "problems": list(problems)}
