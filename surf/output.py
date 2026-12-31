"""Writes the report, the forecast file and the explorable page."""
import datetime as dt
import json

from .config import BEACHES, HOURS, NAMES, ROOT, SET, TZ, is_day_off
from .fetch import WAVE_MODELS, WIND_MODELS
from .places import drives
from .score import evenness, face, gentler, hour_score, is_clean, sun, weight, wind_class
from .words import clock, day, span, stars

BASE = SET["travel"]["base_name"]


def page_data(fc, now, call):
    d = {"cfg": {k: SET[k] for k in ("size", "wind", "evenness", "window", "travel", "likelihood", "alerts")},
         "beaches": [{"n": b["name"], "f": b["faces"], "home": b["drive_home"], "base": b["drive_base"], "x": b["lon"], "y": b["lat"], "tide": b.get("tide")} for b in BEACHES],
         "places": [{"n": p["name"], "y": p["lat"], "x": p["lon"], "t": p["minutes"]} for p in drives()],
         "days": [], "w": [], "v": [], "sea": [], "wx": [], "tide": [], "call": call or "", "problems": fc.problems, "open": {"day": 0, "beach": NAMES.index(BASE)}}
    for k in range(0, 15):  # today and the 14 days after it, so the page never starts at tomorrow
        date = now.date() + dt.timedelta(days=k)
        s = [sun(date, n) for n in NAMES]
        d["days"].append({"d": date.isoformat(), "k": k, "c": round(weight(k), 4), "dawn": [round(x[0], 4) for x in s],
                          "last": [int(x[1] - SET["window"]["sunset_margin_h"]) for x in s], "off": int(is_day_off(date))})
        w, v, sea, wx, tide = [], [], [], [], []
        for n in NAMES:
            waves, winds = fc.day("wave", n, date), fc.day("wind", n, date)
            w.append([[[round(face(n, *p[:3]) * 1000) for p in waves[m]], [round(evenness(p[0], p[1], p[3], p[4]) * 1000) for p in waves[m]]] if m in waves else 0 for m in WAVE_MODELS])
            v.append([[[round(p[0] * 10) for p in winds[m]], [round(p[1]) for p in winds[m]]] if m in winds else 0 for m in WIND_MODELS])
            temps = [[p[3] for p in winds[m]] for m in winds if all(p[3] is not None for p in winds[m])]
            codes = next(([p[4] for p in winds[m]] for m in WIND_MODELS if m in winds and all(p[4] is not None for p in winds[m])), None)
            wx.append([[round(sorted(t)[len(t) // 2]) for t in zip(*temps)], codes] if temps and codes else 0)
            row = []
            for m in WAVE_MODELS:
                series = fc.wave.get(m, {}).get(n, {})
                pts = [series.get(f"{date}T{h:02d}") for h in range(0, 24, 3)]
                row.append([round(face(n, *p[:3]) * 100) if p else 0 for p in pts])
            sea.append(row)
            level = [fc.tide.get(n, {}).get(f"{date}T{h:02d}") for h in range(24)]
            tide.append(0 if None in level else [round(x * 100) for x in (min(level), max(level), *level[HOURS[0]:HOURS[-1] + 2])])
        d["w"].append(w)
        d["v"].append(v)
        d["sea"].append(sea)
        d["wx"].append(wx)
        d["tide"].append(tide)
    at = fc.fetched_at.astimezone(TZ)
    d["stamp"] = f"Forecast fetched {at:%A} {at.day} {at:%B %Y} at {clock(at.hour + at.minute / 60)}. This page is refreshed by the evening check."
    return d


def page(fc, now, call, table):
    d = page_data(fc, now, call)
    best = sorted((r for k, rows in table.items() if k >= 1 for r in rows[:1] if d["days"][k]["off"] and r["window"]), key=lambda r: -r["raw"] * r["likely"])
    if best:
        d["open"] = {"day": best[0]["lead"], "beach": NAMES.index(best[0]["beach"])}
    web = ROOT / "surf" / "web"
    js = (web / "score.js").read_text().split("if(typeof module")[0]
    return (web / "page.html").read_text().replace("/*SCORE*/", js).replace("/*DATA*/", json.dumps(d, separators=(",", ":")).replace("</", "<\\/"))


def plan_line(r, origin):
    if not r.get("window"):
        return f"- From {origin}: no window worth it ({r['why']})."
    return f"- From {origin}: alarm {clock(r['alarm'])}, leave {clock(r['leave'])}, in the water {span(r['window'])} at {r['beach']}."


def report(fc, now, events, home, base, call):
    out = [f"# Surf check, {now:%A} {now.day} {now:%B %Y}", ""]
    out += [f"**{e['text']}**" for e in events] or ["Nothing new to say tonight."]
    ks = [k for k in sorted(base) if k >= 1]
    pool = [base[k][0] for k in ks if is_day_off(dt.date.fromisoformat(base[k][0]["date"])) and base[k][0].get("window")]
    if pool:
        b = max(pool, key=lambda r: r["raw"] * r["likely"])
        out += ["", "## Best bet", "", f"{day(b['date'])} at {b['beach']}: {stars(b['stars'])}, {b['likely']}% likely, waves about {b['size']:.1f} m on the face.", ""]
        out += [plan_line(home[b["lead"]][0], "home"), plan_line(b, BASE)]
        g = gentler(base[b["lead"]])
        if g:
            out.append(f"- Big for the smallest surfer. {g['beach']} is gentler at about {g['size']:.1f} m, {stars(g['stars'])}.")
        tides = fc.tides(b["beach"], dt.date.fromisoformat(b["date"]))
        if tides:
            out.append("- Tide, roughly: " + ", ".join(f"{kind} {clock(h)}" for kind, h in tides) + ". Not part of the score.")
        out += ["", f"## Beaches on {day(b['date'])}", ""]
        for r in base[b["lead"]]:
            out.append(f"- {r['beach']}: " + (f"{stars(r['stars'])}, {r['likely']}%, {span(r['window'])}" if r.get("window") else f"no go, {r['why']}"))
    out += ["", f"## Next 14 days, from {BASE}", "", "| Day | Best beach | Stars | Likely | In the water |", "|---|---|---|---|---|"]
    for k in ks:
        r = base[k][0]
        name = day(r["date"]) + (" (off)" if is_day_off(dt.date.fromisoformat(r["date"])) else "")
        out.append(f"| {name} | " + ("no forecast | | | |" if r["missing"] else f"{r['beach'] if r['window'] else 'None'} | {r['stars']:g} | {r['likely']}% | {span(r['window']) if r['window'] else r['why']} |"))
    at = fc.fetched_at.astimezone(TZ)
    out += ["", "## Data notes", "", f"- Forecast fetched {day(at.date())}, {clock(at.hour + at.minute / 60)}. Everything here is forecast, not observed.",
            f"- Answering: {len(fc.wave)} of {len(WAVE_MODELS)} wave forecasts, {len(fc.wind)} of {len(WIND_MODELS)} wind forecasts. Days 9 to 14 rest on two of each."]
    out += [f"- {p}." for p in fc.problems]
    out += ["- Likelihood is an estimate. Beach settings are first guesses until training.", "- No heat, fire or rip warning is given. Look at the water before you paddle out.",
            "- The European wave forecast gives total height only, so it includes local chop.", "- Weather data by [Open-Meteo](https://open-meteo.com/).", ""]
    return "\n".join(out)


def nowcast(fc, now):
    """Our own call for the next day and a half, hour by hour, kept so it can be checked against the surf sites."""
    import statistics
    out = {}
    for k in (0, 1):
        date = now.date() + dt.timedelta(days=k)
        for n in NAMES:
            waves, winds = fc.day("wave", n, date), fc.day("wind", n, date)
            if len(waves) < 2 or len(winds) < 2:
                continue
            for i, h in enumerate(HOURS):
                size = statistics.median(face(n, *w[i][:3]) for w in waves.values())
                v = [(w[i][0], wind_class(n, w[i][0], w[i][1])) for w in winds.values()]
                speed = statistics.median(x[0] for x in v)
                kinds = [x[1] for x in v]
                cls = max(sorted(set(kinds)), key=kinds.count)
                s = hour_score(size, cls, speed)[0] * 5
                out[f"{date}T{h:02d}|{n}"] = {"face_m": round(size, 2), "wind": cls, "kmh": round(speed), "clean": is_clean(cls, speed), "go": s >= SET["likelihood"]["good_stars"]}
    return out
