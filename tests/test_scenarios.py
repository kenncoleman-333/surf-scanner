"""One test per numbered scenario in the brief, in order, then the faults found on live data."""
import datetime as dt
import json

import pytest

from surf import alerts, training
from surf.__main__ import main
from surf.config import BEACHES, HOURS, NAMES, SET, TZ, now_local
from surf.fetch import Forecast, load_raw
from surf.score import face, first_reachable, gentler, hour_score, lead_hours, rank, score_all, score_day, sun, wind_class
from synth import FACES, FLAT, GLASS, GOOD, LIVE, ONSHORE, fc, offshore, raw

MON = now_local("2027-02-01T19:00")   # Monday evening. Sat 6 and Sun 7 Feb are 5 and 6 days out
SAT, SUN = dt.date(2027, 2, 6), dt.date(2027, 2, 7)


def evening(f, now, state=None, mode="evening"):
    leads = range(0, 1) if mode == "morning" else range(1, 15)
    return alerts.decide(state or alerts.new_state(), now, mode, score_all(f, now, leads, "home"), score_all(f, now, leads, "base"), f.age_hours(now))


def kinds(events):
    return [e["kind"] for e in events]


def test_01_big_southwest_swell_favours_the_sheltered_point():
    f = fc(MON, lambda b, t: (3.0, 14.0, 225), lambda b, t: (12.0, offshore(b)))
    rows = rank([score_day(f, n, SAT, 5) for n in NAMES])
    by = {r["beach"]: r for r in rows}
    assert by["Fairhaven"]["why"] == by["Anglesea Main"]["why"] == "too big"
    assert rows[0]["beach"] == "Point Roadknight" and 0.9 <= rows[0]["size"] <= 1.4


def test_02_strong_onshore_everywhere_is_a_no():
    f = fc(MON, GOOD, ONSHORE)
    assert all(score_day(f, n, SAT, 5)["stars"] <= 1 for n in NAMES)
    assert evening(f, MON)[0] == []


def test_03_small_needs_to_be_clean():
    small = lambda b, t: (0.52, 11.0, 200)
    ok = score_day(fc(MON, small, GLASS), "Fairhaven", SAT, 1)
    assert 0.6 <= ok["size"] <= 0.8 and 3 <= ok["stars"] <= 3.5
    cross = lambda b, t: (15.0, (FACES[b] + 90) % 360)
    assert score_day(fc(MON, small, cross), "Fairhaven", SAT, 1)["stars"] == 0
    light_off = lambda b, t: (13.0, offshore(b))
    assert score_day(fc(MON, small, light_off), "Fairhaven", SAT, 1)["stars"] >= 3


def test_05_alarm_maths_and_the_floor():
    f = fc(MON, GOOD, GLASS)
    home, base = score_day(f, "Fairhaven", SAT, 5, "home"), score_day(f, "Fairhaven", SAT, 5, "base")
    assert lead_hours("Fairhaven", "home") == 2.75
    assert home["window"][0] == 8 and home["alarm"] == 5.25 and home["leave"] == 6.25
    assert base["window"][0] == 7 and base["alarm"] >= 5.0
    assert home["alarm"] >= SET["travel"]["floor_home"]


def test_06_daylight_saving_day():
    day = dt.date(2027, 4, 4)
    before, after = sun(day - dt.timedelta(days=1), "Fairhaven"), sun(day, "Fairhaven")
    assert 0.9 < before[0] - after[0] < 1.1 and 0.9 < before[1] - after[1] < 1.1
    now = now_local("2027-04-01T19:00")
    glassy_from_nine = lambda b, t: (4.0, offshore(b)) if t.hour >= 9 else (45.0, FACES[b])
    assert score_day(fc(now, GOOD, glassy_from_nine), "Fairhaven", day, 3)["window"][0] == 9


def test_07_missing_is_never_flat(tmp_path):
    f = fc(MON, GOOD, GLASS, null=["ncep_gfswave025"])
    assert "ncep_gfswave025" not in f.wave and any("American waves" in p for p in f.problems)
    assert score_day(f, "Fairhaven", SAT, 5)["stars"] >= 4
    dead = fc(MON, GOOD, GLASS, errors=["ecmwf_wam", "ncep_gfswave025", "meteofrance_wave", "dwd_gwam"])
    row = score_day(dead, "Fairhaven", SAT, 5)
    assert row["missing"] and row["stars"] is None
    ev, st = evening(dead, MON)
    assert kinds(ev) == ["problem"] and "No surf forecast" in ev[0]["text"]
    assert evening(dead, MON + dt.timedelta(days=1), st)[0] == []


