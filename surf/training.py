"""Compares our calls with what the surf sites show. Temporary: it stops once it passes.

Only numbers are kept: site, beach, time, size range, scale and wind class. Never text or pictures.
"""
import datetime as dt
import json

from .config import NAMES, ROOT, SET, now_local
from .score import hour_score

FT = 0.3048
SCALES = {"face_feet": FT, "surfers_feet": 1.75 * FT, "metres_face": 1.0}
WINDS = ["glassy", "offshore", "cross-off", "cross", "cross-on", "onshore"]
LOG = ROOT / "state" / "observations.jsonl"
T = SET["training"]


def to_face(value, scale):
    if scale not in SCALES:
        raise ValueError(f"'{scale}' is not a beach size. Open-water swell can't be compared with a beach. Use one of {', '.join(SCALES)}.")
    return value * SCALES[scale]


def observe(site, beach, seen, lo, hi, scale, wind, nowcasts, kmh=None):
    """Adds one reading. Refuses anything stale, or without a matching forecast hour."""
    if beach not in NAMES:
        raise ValueError(f"Unknown beach '{beach}'.")
    if wind not in WINDS:
        raise ValueError(f"Wind must be one of {', '.join(WINDS)}.")
    if not seen:
        raise ValueError("The site's own time is missing, so the reading can't be trusted.")
    when = now_local(seen)
    best = None
    for k, v in nowcasts.items():
        stamp, name = k.split("|")
        if name == beach:
            gap = abs((now_local(stamp + ":00") - when).total_seconds()) / 3600
            if best is None or gap < best[0]:
                best = (gap, stamp, v)
    if best is None or best[0] > T["max_gap_h"]:
        raise ValueError(f"No forecast within {T['max_gap_h']} hours of that reading.")
    size = (to_face(lo, scale) + to_face(hi, scale)) / 2
    typical = {"glassy": 5}.get(wind, 12) if kmh is None else kmh
    site_go = hour_score(size, wind, typical)[0] * 5 >= SET["likelihood"]["good_stars"]
    row = {"site": site, "beach": beach, "seen": when.isoformat(timespec="minutes"), "size_m": round(size, 2), "wind": wind, "kmh": kmh, "site_go": bool(site_go),
           "hour": best[1], "our_m": best[2]["face_m"], "our_wind": best[2]["wind"], "our_go": best[2]["go"]}
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a") as out:
        out.write(json.dumps(row) + "\n")
    return row


def agree(rows, today):
    since = today - dt.timedelta(days=T["days"])
    rows = [r for r in rows if dt.datetime.fromisoformat(r["seen"]).date() > since]
    n = len(rows)
    yes, no = [r for r in rows if r["site_go"]], [r for r in rows if not r["site_go"]]
    said = [r for r in rows if r["our_go"]]
    share = lambda part, whole: len(part) / len(whole) if whole else None
    hit, miss = share([r for r in yes if r["our_go"]], yes), share([r for r in no if not r["our_go"]], no)
    out = {"readings": n, "go_days": len({r["seen"][:10] for r in yes}),
           "size_ok": share([r for r in rows if abs(r["size_m"] - r["our_m"]) <= T["size_within_m"] + 1e-9], rows),
           "go_ok": share([r for r in rows if r["our_go"] == r["site_go"]], rows),
           "go_precision": share([r for r in said if r["site_go"]], said),
           "balanced": (hit + miss) / 2 if hit is not None and miss is not None else None,
           "too_big_misses": sum(r["our_go"] and r["size_m"] > SET["size"]["max"] for r in rows)}
    tests = {"enough readings": n >= T["min_readings"], "enough go days": out["go_days"] >= T["min_go_days"], "size": (out["size_ok"] or 0) >= T["size_share"],
             "go or no go": (out["go_ok"] or 0) >= T["go_share"], "right when we say go": (out["go_precision"] or 0) >= T["go_precision"],
             "not just always no": (out["balanced"] or 0) >= T["balanced"], "never too big": out["too_big_misses"] == 0}
    out["tests"], out["passed"] = tests, all(tests.values())
    by = {}
    for b in NAMES:
        ratios = sorted(r["size_m"] / r["our_m"] for r in rows if r["beach"] == b and r["our_m"] > 0)
        if len(ratios) >= 5:
            by[b] = round(ratios[len(ratios) // 2], 2)
    out["suggested_tune"] = by
    return out


def readings():
    return [json.loads(line) for line in LOG.read_text().splitlines() if line.strip()] if LOG.exists() else []
