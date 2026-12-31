# Surf scanner

A small tool that answers two questions for thirteen Surf Coast and Bellarine beaches: is a coming weekend worth booking, and is tomorrow worth the drive?

It reads open forecasts from [Open-Meteo](https://open-meteo.com/), scores each day in **stars** (how good) and **likelihood** (how sure), and speaks only when its call changes.

## What it says

| Call | When | Rule |
|---|---|---|
| One to watch | 8 to 14 days out | One day at 4 stars and another at 3, both 40% likely |
| Worth booking | 3 to 7 days out | One day at 4 stars and another at 3, both 60% likely |
| Go | The night before, or that morning | 4 stars and 65%. 3 stars is enough if the trip was already called |
| Change, Called off | Any time after | Once, when a day drops below 2.5 stars or 45%, with at least two wave and two wind forecasts in |
| Weekly check | Thursday evening | Always, good or bad. Says so when there are too few forecasts to judge |

Good means clean, even waves of 0.46 to 1.8 m (1.5 to 6 ft) on the face, best from 0.9 to 1.4 m. Small days only count when they are glassy or have a light offshore. Over 1.8 m is always a no.

## Commands

Python 3.11 or newer. Nothing else to install, apart from `pytest` for the tests.

```
python -m surf doctor                      # is every forecast answering?
python -m surf run --mode evening          # fetch, score, decide, write out/
python -m surf run --mode morning          # today only
python -m surf plan --date 2027-01-02      # alarm, leave and water times
python -m surf backtest --start 2026-06-28 --end 2026-12-26
python -m surf observe --help              # record a surf-site reading, numbers only
python -m surf agree                       # training scorecard
python -m pytest -q
```

`run` writes `out/message.json` (what to send, if anything), `out/report.md`, `out/forecast.json` and `out/index.html` (the page you can play with). It remembers what it has said in `state/`, so commit that folder after each run.

## Where things are

- `config/settings.json`: every threshold, with a note on where it came from
- `config/beaches.json`: how each beach faces and how sheltered it is
- `docs/index.html`: the page as GitHub Pages serves it, copied from `out/index.html` after each evening check
- `config/places.json`: drive times behind the page's "Leaving from" list. The alerts don't use it
- `config/calendar.json`: Victorian public holidays and school terms
- `surf/score.py`: the surf rules. `surf/web/score.js` is the same rules for the page, and a test fails if they differ

## What it can't do

- Beach settings are first guesses until they've been compared with real readings.
- Drive times are estimates without traffic, and the page only asks for a phone's location where the browser allows it. It doesn't inside Claude. The location is used on the phone and never saved or sent.
- Likelihood is an estimate from how well the forecasts agree.
- There is no heat, fire or rip warning. Look at the water before you paddle out.

Weather data by Open-Meteo.com, free for non-commercial use.
