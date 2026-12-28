"""Gets forecasts from Open-Meteo and turns them into one tidy shape.

Lessons from the first live run (28 Dec 2026) are built in:
  * GFS waves answer 0.0, not null, on land squares, so an all-zero series is a failed model.
  * GFS can file a whole swell under "wind waves", so total height is used when swell is a small share.
  * ECMWF waves have no swell fields at all, only totals.
  * Tide is empty when a wave model is named, so it is asked for on its own.
  * Connections drop now and then, so every call is retried.
"""
import datetime as dt
import gzip
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .config import BEACHES, HOURS, NAMES, SET, TZ, hkey, key

MARINE = "https://marine-api.open-meteo.com/v1/marine"
WEATHER = "https://api.open-meteo.com/v1/forecast"
PAST_WEATHER = "https://historical-forecast-api.open-meteo.com/v1/forecast"

_BASE = "wave_height,wave_direction,wave_period"
_SWELL = ",swell_wave_height,swell_wave_period,swell_wave_direction,wind_wave_height,secondary_swell_wave_height"
WAVE_MODELS = {
    "ecmwf_wam": {"label": "European", "vars": _BASE + ",wave_peak_period"},
    "ncep_gfswave025": {"label": "American", "vars": _BASE + _SWELL},
    "meteofrance_wave": {"label": "French", "vars": _BASE + _SWELL},
    "dwd_gwam": {"label": "German", "vars": _BASE + _SWELL + ",swell_wave_peak_period"},
}
WIND_MODELS = {
    "ecmwf_ifs025": {"label": "European"},
    "gfs_seamless": {"label": "American"},
    "icon_seamless": {"label": "German"},
}
WIND_VARS = "wind_speed_10m,wind_direction_10m,wind_gusts_10m,temperature_2m,weather_code"


class FetchError(Exception):
    pass


def get(url, params, tries=5, pause=2.0):
    full = url + "?" + urllib.parse.urlencode(params, safe=",")
    last = ""
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(full, timeout=60) as reply:
                return json.load(reply)
        except urllib.error.HTTPError as err:
            last = f"HTTP {err.code} {err.read().decode(errors='replace')[:160]}"
            if err.code not in (429, 500, 502, 503, 504):
                raise FetchError(last) from err
        except (OSError, ValueError) as err:
            last = str(err)
        if attempt < tries - 1:
            time.sleep(pause * (attempt + 1))
    raise FetchError(last)


def points(kind, model):
    if model == "ncep_gfswave025":
        return [tuple(b["gfs_point"]) for b in BEACHES]
    return [(b["lat"], b["lon"]) for b in BEACHES]


