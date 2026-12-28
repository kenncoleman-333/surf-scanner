"""python -m surf <command>. See README.md."""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from . import alerts, backtest, fetch, output, training
from .config import NAMES, ROOT, SET, now_local
from .score import score_all
from .words import clock, day, span, stars

STATE, OUT = ROOT / "state", ROOT / "out"


def read(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


def cmd_doctor(args):
    raw = fetch.fetch_raw()
    fc, bad = fetch.Forecast(raw), 0
    for kind, models in (("wave", fetch.WAVE_MODELS), ("wind", fetch.WIND_MODELS)):
        for model, info in models.items():
            per = getattr(fc, kind).get(model)
            if not per:
                bad += 1
                print(f"FAIL  {info['label']:9} {kind:5} {raw['errors'].get(model, 'answered, but with nothing usable')}")
                continue
            now = now_local()
            full = [sum(model in fc.day(kind, b, now.date() + dt.timedelta(days=k)) for k in range(1, 16)) for b in NAMES]
            print(f"ok    {info['label']:9} {kind:5} full days ahead: {min(full)}" + ("" if min(full) == max(full) else f" to {max(full)}") + f", beaches {len(per)} of {len(NAMES)}")
    print(f"{'ok   ' if fc.tide else 'FAIL '} tide      " + (f"{len(next(iter(fc.tide.values()))) // 24} days" if fc.tide else raw["errors"].get("tide", "empty")))
    for p in fc.problems:
        print("note ", p)
    print("All connections work." if not bad else f"{bad} not working.")
    return 1 if bad else 0


def cmd_run(args):
    now = now_local(args.now)
    raw = fetch.load_raw(args.fixtures) if args.fixtures else fetch.fetch_raw()
    if args.save:
        fetch.save_raw(raw, args.save)
    fc = fetch.Forecast(raw)
    state_dir, out = Path(args.state), Path(args.out)
    state = read(state_dir / "alerts.json", alerts.new_state())
    leads = range(0, 1) if args.mode == "morning" else range(1, 15)
    home, base = score_all(fc, now, leads, "home"), score_all(fc, now, leads, "base")
    events, new = alerts.decide(state, now, args.mode, home, base, fc.age_hours(now))
    text = alerts.message(events)
    write(state_dir / "alerts.json", new)
    if text:
        with (state_dir / "sent.jsonl").open("a") as log:
            log.write(json.dumps({"at": now.isoformat(timespec="minutes"), "mode": args.mode, "text": text, "kinds": [e["kind"] for e in events]}) + "\n")
    casts = {k: v for k, v in read(state_dir / "nowcast.json", {}).items() if k[:10] >= (now.date() - dt.timedelta(days=2)).isoformat()}
    write(state_dir / "nowcast.json", {**casts, **output.nowcast(fc, now)})
    write(out / "message.json", {"notify": bool(text), "text": text, "events": events, "at": now.isoformat(timespec="minutes"), "sample": bool(args.fixtures)})
    if args.mode == "evening":
        write(out / "forecast.json", {"at": now.isoformat(timespec="minutes"), "sample": bool(args.fixtures), "home": home, "base": base})
        body = output.report(fc, now, events, home, base, text)
        if args.fixtures:
            body = "**SAMPLE DATA. Not a live forecast.**\n\n" + body
        (out / "report.md").write_text(body)
        sent = [json.loads(x) for x in (state_dir / "sent.jsonl").read_text().splitlines()] if (state_dir / "sent.jsonl").exists() else []
        call = (f"Latest alert, {day(sent[-1]['at'][:10])}: " + sent[-1]["text"]) if sent else "No alert sent yet."
        (out / "index.html").write_text(output.page(fc, now, ("SAMPLE DATA. " if args.fixtures else "") + call, home))
    print(text or "Nothing new to say.")
    for p in fc.problems:
        print("note:", p)
    return 0


def cmd_plan(args):
    f = read(Path(args.out) / "forecast.json", None)
    if not f:
        print("Run the evening check first.")
        return 1
    rows = [r for rs in f["home" if args.origin == "home" else "base"].values() for r in rs if r["date"] == args.date and (not args.beach or r["beach"].lower().startswith(args.beach.lower()))]
    if not rows:
        print("That day or beach isn't in the last forecast.")
        return 1
    for r in rows:
        print(f"{r['beach']}: " + (f"{stars(r['stars'])}, {r['likely']}%. Alarm {clock(r['alarm'])}, leave {clock(r['leave'])}, in the water {span(r['window'])}. About {r['size']:.1f} m." if r.get("window") else f"no go, {r['why']}."))
    return 0


def cmd_observe(args):
    try:
        row = training.observe(args.site, args.beach, args.seen, args.lo, args.hi, args.scale, args.wind, read(STATE / "nowcast.json", {}), args.kmh)
    except ValueError as err:
        print("Not recorded:", err)
        return 1
    print(json.dumps(row))
    return 0


def cmd_agree(args):
    print(json.dumps(training.agree(training.readings(), now_local().date()), indent=1))
    return 0


def cmd_backtest(args):
    cache = Path(args.cache) if args.cache else None
    if cache:
        cache.mkdir(parents=True, exist_ok=True)
    rows, problems = backtest.replay(dt.date.fromisoformat(args.start), dt.date.fromisoformat(args.end), cache)
    print(json.dumps(backtest.summarise(rows, problems), indent=1))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="surf", description="Is it worth the drive, and is it worth booking?")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor", help="check every forecast connection").set_defaults(fn=cmd_doctor)
    r = sub.add_parser("run", help="fetch, score, decide what to say")
    r.add_argument("--mode", choices=["evening", "morning"], default="evening")
    r.add_argument("--now")
    r.add_argument("--fixtures", help="use a saved forecast instead of a live one")
    r.add_argument("--save", help="keep the raw forecast at this path")
    r.add_argument("--state", default=str(STATE))
    r.add_argument("--out", default=str(OUT))
    r.set_defaults(fn=cmd_run)
    q = sub.add_parser("plan", help="alarm, leave and water times for a day")
    q.add_argument("--date", required=True)
    q.add_argument("--beach")
    q.add_argument("--from", dest="origin", choices=["home", "base"], default="home")
    q.add_argument("--out", default=str(OUT))
    q.set_defaults(fn=cmd_plan)
    o = sub.add_parser("observe", help="record one surf-site reading, numbers only")
    for name in ("--site", "--beach", "--seen", "--scale", "--wind"):
        o.add_argument(name, required=True)
    o.add_argument("--lo", type=float, required=True)
    o.add_argument("--hi", type=float, required=True)
    o.add_argument("--kmh", type=float)
    o.set_defaults(fn=cmd_observe)
    sub.add_parser("agree", help="training scorecard").set_defaults(fn=cmd_agree)
    b = sub.add_parser("backtest", help="replay archived forecasts")
    b.add_argument("--start", required=True)
    b.add_argument("--end", required=True)
    b.add_argument("--cache")
    b.set_defaults(fn=cmd_backtest)
    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