def test_08_perfect_day_twelve_days_out_is_only_a_watch():
    now = now_local("2027-01-25T19:00")
    good_late = lambda b, t: GOOD(b, t) if t.date() >= SAT else FLAT(b, t)
    ev, _ = evening(fc(now, good_late, GLASS), now)
    assert "book" not in kinds(ev) and "watch" in kinds(ev)


def test_09_book_then_collapse_is_called_off_once():
    ev, st = evening(fc(MON, GOOD, GLASS), MON)
    assert "book" in kinds(ev)
    tue = MON + dt.timedelta(days=1)
    ev, st = evening(fc(tue, GOOD, ONSHORE), tue, st)
    assert kinds(ev) == ["off"] and "Called off" in ev[0]["text"]
    wed = MON + dt.timedelta(days=2)
    assert evening(fc(wed, GOOD, ONSHORE), wed, st)[0] == []


def test_10_same_input_twice_is_silent():
    f = fc(MON, GOOD, GLASS)
    ev, st = evening(f, MON)
    assert ev and evening(f, MON, st)[0] == []


def test_11_size_gate_is_exact():
    assert SET["size"]["flat"] == pytest.approx(1.5 * 0.3048)      # one and a half feet on the face
    assert hour_score(0.457, "glassy", 5) == (0.0, "too small")
    assert hour_score(0.458, "glassy", 5)[0] > 0
    assert hour_score(1.79, "glassy", 5)[0] > 0
    assert hour_score(1.81, "glassy", 5) == (0.0, "too big")


@pytest.mark.parametrize("day", [dt.date(2027, 1, 2), dt.date(2027, 6, 19), dt.date(2027, 9, 25)])
def test_12_never_before_first_light(day):
    now = dt.datetime.combine(day - dt.timedelta(days=2), dt.time(19), TZ)
    f = fc(now, GOOD, GLASS)
    for n in NAMES:
        for start in ("home", "base"):
            r = score_day(f, n, day, 2, start)
            if r["window"]:
                assert r["window"][0] >= sun(day, n)[0] and r["window"][1] <= sun(day, n)[1] - 0.99


def test_13_stale_data_gives_no_go():
    fri = now_local("2027-02-05T19:00")
    f = fc(fri, GOOD, GLASS)
    assert "go" in kinds(evening(f, fri)[0])
    late = fri + dt.timedelta(hours=13)
    f2 = fc(fri, GOOD, GLASS)
    ev, _ = alerts.decide(alerts.new_state(), late, "morning", score_all(f2, late, [0], "home"), score_all(f2, late, [0], "base"), f2.age_hours(late))
    assert "go" not in kinds(ev)


def test_14_fairhaven_anchor():
    assert 0.6 <= face("Fairhaven", 0.98, 12, 245) <= 1.0


def reading(day, site_go, our_go, size=1.2, ours=1.2):
    return {"seen": f"2027-02-{day:02d}T09:00+11:00", "beach": "Fairhaven", "size_m": size, "our_m": ours, "site_go": site_go, "our_go": our_go}


def test_15_always_no_cannot_pass_training():
    today = dt.date(2027, 2, 28)
    truth = [(d, d % 3 == 0) for d in range(2, 28) for _ in range(2)]
    never = training.agree([reading(d, g, False) for d, g in truth], today)
    good = training.agree([reading(d, g, g) for d, g in truth], today)
    assert not never["passed"] and not never["tests"]["not just always no"]
    assert good["passed"]
    big = [reading(d, g, g) for d, g in truth] + [reading(27, False, True, size=1.9)]
    assert not training.agree(big, today)["passed"]


def test_16_two_scales_agree_on_the_same_wave():
    assert abs(training.to_face(3, "surfers_feet") - training.to_face(5.25, "face_feet")) < 0.3
    with pytest.raises(ValueError):
        training.to_face(1.5, "open_water_metres")


@pytest.mark.parametrize("wind", [GLASS, ONSHORE])
def test_17_thursday_always_speaks(wind):
    thu = now_local("2027-02-04T19:00")
    ev, _ = evening(fc(thu, GOOD, wind), thu)
    assert "summary" in kinds(ev)


# Found on live data, 28 December 2026

