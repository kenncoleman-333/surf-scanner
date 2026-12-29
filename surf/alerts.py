"""Decides what to say, and only says it when the call changes.

Three calls: Watch (8 to 14 days out), Book (3 to 7 days out) and Go (the night before and that morning).
Days off that touch each other are judged together, because that is how a trip is booked.
"""
import datetime as dt

from .config import SET, actionable
from .words import clock, day, days, span, stars

A = SET["alerts"]
BASE = SET["travel"]["base_name"]


def new_state():
    return {"groups": {}, "days": {}, "failed": False}


def groups(today, horizon=14):
    """Runs of touching days off, as lists of dates. Includes a run already under way."""
    out, run = [], []
    for k in range(-3, horizon + 4):
        d = today + dt.timedelta(days=k)
        if actionable(d):
            run.append(d)
        elif run:
            out.append(run)
            run = []
    if run:
        out.append(run)
    return [g for g in out if g[-1] >= today]


def enough(row):
    return not row["missing"] and len(row["wave_models"]) >= A["min_models"] and len(row["wind_models"]) >= A["min_models"]


def trip(rows, rule, guard):
    """The days that make a trip worthwhile: one very good and another good. Empty if not."""
    ok = [r for r in rows if not r["missing"] and r["window"] and r["likely"] >= rule["likely"] and r["stars"] >= rule["second_day"] and (enough(r) or not guard)]
    return ok if len(ok) >= 2 and max(r["stars"] for r in ok) >= rule["best_day"] else []


def fades(row):
    w = A["withdraw"]
    return not row["missing"] and (row["stars"] < w["stars"] or row["likely"] < w["likely"])


def holds(row):
    """A call stands until enough forecasts say otherwise. One wind forecast on its own can't drop a day."""
    return not enough(row) or not fades(row)


def fit(text, *shorter):
    for option in (text, *shorter):
        if len(option) <= A["max_chars"]:
            return option
    return (shorter or (text,))[-1][: A["max_chars"] - 3].rstrip() + "..."


def brief(r):
    return f"{r['beach']} {span(r['window'])}, {stars(r['stars'])}, {r['likely']}%"


def event(kind, text, dates, **extra):
    return {"kind": kind, "text": text, "dates": [d if isinstance(d, str) else d.isoformat() for d in dates], **extra}


def go_event(r, start):
    where = "" if start == "home" else f" from {BASE}"
    tail = "Check the water before you paddle out."
    head = f"Go: {day(r['date'])}, {r['beach']} {span(r['window'])}. Alarm {clock(r['alarm'])}{where}. {stars(r['stars'])}, {r['likely']}%. "
    return event("go", fit(head + tail, head + "Check the water first."), [r["date"]], start=start)


def why_off(rows):
    reasons = [r["why"] for r in rows if r.get("why")]
    return f" ({max(sorted(set(reasons)), key=reasons.count)})" if reasons else ""


