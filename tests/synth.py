"""Builds replies shaped like Open-Meteo's, from plain functions of beach and local time."""
import datetime as dt
import tempfile
from pathlib import Path

from surf.config import BEACHES, NAMES, ROOT, TZ
from surf.fetch import WAVE_MODELS, WIND_MODELS, Forecast, load_raw, save_raw

# The saved forecast was recorded at these six places, in this order. Each beach borrows its nearest one,
# so beaches can be added without recording again. Good for testing the code, not for judging a beach.
RECORDED = [(-38.343, 144.325), (-38.428, 144.187), (-38.413, 144.190), (-38.470, 144.100), (-38.541, 143.978), (-38.636, 143.892)]


def _live():
    saved = load_raw(ROOT / "tests/fixtures/live-2026-12-28.json.gz")
    near = [min(range(6), key=lambda i: (b["lat"] - RECORDED[i][0]) ** 2 + (b["lon"] - RECORDED[i][1]) ** 2) for b in BEACHES]
    for kind in ("wave", "wind"):
        saved[kind] = {m: [rows[i] for i in near] for m, rows in saved[kind].items()}
    saved["tide"] = [saved["tide"][i] for i in near]
    path = Path(tempfile.mkdtemp()) / "live.json.gz"
    save_raw(saved, path)
    return str(path)


LIVE = _live()
FACES = {b["name"]: b["faces"] for b in BEACHES}


def offshore(beach):
    return (FACES[beach] + 180) % 360


def raw(now, wave, wind, days=17, null=(), errors=(), zero=()):
    """wave(beach, local) -> (height, period, direction). wind(beach, local) -> (speed, direction)."""
    start = dt.datetime.combine(now.astimezone(dt.timezone.utc).date(), dt.time(0), dt.timezone.utc) - dt.timedelta(days=1)
    stamps = [start + dt.timedelta(hours=i) for i in range(days * 24 + 24)]
    local = [s.astimezone(TZ) for s in stamps]
    t = [int(s.timestamp()) for s in stamps]
    out = {"fetched_at": now.astimezone(dt.timezone.utc).isoformat(timespec="seconds"), "wave": {}, "wind": {}, "tide": None, "errors": {m: "blocked" for m in errors}}
    for m in WAVE_MODELS:
        if m in errors:
            continue
        rows = []
        for b in NAMES:
            v = [wave(b, x) for x in local]
            blank = [None] * len(t)
            flat = [0.0] * len(t)
            h = [x[0] for x in v] if m not in null else blank
            if m in zero:
                h = flat
            hourly = {"time": t, "wave_height": h, "wave_period": [x[1] for x in v] if m not in null else blank, "wave_direction": [x[2] for x in v] if m not in null else blank}
            if m == "ecmwf_wam":
                hourly["wave_peak_period"] = hourly["wave_period"]
            else:
                hourly.update(swell_wave_height=h, swell_wave_period=hourly["wave_period"], swell_wave_direction=hourly["wave_direction"],
                              wind_wave_height=flat if m not in null else blank, secondary_swell_wave_height=flat if m not in null else blank)
            rows.append({"hourly": hourly})
        out["wave"][m] = rows
    for m in WIND_MODELS:
        if m in errors:
            continue
        rows = []
        for b in NAMES:
            v = [wind(b, x) for x in local]
            blank = [None] * len(t)
            ok = m not in null
            rows.append({"hourly": {"time": t, "wind_speed_10m": [x[0] for x in v] if ok else blank, "wind_direction_10m": [x[1] for x in v] if ok else blank,
                                    "wind_gusts_10m": [x[0] * 1.3 for x in v] if ok else blank, "temperature_2m": [20.0] * len(t) if ok else blank, "weather_code": [1] * len(t) if ok else blank}})
        out["wind"][m] = rows
    return out


def fc(now, wave, wind, **kw):
    return Forecast(raw(now, wave, wind, **kw))


GOOD = lambda b, t: (1.05, 12.0, 200)          # about 1.2 m on the face at Fairhaven
FLAT = lambda b, t: (0.05, 8.0, 200)
GLASS = lambda b, t: (4.0, offshore(b))
ONSHORE = lambda b, t: (35.0, FACES[b])