def test_live_zero_swell_is_missing_not_flat():
    f = fc(MON, GOOD, GLASS, zero=["ncep_gfswave025"])
    assert "ncep_gfswave025" not in f.wave and any("all zeros" in p for p in f.problems)


def test_live_swell_filed_as_wind_waves_uses_the_total():
    r = raw(MON, lambda b, t: (3.34, 13.3, 233), GLASS)
    for row in r["wave"]["ncep_gfswave025"]:
        row["hourly"]["swell_wave_height"] = [0.0] * len(row["hourly"]["time"])
    f = Forecast(r)
    point = f.day("wave", "Wye River", SAT)["ncep_gfswave025"][3]
    assert point[0] == 3.34 and point[5] == "total"


def test_live_european_waves_count_without_swell_fields():
    f = Forecast(load_raw(LIVE))
    assert len(f.wave) == 4 and len(f.wind) == 3 and f.problems == []
    assert "ecmwf_wam" in f.day("wave", "Fairhaven", dt.date(2027, 1, 10))
    assert f.tides("Fairhaven", dt.date(2026, 12, 30))


# Rules added after the look-back

def test_one_good_day_is_not_a_trip():
    f = fc(MON, lambda b, t: GOOD(b, t) if t.date() == SAT else FLAT(b, t), GLASS)
    assert "book" not in kinds(evening(f, MON)[0])


def test_strong_side_wind_is_not_three_stars():
    assert hour_score(1.2, "cross-off", 25)[0] * 5 < 3 and hour_score(1.2, "cross", 15)[0] * 5 < 3
    assert hour_score(1.2, "offshore", 12)[0] * 5 > 4.5


def test_booked_trip_losing_a_day_says_so_once():
    ev, st = evening(fc(MON, GOOD, GLASS), MON)
    tue = MON + dt.timedelta(days=1)
    f = fc(tue, lambda b, t: FLAT(b, t) if t.date() == SUN else GOOD(b, t), GLASS)
    ev, st = evening(f, tue, st)
    assert kinds(ev) == ["change"] and "Sun 7" in ev[0]["text"]
    assert evening(f, tue, st)[0] == []


def test_long_weekend_that_shifts_gives_one_message():
    now = now_local("2027-03-02T19:00")                      # Labour Day weekend, 6 to 8 March
    st = {**alerts.new_state(), "groups": {"2027-03-06": {"stage": "book", "days": ["2027-03-06"], "last": "2027-03-08", "again": False}}}
    f = fc(now, lambda b, t: FLAT(b, t) if t.date() == dt.date(2027, 3, 6) else GOOD(b, t), GLASS)
    ev, st = evening(f, now, st)
    assert "off" not in kinds(ev) and kinds(ev).count("change") == 1   # the next weekend may be a watch too
    assert "Change of days" in [e for e in ev if e["kind"] == "change"][0]["text"]
    assert evening(f, now, st)[0] == []


def test_missing_data_never_calls_a_trip_off():
    _, st = evening(fc(MON, GOOD, GLASS), MON)
    tue = MON + dt.timedelta(days=1)
    ev, st2 = evening(fc(tue, GOOD, GLASS, errors=["ecmwf_wam", "ncep_gfswave025", "meteofrance_wave", "dwd_gwam"]), tue, st)
    assert kinds(ev) == ["problem"] and st2["groups"] == st["groups"]


def test_too_few_models_means_no_book_and_no_go():
    lone = ["ncep_gfswave025", "meteofrance_wave", "dwd_gwam"]
    assert "book" not in kinds(evening(fc(MON, GOOD, GLASS, errors=lone), MON)[0])
    fri = now_local("2027-02-05T19:00")
    assert "go" not in kinds(evening(fc(fri, GOOD, GLASS, errors=lone), fri)[0])


TWO_WINDS_OUT = ["ecmwf_ifs025", "icon_seamless"]


def test_one_wind_source_never_drops_a_day_or_calls_a_trip_off():
    _, st = evening(fc(MON, GOOD, GLASS), MON)
    tue, wed = MON + dt.timedelta(days=1), MON + dt.timedelta(days=2)
    lost_sunday = lambda b, t: FLAT(b, t) if t.date() == SUN else GOOD(b, t)
    for wave, wind, kind in ((lost_sunday, GLASS, "change"), (GOOD, ONSHORE, "off")):
        ev, held = evening(fc(tue, wave, wind, errors=TWO_WINDS_OUT), tue, st)
        assert ev == [] and held["groups"] == st["groups"]
        assert kinds(evening(fc(wed, wave, wind), wed, held)[0]) == [kind]      # said as soon as the winds are back
        assert kinds(evening(fc(tue, wave, wind, errors=TWO_WINDS_OUT[:1]), tue, st)[0]) == [kind]      # two winds are enough