def decide(state, now, mode, from_home, from_base, age_h):
    """Returns (events, new state). from_home and from_base are {days ahead: ranked beaches}."""
    today = now.date()
    state = {"groups": {k: dict(v) for k, v in state.get("groups", {}).items() if v["last"] >= today.isoformat()},
             "days": {k: v for k, v in state.get("days", {}).items() if k >= today.isoformat()}, "failed": state.get("failed", False)}
    events = []
    fresh = age_h <= A["max_age_h"]

    def top(table, d):
        return table[(d - today).days][0]

    def booked(d):
        return any(g["stage"] == "book" and d.isoformat() in g["days"] for g in state["groups"].values())

    def try_go(d, late=False):
        start = "base" if booked(d) else "home"
        r = top(from_base if start == "base" else from_home, d)
        need = A["go"]["stars_if_booked" if start == "base" else "stars"]
        if fresh and enough(r) and r["window"] and r["stars"] >= need and r["likely"] >= A["go"]["likely"]:
            state["days"][d.isoformat()] = {"stage": "go", "start": start}
            events.append(go_event(r, start))

    if mode == "morning":
        told = state["days"].get(today.isoformat(), {})
        if not actionable(today):
            return events, state
        if told.get("stage") == "go":
            r = top(from_base if told["start"] == "base" else from_home, today)
            poor = fades(r) or not r["window"]
            if r["missing"] or not fresh or (poor and not enough(r)):
                events.append(event("problem", fit(f"Couldn't check the surf this morning. Last night's call for {day(today)} was Go. Look at a camera before you leave."), [today]))
            elif poor:
                state["days"][today.isoformat()] = {"stage": "off", "start": told["start"]}
                events.append(event("off", fit(f"Called off: {day(today)}. It has changed overnight{why_off([r])}. Go back to sleep."), [today]))
        elif told.get("stage") != "off":
            try_go(today)
        return events, state

    all_missing = all(rows[0]["missing"] for k, rows in from_home.items() if 1 <= k <= 5)
    if all_missing:
        if not state["failed"]:
            events.append(event("problem", "No surf forecast tonight. The forecast service didn't answer. I'll try again tomorrow.", []))
        state["failed"] = True
        if now.weekday() != A["summary_weekday"]:
            return events, state
        if not events:
            events.append(event("summary", "Weekly surf check: still no forecast. The forecast service isn't answering.", []))
        return events, state
    state["failed"] = False

    for g in groups(today):
        lead = (g[0] - today).days
        gid = g[0].isoformat()
        rows = [top(from_base, d) for d in g if 1 <= (d - today).days <= 14]
        old = state["groups"].get(gid)
        if lead < 1 or not rows:
            continue
        if old and old["stage"] == "book":
            kept = [r for r in rows if r["date"] in old["days"] and holds(r)]
            lost = [r for r in rows if r["date"] in old["days"] and not holds(r)]
            other = trip(rows, A["book"], guard=True) if fresh and not kept else []
            if other:
                best = max(other, key=lambda r: r["stars"] * r["likely"])
                events.append(event("change", fit(f"Change of days: {days([r['date'] for r in other])} now looks best. Top pick {day(best['date'], False)}, {brief(best)}."), [r["date"] for r in other]))
                state["groups"][gid] = {**old, "days": [r["date"] for r in other], "final": False}
            elif not kept:
                events.append(event("off", fit(f"Called off: {days(old['days'])}. It no longer looks good{why_off(lost)}. Worth cancelling if you booked."), old["days"]))
                state["groups"][gid] = {**old, "stage": "off"}
            elif lost:
                sure = [r for r in kept if enough(r)]
                best = max(sure, key=lambda r: r["stars"], default=None)
                rest = f"{day(best['date'])} still {stars(best['stars'])}, {best['likely']}%, {best['beach']}." if best else "Too few forecasts to judge the rest."
                events.append(event("change", fit(f"Change: {days([r['date'] for r in lost])} has dropped off{why_off(lost)}. {rest}"), [r["date"] for r in lost]))
                state["groups"][gid] = {**old, "days": [r["date"] for r in kept]}
            elif lead <= 2 and not old.get("final"):
                best = max((r for r in kept if enough(r)), key=lambda r: r["stars"] * r["likely"], default=None)
                if best and best["window"]:
                    events.append(event("still", fit(f"Still on: {days(old['days'])}. Best is {day(best['date'], False)}, {brief(best)}."), old["days"]))
                    state["groups"][gid] = {**old, "final": True}
            continue
        if A["book"]["from"] <= lead <= A["book"]["to"]:
            ok = trip(rows, A["book"], guard=True) if fresh else []
            if ok and not (old and old.get("stage") == "off" and old.get("again")):
                best = max(ok, key=lambda r: r["stars"] * r["likely"])
                rest = [r for r in ok if r is not best]
                more = "".join(f" {day(r['date'], False)}: {stars(r['stars'])}, {r['likely']}%." for r in rest)
                back = "Back on" if old and old["stage"] == "off" else "Worth booking"
                head = f"{back}: {days([r['date'] for r in ok])}. Best is {day(best['date'], False)}, {brief(best)}."
                events.append(event("book", fit(head + more, head), [r["date"] for r in ok]))
                state["groups"][gid] = {"stage": "book", "days": [r["date"] for r in ok], "last": g[-1].isoformat(), "again": bool(old and old["stage"] == "off")}
        elif A["watch"]["from"] <= lead <= A["watch"]["to"] and not old:
            ok = trip(rows, A["watch"], guard=False)
            if ok:
                best = max(ok, key=lambda r: r["stars"] * r["likely"])
                events.append(event("watch", fit(f"One to watch: {days([r['date'] for r in ok])}. Best is {day(best['date'], False)}, {brief(best)}. Too early to book."), [r["date"] for r in ok]))
                state["groups"][gid] = {"stage": "watch", "days": [r["date"] for r in ok], "last": g[-1].isoformat()}

    tomorrow = today + dt.timedelta(days=1)
    if actionable(tomorrow) and not state["days"].get(tomorrow.isoformat()):
        r = top(from_base, tomorrow)
        if booked(tomorrow) and actionable(today) and not holds(r):
            state["days"][tomorrow.isoformat()] = {"stage": "off", "start": "base"}
            events.append(event("off", fit(f"Called off: {day(tomorrow)}. It no longer looks good{why_off([r])}."), [tomorrow]))
        else:
            try_go(tomorrow)

    if now.weekday() == A["summary_weekday"]:
        events = [e for e in events if e["kind"] != "still"]
        events.append(summary(state, today, from_base))
    return events, state


