"""The surf rules: wave face at a beach, wind class, hourly score, windows and likelihood."""
import datetime as dt
import math
import statistics

from .config import BEACHES, HOURS, SET, is_day_off

G = 9.81
SZ, WD, EV, TR, LK, WI = (SET[k] for k in ("size", "wind", "evenness", "travel", "likelihood", "window"))
BY_NAME = {b["name"]: b for b in BEACHES}


def lerp(x, pts):
    if x <= pts[0][0]:
        return pts[0][1]
    for (a, b), (c, d) in zip(pts, pts[1:]):
        if x <= c:
            return b + (d - b) * (x - a) / (c - a)
    return pts[-1][1]


def angle(a, b):
    return abs((a - b + 180) % 360 - 180)


def face(beach, height, period, direction):
    """Wave face in metres at the beach, from open-water height, period and direction."""
    b = BY_NAME[beach]
    breaking = 0.39 * G ** 0.2 * (period * height ** 2) ** 0.4
    turn = math.sqrt(max(0.0, math.cos(math.radians(angle(direction, b["faces"])))))
    return breaking * max(b["wrap_floor"], turn) * b["shelter"] * b["tune"]


def wind_class(beach, speed, direction):
    if speed < WD["glassy_below"]:
        return "glassy"
    off = angle(direction, (BY_NAME[beach]["faces"] + 180) % 360)
    for name, limit in WD["angles"].items():
        if off <= limit:
            return name
    return "onshore"


def is_clean(cls, speed):
    return cls == "glassy" or (cls in ("offshore", "cross-off") and speed <= WD["clean_max"])


def evenness(height, period, chop=None, second=None):
    e = lerp(period, EV["period"])
    if chop:
        e *= lerp(chop / height, EV["chop"])
    if second:
        e *= lerp(second / height, EV["second"])
    return e


def hour_score(size, cls, speed, even=1.0):
    """(score 0 to 1, reason it is out). Size is wave face in metres."""
    if size < SZ["flat"]:
        return 0.0, "too small"
    if size > SZ["max"]:
        return 0.0, "too big"
    if speed > WD["any_nogo"] or (cls == "onshore" and speed > WD["onshore_nogo"]):
        return 0.0, "too windy"
    wind = lerp(speed, WD["stars"][cls]) / 5
    trim = even ** EV["power"]
    if size < SZ["sweet_low"]:
        if not is_clean(cls, speed):
            return 0.0, "small and not clean"
        return min(lerp(size, SZ["small_stars"]) / 5, wind * trim), ""
    return lerp(size, SZ["stars"]) / 5 * wind * trim, ""


def half(x):
    """Nearest half star, halves rounding up."""
    return math.floor(x * 2 + 0.5) / 2


def sun(day, beach):
    """(first light, sunset) as local decimal hours. Works offline."""
    from .config import TZ
    b = BY_NAME[beach]
    g = 2 * math.pi / 365 * (day.timetuple().tm_yday - 0.5)
    eq = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    dec = 0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g)
    lat = math.radians(b["lat"])

    def at(alt, sign):
        ha = math.degrees(math.acos((math.sin(math.radians(alt)) - math.sin(lat) * math.sin(dec)) / (math.cos(lat) * math.cos(dec))))
        minutes = 720 - 4 * (b["lon"] + sign * ha) - eq
        t = (dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc) + dt.timedelta(minutes=minutes)).astimezone(TZ)
        return t.hour + t.minute / 60
    return at(-6, 1), at(-0.833, -1)


def lead_hours(beach, start):
    drive = BY_NAME[beach]["drive_home" if start == "home" else "drive_base"]
    return (TR["get_ready_min"] + drive + TR["suit_up_min"]) / 60


def first_reachable(beach, day, start, now=None):
    floor = TR["floor_home" if start == "home" else "floor_base"]
    first = max(sun(day, beach)[0], floor + lead_hours(beach, start))
    if now is not None and now.date() == day:
        first = max(first, now.hour + now.minute / 60 + lead_hours(beach, start))
    return math.ceil(first - 1e-9)


def weight(lead):
    return lerp(lead, LK["weight"])