def test_one_wind_source_never_says_still_on():
    _, st = evening(fc(MON, GOOD, GLASS), MON)
    fri = now_local("2027-02-05T19:00")
    for wind in (GLASS, ONSHORE):
        ev, after = evening(fc(fri, GOOD, wind, errors=TWO_WINDS_OUT), fri, st)
        assert ev == [] and not after["groups"]["2027-02-06"].get("final")
    assert "still" in kinds(evening(fc(fri, GOOD, GLASS), fri, st)[0])


def test_change_only_vouches_for_days_it_can_judge():
    _, st = evening(fc(MON, GOOD, GLASS), MON)
    tue = MON + dt.timedelta(days=1)
    f = fc(tue, lambda b, t: FLAT(b, t) if t.date() == SAT else GOOD(b, t), GLASS)
    for m in TWO_WINDS_OUT:
        for series in f.wind[m].values():
            for k in [k for k in series if k.startswith("2027-02-07")]:
                del series[k]
    ev, _ = evening(f, tue, st)
    assert kinds(ev) == ["change"] and "Sat 6" in ev[0]["text"] and "still" not in ev[0]["text"] and len(ev[0]["text"]) <= 140


def test_morning_with_one_wind_source_says_look_not_called_off():
    sat = now_local("2027-02-06T04:11")
    _, st = evening(fc(sat, GOOD, GLASS), sat, mode="morning")
    ev, after = evening(fc(sat, GOOD, ONSHORE, errors=TWO_WINDS_OUT), sat, st, "morning")
    assert kinds(ev) == ["problem"] and "Look at a camera" in ev[0]["text"] and after["days"] == st["days"]
    assert evening(fc(sat, GOOD, GLASS, errors=TWO_WINDS_OUT), sat, st, "morning")[0] == []


def booked_for_thursday(days=("2027-02-06", "2027-02-07")):
    return {**alerts.new_state(), "groups": {"2027-02-06": {"stage": "book", "days": list(days), "last": "2027-02-07", "again": False, "final": True}}}


def weekly(f, now, state=None):
    ev, _ = evening(f, now, state)
    found = [e for e in ev if e["kind"] == "summary"]
    assert len(found) == 1 and len(found[0]["text"]) <= 140
    return found[0]["text"]


@pytest.mark.parametrize("wind", [GLASS, ONSHORE])
def test_thursday_summary_never_judges_on_one_wind_source(wind):
    thu = now_local("2027-02-04T19:00")
    thin = fc(thu, GOOD, wind, errors=TWO_WINDS_OUT)
    text = weekly(thin, thu, booked_for_thursday())
    assert "not enough forecasts to judge Sat 6 and Sun 7 Feb" in text and text.endswith("The last call stands.")
    text = weekly(thin, thu)
    assert "not enough forecasts to judge" in text and "last call" not in text
    assert "drive" not in text and "Best is" not in text


def test_thursday_summary_still_speaks_plainly_with_two_wind_sources():
    thu = now_local("2027-02-04T19:00")
    assert "not worth the drive" in weekly(fc(thu, GOOD, ONSHORE, errors=TWO_WINDS_OUT[:1]), thu)
    assert weekly(fc(thu, GOOD, GLASS, errors=TWO_WINDS_OUT[:1]), thu, booked_for_thursday()).startswith("Still on: Sat 6 and Sun 7 Feb.")


def test_thursday_summary_leaves_out_a_day_already_dropped():
    thu = now_local("2027-02-04T19:00")
    f = fc(thu, lambda b, t: FLAT(b, t) if t.date() == SUN else GOOD(b, t), GLASS)
    for state in (booked_for_thursday(["2027-02-06"]), booked_for_thursday()):      # dropped earlier, and dropped tonight
        text = weekly(f, thu, state)
        assert text.startswith("Still on: Sat 6 Feb.") and "Sun 7" not in text


