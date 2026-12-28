"""Loads the three settings files. Every threshold lives there, none in the code."""
import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent


def load(name):
    return json.loads((ROOT / "config" / f"{name}.json").read_text())


SET = load("settings")
BEACHES = load("beaches")["beaches"]
CAL = load("calendar")
TZ = ZoneInfo(SET["timezone"])
NAMES = [b["name"] for b in BEACHES]
HOURS = range(SET["window"]["first_hour"], SET["window"]["last_hour"] + 1)


def is_day_off(day):
    return day.weekday() >= 5 or day.isoformat() in CAL["public_holidays"]


def is_school_holiday(day):
    return not any(a <= day.isoformat() <= b for a, b in CAL["school_terms"])


def actionable(day):
    return is_day_off(day) or (SET["alerts"]["alert_school_holidays"] and is_school_holiday(day))


def key(moment):
    """Local date and hour, the way every series is indexed."""
    return moment.astimezone(TZ).strftime("%Y-%m-%dT%H")


def hkey(day, hour):
    return f"{day.isoformat()}T{hour:02d}"


def now_local(text=None):
    if not text:
        return dt.datetime.now(TZ)
    moment = dt.datetime.fromisoformat(text)
    return moment.replace(tzinfo=TZ) if moment.tzinfo is None else moment.astimezone(TZ)