def fetch_raw(start=None, end=None, only=None):
    """Raw replies, one entry per model. With start and end, reads the archive."""
    raw = {"fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "wave": {}, "wind": {}, "tide": None, "errors": {}}
    span = {"start_date": start, "end_date": end} if start else {"forecast_days": 16, "past_days": 1}
    jobs = [("wave", m, MARINE, c["vars"]) for m, c in WAVE_MODELS.items()]
    jobs += [("wind", m, PAST_WEATHER if start else WEATHER, WIND_VARS) for m in WIND_MODELS]
    if not start:
        jobs.append(("tide", "tide", MARINE, "sea_level_height_msl"))
    for kind, model, url, variables in jobs:
        if only and kind not in only:
            continue
        spots = points(kind, model)
        unique = list(dict.fromkeys(spots))
        params = {"latitude": ",".join(str(p[0]) for p in unique), "longitude": ",".join(str(p[1]) for p in unique),
                  "hourly": variables, "timeformat": "unixtime", **span}
        if kind != "tide":
            params["models"] = model
        if kind == "wind":
            params["wind_speed_unit"] = "kmh"
        try:
            reply = get(url, params)
        except FetchError as err:
            raw["errors"][model] = str(err)
            continue
        reply = reply if isinstance(reply, list) else [reply]
        full = [reply[unique.index(p)] for p in spots]
        if kind == "tide":
            raw["tide"] = full
        else:
            raw[kind][model] = full
    return raw


def save_raw(raw, path):
    with gzip.open(path, "wt") as out:
        json.dump(raw, out, separators=(",", ":"))


def load_raw(path):
    path = Path(path)
    if path.is_dir():
        path = path / "raw.json.gz"
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt") as src:
        return json.load(src)


def _wave_at(h, i):
    """(height, period, direction, chop, second swell, field used) or None."""
    def g(name):
        series = h.get(name)
        return series[i] if series else None
    total = g("wave_height")
    if not total:
        return None
    swell = g("swell_wave_height")
    if swell and swell >= SET["swell_share"]["value"] * total:
        out = (swell, g("swell_wave_peak_period") or g("swell_wave_period"), g("swell_wave_direction"),
               g("wind_wave_height"), g("secondary_swell_wave_height"), "swell")
    else:
        out = (total, g("wave_peak_period") or g("wave_period"), g("wave_direction"), None, None, "total")
    return None if None in out[:3] or not out[1] else out


def _wind_at(h, i):
    def g(name):
        series = h.get(name)
        return series[i] if series else None
    out = (g("wind_speed_10m"), g("wind_direction_10m"), g("wind_gusts_10m"), g("temperature_2m"), g("weather_code"))
    return None if None in out[:2] else out


class Forecast:
    """wave[model][beach][local hour] and wind[model][beach][local hour]."""

    def __init__(self, raw):
        self.fetched_at = dt.datetime.fromisoformat(raw["fetched_at"])
        self.wave, self.wind, self.tide, self.problems = {}, {}, {}, []
        for kind, models, reader, probe in (("wave", WAVE_MODELS, _wave_at, "wave_height"), ("wind", WIND_MODELS, _wind_at, "wind_speed_10m")):
            store = getattr(self, kind)
            for model, info in models.items():
                name = f"{info['label']} {kind}s" if kind == "wave" else f"{info['label']} wind"
                if model in raw["errors"] or model not in raw[kind]:
                    self.problems.append(f"{name}: no answer")
                    continue
                per_beach = {}
                for beach, reply in zip(NAMES, raw[kind][model]):
                    h = reply["hourly"]
                    values = [v for v in h.get(probe, []) if v is not None]
                    if not values:
                        self.problems.append(f"{name}: answered with empty data at {beach}")
                        continue
                    if kind == "wave" and max(values) == 0:
                        self.problems.append(f"{name}: all zeros at {beach}, treated as missing")
                        continue
                    series = {}
                    for i, stamp in enumerate(h["time"]):
                        point = reader(h, i)
                        if point:
                            series[key(dt.datetime.fromtimestamp(stamp, dt.timezone.utc))] = point
                    per_beach[beach] = series
                if per_beach:
                    store[model] = per_beach
        for beach, reply in zip(NAMES, raw.get("tide") or []):
            h = reply["hourly"]
            self.tide[beach] = {key(dt.datetime.fromtimestamp(t, dt.timezone.utc)): v for t, v in zip(h["time"], h["sea_level_height_msl"]) if v is not None}

    def age_hours(self, now):
        return (now - self.fetched_at).total_seconds() / 3600

    def day(self, kind, beach, day):
        """Models that cover every daylight hour of the day, as {model: [values by hour]}."""
        out = {}
        for model, per_beach in getattr(self, kind).items():
            series = per_beach.get(beach, {})
            row = [series.get(hkey(day, h)) for h in HOURS]
            if all(row):
                out[model] = row
        return out

    def tides(self, beach, day):
        """Approximate high and low times. Shown, never scored."""
        s = self.tide.get(beach, {})
        start = dt.datetime.combine(day, dt.time(0), TZ)
        ks = [key(start + dt.timedelta(hours=i)) for i in range(-1, 25)]
        v = [s.get(k) for k in ks]
        out = []
        for i in range(1, 25):
            a, b, c = v[i - 1:i + 2]
            if None in (a, b, c):
                continue
            if b > a and b >= c:
                out.append(("high", i - 1))
            elif b < a and b <= c:
                out.append(("low", i - 1))
        return out