def test_thursday_summary_separates_days_it_can_and_cannot_judge():
    thu = now_local("2027-02-04T19:00")
    f = fc(thu, GOOD, ONSHORE)
    for m in TWO_WINDS_OUT:
        for series in f.wind[m].values():
            for k in [k for k in series if k.startswith("2027-02-07")]:
                del series[k]
    text = weekly(f, thu)
    assert "Sat 6 Feb not worth the drive" in text and "Not enough forecasts to judge Sun 7 Feb" in text


def test_morning_only_talks_about_today():
    sat = now_local("2027-02-06T04:11")
    ev, st = evening(fc(sat, GOOD, GLASS), sat, mode="morning")
    assert kinds(ev) == ["go"] and ev[0]["dates"] == ["2027-02-06"]
    assert evening(fc(sat, GOOD, GLASS), sat, st, "morning")[0] == []
    ev, st = evening(fc(sat, GOOD, ONSHORE), sat, st, "morning")
    assert kinds(ev) == ["off"]
    wed = now_local("2027-02-03T04:11")
    assert evening(fc(wed, GOOD, GLASS), wed, mode="morning")[0] == []


def test_go_always_says_check_the_water():
    fri = now_local("2027-02-05T19:00")
    text = [e for e in evening(fc(fri, GOOD, GLASS), fri)[0] if e["kind"] == "go"][0]["text"]
    assert text.endswith(("Check the water before you paddle out.", "Check the water first.")) and len(text) <= 140


def test_gentler_beach_named_when_big():
    f = fc(MON, lambda b, t: (1.32, 13.0, 195), GLASS)
    rows = rank([score_day(f, n, SAT, 5) for n in NAMES])
    top = [r for r in rows if r["beach"] == "Fairhaven"] + [r for r in rows if r["beach"] != "Fairhaven"]
    assert top[0]["size"] > 1.4 and gentler(top)["size"] <= 1.4


def test_run_from_saved_live_forecast(tmp_path):
    a = ["run", "--fixtures", LIVE, "--now", "2026-12-28T19:00", "--state", str(tmp_path / "s"), "--out", str(tmp_path / "o")]
    assert main(a) == 0
    msg = json.loads((tmp_path / "o/message.json").read_text())
    assert msg["notify"] and len(msg["text"]) <= 140 and msg["sample"]
    assert "SAMPLE DATA" in (tmp_path / "o/report.md").read_text() and "SAMPLE DATA" in (tmp_path / "o/index.html").read_text()
    assert main(a) == 0
    assert not json.loads((tmp_path / "o/message.json").read_text())["notify"]
    assert main(["plan", "--date", "2027-01-02", "--beach", "Fair", "--out", str(tmp_path / "o")]) == 0


def test_stale_or_unmatched_readings_are_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(training, "LOG", tmp_path / "obs.jsonl")
    cast = {"2027-02-06T09|Fairhaven": {"face_m": 1.1, "wind": "glassy", "kmh": 5, "clean": True, "go": True}}
    row = training.observe("surfline", "Fairhaven", "2027-02-06T10:00", 3, 4, "face_feet", "glassy", cast)
    assert row["site_go"] and row["our_go"]
    for bad in ("2027-02-06T13:30", ""):
        with pytest.raises(ValueError):
            training.observe("surfline", "Fairhaven", bad, 3, 4, "face_feet", "glassy", cast)


def test_look_back_uses_the_alert_rules(tmp_path, capsys):
    now = now_local("2027-02-01T00:30")
    good_weekend = lambda b, x: GOOD(b, x) if x.date() in (SAT, SUN) else FLAT(b, x)
    from surf import fetch
    fetch.save_raw(raw(now, good_weekend, GLASS, days=20), tmp_path / "past-2027-02-01-2027-02-14.json.gz")
    assert main(["backtest", "--start", "2027-02-01", "--end", "2027-02-14", "--cache", str(tmp_path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["weekends"] == 2 and out["booked"] == ["2027-02-06"] and out["go_days"] == 2


def test_drive_times_cover_every_beach_and_match_published_ones():
    from surf.places import drives
    by = {p["name"]: dict(zip(NAMES, p["minutes"])) for p in drives()}
    assert all(0 < m < 180 for p in by.values() for m in p.values())
    # published: Melbourne to Aireys Inlet 1 h 45, Torquay to Lorne 50 min, Geelong to Lorne about an hour
    assert abs(by["Melbourne"]["Fairhaven"] - 105) <= 10 and abs(by["Torquay"]["Lorne Main"] - 50) <= 10 and abs(by["Geelong"]["Lorne Main"] - 60) <= 15