def summary(state, today, table):
    """Thursday evening, every week, good or bad."""
    ahead = [g for g in groups(today) if g[0] > today]
    if not ahead:
        return event("summary", "Weekly surf check: no days off in the next fortnight.", [])
    g = [d for d in ahead[0] if (d - today).days <= 14]
    call = state["groups"].get(ahead[0][0].isoformat(), {})
    booked = call.get("stage") == "book"
    if booked:                                        # only the days still standing, not one already dropped
        g = [d for d in g if d.isoformat() in call["days"]] or g
    rows = [table[(d - today).days][0] for d in g]
    sure = [r for r in rows if enough(r)]
    unsure = [r["date"] for r in rows if not enough(r)]
    if not sure:
        text = fit(f"Weekly surf check: not enough forecasts to judge {days(g)}." + (" The last call stands." if booked else ""))
        return event("summary", text, g)
    judged = days([r["date"] for r in sure])
    good = [r for r in sure if r.get("window") and r["stars"] >= A["book"]["second_day"]]
    if not good:
        text = f"Weekly surf check: {judged} not worth the drive"
        full, short = text + why_off(sure) + ".", text + "."
    else:
        best = max(good, key=lambda r: r["stars"] * r["likely"])
        lead = "Still on" if booked else "Weekly surf check"
        full = short = f"{lead}: {judged}. Best is {day(best['date'], False)}, {brief(best)}."
    if unsure:
        text = fit(f"{full} Not enough forecasts to judge {days(unsure)}.", f"{full} Too few forecasts for the rest.", f"{short} Too few forecasts for the rest.")
    else:
        text = fit(full, short)
    return event("summary", text, g)


ORDER = ["off", "go", "change", "book", "problem", "still", "summary", "watch"]


def message(events):
    """One notification for the lot, most urgent first."""
    if not events:
        return None
    ranked = sorted(events, key=lambda e: ORDER.index(e["kind"]))
    text = ranked[0]["text"]
    extra = len(ranked) - 1
    if extra and len(text) + 10 <= A["max_chars"]:
        text += f" (+{extra} more)"
    return text