def score_day(fc, beach, day, lead, start="home", now=None):
    """One beach on one day: stars, likelihood, best window and why."""
    waves, winds = fc.day("wave", beach, day), fc.day("wind", beach, day)
    out = {"beach": beach, "date": day.isoformat(), "lead": lead, "start": start, "wave_models": sorted(waves), "wind_models": sorted(winds)}
    if not waves or not winds:
        return {**out, "missing": True, "stars": None, "raw": 0, "likely": None, "window": None, "why": "no forecast"}
    a = first_reachable(beach, day, start, now)
    last = int(sun(day, beach)[1] - WI["sunset_margin_h"])
    h0, n = HOURS[0], len(HOURS)
    stars, wins, why = [], {}, []
    hour_scores, hour_whys = [[] for _ in HOURS], [[] for _ in HOURS]
    # rounded the same way as the page data, so both give the same answer
    faces = {m: [round(face(beach, *w[:3]), 3) for w in row] for m, row in waves.items()}
    evens = {m: [round(evenness(w[0], w[1], w[3], w[4]), 3) for w in row] for m, row in waves.items()}
    classes = {m: [(v[0], wind_class(beach, v[0], v[1])) for v in row] for m, row in winds.items()}
    for wm in waves:
        for vm in winds:
            cells = [hour_score(faces[wm][i], classes[vm][i][1], classes[vm][i][0], evens[wm][i]) for i in range(n)]
            for i, (s, r) in enumerate(cells):
                hour_scores[i].append(s)
                hour_whys[i].append(r)
            best = 0.0
            for length in WI["lengths"]:
                for h in range(max(a, h0), min(last - length, HOURS[-1] - length) + 1):
                    seg = [cells[x - h0][0] for x in range(h, h + length + 1)]
                    if min(seg) > 0:
                        q = sum(seg) / len(seg) + 0.005 * length
                        wins.setdefault((h, h + length), []).append(q)
                        best = max(best, q)
            stars.append(min(5.0, half(best * 5)))
            if not best:
                reasons = [r for _, r in cells if r]
                why.append(max(set(reasons), key=reasons.count) if reasons else "no window long enough")
    share = sum(s >= LK["good_stars"] for s in stars) / len(stars)
    w = weight(lead)
    p = min(LK["cap"], w * share + (1 - w) * LK["base"])
    raw = statistics.median(stars)
    shown = half(raw)
    window = max(wins, key=lambda k: (sum(wins[k]), -k[0])) if wins and shown else None
    mid = [statistics.median(faces[m][i] for m in faces) for i in range(n)]
    out.update(missing=False, stars=shown, raw=raw, share=round(share, 3), likely=int(math.floor(p * 20 + 0.5) * 5), window=window,
               why=max(sorted(set(why)), key=why.count) if why else "", first=a, last=last,
               hours=[round(statistics.median(s), 3) for s in hour_scores],
               hour_why=[max(sorted(set(r)), key=r.count) for r in hour_whys],
               face=[round(x, 2) for x in mid],
               face_range=[round(min(min(f) for f in faces.values()), 2), round(max(max(f) for f in faces.values()), 2)])
    if window:
        seg = range(window[0] - h0, window[1] - h0 + 1)
        lead_h = lead_hours(beach, start)
        out.update(size=round(statistics.median(mid[i] for i in seg), 2), alarm=window[0] - lead_h,
                   leave=window[0] - lead_h + TR["get_ready_min"] / 60)
    return out


def rank(rows, start="home"):
    order = {b["name"]: i for i, b in enumerate(BEACHES)}
    drive = "drive_home" if start == "home" else "drive_base"
    return sorted(rows, key=lambda r: (-(r["raw"] * (r["likely"] or 0)), -(r["stars"] or 0), BY_NAME[r["beach"]][drive], order[r["beach"]]))


def score_all(fc, now, leads, start="home"):
    """{lead: [ranked beaches]} for the days asked for."""
    out = {}
    for k in leads:
        day = now.date() + dt.timedelta(days=k)
        out[k] = rank([score_day(fc, b["name"], day, k, start, now) for b in BEACHES], start)
    return out


def gentler(rows):
    """A smaller beach that still works, when the top one is over the sweet spot."""
    top = rows[0]
    if not top.get("window") or top["size"] <= SZ["sweet_high"]:
        return None
    others = [r for r in rows[1:] if r.get("window") and r["stars"] >= LK["good_stars"] and r["size"] <= SZ["sweet_high"]]
    return others[0] if others else None


def day_off(day):
    return is_day_off(day)
