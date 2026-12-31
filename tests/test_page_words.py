"""The page must read plainly: no surf jargon on screen, big enough text, big enough buttons."""
import pytest

from surf.config import BEACHES, NAMES, now_local
from surf.fetch import Forecast, load_raw
from surf.output import page
from surf.score import score_all
from synth import LIVE

pw = pytest.importorskip("playwright.sync_api")
# Offshore, onshore and cross are wanted on the page, so they are not listed
BEST_TIDE = {b["name"]: b.get("tide") for b in BEACHES}
JARGON = ["glassy", "on the face", "re-score", "likelihood", "likely", "window", "nowcast", "model"]


@pytest.fixture(scope="module")
def tab(tmp_path_factory):
    now = now_local("2026-12-28T19:00")
    f = Forecast(load_raw(LIVE))
    path = tmp_path_factory.mktemp("page") / "index.html"
    path.write_text(page(f, now, "Latest alert: none.", score_all(f, now, range(1, 15), "home")))
    with pw.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as err:  # no browser on this machine
            pytest.skip(str(err))
        t = browser.new_page(viewport={"width": 390, "height": 844})
        t.errors = []
        t.clock.set_fixed_time("2026-12-28T19:00:00+11:00")
        t.on("pageerror", lambda e: t.errors.append(str(e)))
        t.goto(f"file://{path}")
        t.wait_for_timeout(400)
        yield t
        browser.close()


def test_no_jargon_on_screen(tab):
    for d in tab.query_selector_all("details"):
        d.evaluate("e => e.open = true")
    for day in range(15):
        for beach in range(len(NAMES)):
            tab.click(f'.ridge [data-g="{day},{beach}"]')
            text = tab.inner_text("body").lower()
            assert [w for w in JARGON if w in text] == []
    assert tab.errors == []


def test_text_and_buttons_are_big_enough(tab):
    audit = tab.evaluate("""() => { const o = {small: [], tiny: []};
      for (const e of document.querySelectorAll('body *')) { if (!e.offsetParent) continue;
        if ([...e.childNodes].some(n => n.nodeType == 3 && n.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 13) o.small.push(e.textContent.slice(0, 30));
        if (e.matches('button, input, select, summary')) { const r = e.getBoundingClientRect(); const min = e.closest('.ridge') ? 28 : 44; if (r.height < min || r.width < 44) o.tiny.push(e.textContent.slice(0, 30) || e.id) } }
      o.wide = document.documentElement.scrollWidth - innerWidth; return o }""")
    assert audit == {"small": [], "tiny": [], "wide": 0}


def test_leaving_from_a_town_recalculates_and_is_remembered(tab):
    tab.reload()
    tab.eval_on_selector("#what", "e => { e.open = true }")
    square = '.ridge [aria-label^="Fairhaven, Sunday 3 January"]'
    tab.click(square)
    before = tab.inner_text(".strip .tip")
    tab.select_option("#place", "Apollo Bay")
    after = tab.inner_text(".strip .tip")
    assert "leave by" in before and "leave Apollo Bay by" in after and "1 h 25 min drive" in after and before != after
    assert "Wye River is closest, about 45 min" in tab.inner_text("#way") and "estimates" in tab.inner_text("#way")
    assert "Apollo Bay" in tab.inner_text("#bets") and tab.query_selector("[data-start][aria-pressed=true]") is None
    audit = tab.evaluate("document.documentElement.scrollWidth - innerWidth")
    assert audit == 0
    tab.reload()
    assert tab.eval_on_selector("#place", "e => e.value") == "Apollo Bay" and "Apollo Bay" in tab.inner_text("#bets")
    tab.eval_on_selector("#what", "e => { e.open = true }")
    tab.click("[data-start=home]")
    assert "Apollo Bay" not in tab.inner_text("#bets") and tab.inner_text("#way") == ""
    tab.reload()
    assert tab.eval_on_selector("#place", "e => e.value") == ""
    assert tab.errors == []


def test_further_away_means_a_later_start_never_an_earlier_one(tab):
    tab.reload()
    tab.eval_on_selector("#what", "e => { e.open = true }")
    seen = {}
    for town in ("Aireys Inlet", "Melbourne"):
        tab.select_option("#place", town)
        seen[town] = tab.evaluate("[...document.querySelectorAll('.ridge [data-g$=\",2\"] b')].map(e => parseFloat(e.textContent) || 0)")
    assert all(near >= far for near, far in zip(seen["Aireys Inlet"], seen["Melbourne"])) and seen["Aireys Inlet"] != seen["Melbourne"]
    tab.click("#reset")


def phone(tab, spot=None, inside_claude=False):
    """The same page on another phone: one that shares its location, one that refuses, or one inside Claude."""
    ctx = tab.context.browser.new_context(viewport={"width": 390, "height": 844}, geolocation=spot, permissions=["geolocation"] if spot else [])
    if inside_claude:
        ctx.add_init_script("window.claude = {}")
    t = ctx.new_page()
    t.clock.set_fixed_time("2026-12-28T19:00:00+11:00")
    t.goto(tab.url)
    t.eval_on_selector("#what", "e => { e.open = true }")
    return t


@pytest.mark.parametrize("spot, says", [
    ((-38.330, 144.310), "is closest, about"),                         # near Torquay
    ((-38.341, 144.741), "is closest, about 2 h"),                     # Sorrento: round the bay, not across it
])
def test_where_i_am_now_uses_the_phone_and_keeps_nothing(tab, spot, says):
    t = phone(tab, {"latitude": spot[0], "longitude": spot[1]})
    t.select_option("#place", "gps")
    t.wait_for_function("document.getElementById('way').textContent.includes('closest')")
    way = t.inner_text("#way")
    assert says in way and "stays on this device" in way and "min drive" in t.inner_text("#bets")
    assert t.evaluate("JSON.stringify(localStorage)").find(str(spot[0])[:6]) < 0 and "surf-from" not in t.evaluate("JSON.stringify(localStorage)")
    t.context.close()


def test_a_phone_that_will_not_share_gets_the_list(tab):
    t = phone(tab)
    t.select_option("#place", "gps")
    t.wait_for_function("document.getElementById('way').textContent.includes('Pick the nearest town')", timeout=20000)
    assert t.eval_on_selector("#place", "e => e.value") == "" and t.get_attribute("[data-start=home]", "aria-pressed") == "true"
    t.context.close()


def test_location_is_not_offered_where_it_cannot_work(tab):
    t = phone(tab, inside_claude=True)
    options = t.eval_on_selector_all("#place option", "o => o.map(e => e.textContent)")
    assert "Where I am now" not in options and "Torquay" in options
    t.context.close()


def test_height_changes_the_words_not_the_score(tab):
    tab.click('.ridge [aria-label^="Fairhaven, Sunday 3 January"]')

    def tall(cm):
        tab.eval_on_selector("#r-tall", "(e, v) => { e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})) }", cm)
        return tab.inner_text(".strip h2"), tab.inner_text(".strip .tip")
    short, big = tall(120), tall(195)
    assert short[0] == big[0]
    assert short[1] != big[1] and "on you" in big[1]


def test_smallest_wave_slider_starts_at_the_alert_limit_and_rescores(tab):
    tab.reload()
    tab.eval_on_selector("#what", "e => { e.open = true }")
    stars = lambda: tab.evaluate("[...document.querySelectorAll('.ridge button b')].map(e => parseFloat(e.textContent) || 0)")

    def smallest(feet):
        tab.eval_on_selector("#r-min", "(e, v) => { e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})) }", feet)
        return tab.inner_text("#o-min"), stars()
    start = stars()
    assert tab.inner_text("#o-min") == "0.5 m (1.5 ft)" and tab.eval_on_selector("#r-min", "e => e.value") == "1.5"
    one, three = smallest(1), smallest(3)
    assert one[0] == "0.3 m (1 ft)" and three[0] == "0.9 m (3 ft)"
    assert all(a >= b >= c for a, b, c in zip(one[1], start, three[1])) and sum(one[1]) > sum(start) > sum(three[1])
    tab.click("#reset")
    assert tab.inner_text("#o-min") == "0.5 m (1.5 ft)" and stars() == start
    assert tab.errors == []


def test_every_graph_fills_in_the_sizes_on_the_sliders(tab):
    tab.reload()
    tab.eval_on_selector("#what", "e => { e.open = true }")
    tab.click('.ridge [aria-label^="Fairhaven, Sunday 3 January"]')

    def look(**sliders):
        tab.click("#reset")
        for name, v in sliders.items():
            tab.eval_on_selector(f"#r-{name}", "(e, v) => { e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})) }", v)
        rows = tab.evaluate("[...document.querySelectorAll('.ridge svg')].map(s => [...s.querySelectorAll('.fit rect')].reduce((a, r) => a + r.width.baseVal.value, 0))")
        bars = tab.evaluate("[...document.querySelectorAll('.strip .hb')].map(e => [parseFloat(e.textContent), e.classList.contains('fit')])")
        return rows, bars, tab.inner_text("#key")
    usual, small, big, low, shrunk = look(), look(min=1), look(min=3), look(max=1.4), look(scale=-40)
    assert len(usual[0]) == len(NAMES) and all(0 <= w <= 15.001 for w in usual[0])
    assert all(a >= b - 1e-6 >= c - 2e-6 for a, b, c in zip(small[0], usual[0], big[0])) and sum(small[0]) > sum(usual[0]) > sum(big[0])
    assert sum(low[0]) < sum(usual[0]) and sum(shrunk[0]) != sum(usual[0])
    for (_, bars, _), lo, hi in ((usual, 0.4572, 2), (big, 0.9144, 2), (low, 0.4572, 1.4)):
        assert len(bars) == 15 and all(fit == (lo <= m <= hi) for m, fit in bars if min(abs(m - lo), abs(m - hi)) > 0.051)
    assert "0.5 to 2.0 m" in usual[2] and "0.9 to 2.0 m" in big[2] and "0.5 to 1.4 m" in low[2] and "3 stars" in usual[2]
    tab.click("#reset")
    assert tab.errors == []


def test_tide_sits_under_the_hours_and_marks_the_good_ones(tab):
    tab.reload()
    for i in range(0, len(NAMES)):
        for d in (5, 14):
            tab.evaluate("([d, b]) => document.querySelectorAll('.ridge')[b].querySelectorAll('button')[d].click()", [d, i])
            words, tide, thick, off, win = tab.evaluate("[document.querySelector('.tip').innerText, document.querySelector('.tide')?.innerText, document.querySelectorAll('.tide .suits').length, document.querySelectorAll('.hb.win.off').length, document.querySelectorAll('.hb.win').length]")
            likes = BEST_TIDE[tab.evaluate("document.querySelector('.strip h2').innerText.split(',')[0]")]
            if d == 14:
                assert tide is None and off == 0 and "No tide times this far ahead yet." in words
            else:
                assert ("High" in tide or "Low" in tide) and bool(thick) == bool(likes)
                assert ("No clear best tide" in words) == (not likes) and ("Good on any tide" in words) == (likes == ["low", "mid", "high"])
                assert ("misses the good hours" in words) == (win > 0 and off == win)
    assert tab.evaluate("document.documentElement.scrollWidth") <= 390
    tab.evaluate("document.querySelector('.ridge button').click()")
    assert tab.errors == []


def test_everything_shows_without_a_tap(tab):
    tab.reload()
    tab.wait_for_timeout(300)
    assert len(tab.query_selector_all(".ridge button")) == 15 * len(NAMES) and len(tab.query_selector_all(".ridge svg")) == len(NAMES)
    assert tab.inner_text("#dates thead").count("°") == 15 and len(tab.query_selector_all("#dates thead svg")) == 15
    assert tab.query_selector(".strip") is None
    tab.click('.ridge [aria-label^="Fairhaven, Sunday 3 January"]')
    assert len(tab.query_selector_all(".strip .hb")) == 15
    tip = tab.inner_text(".strip .tip")
    assert "Alarm" in tip and "leave by" in tip and "°" in tip
    assert len(tab.query_selector_all("#bets button")) == 2


def test_same_day_again_puts_the_day_away(tab):
    tab.reload()
    square = '.ridge [aria-label^="Wye River, Saturday 2 January"]'
    tab.click(square)
    tab.wait_for_timeout(900)
    box = tab.locator(".strip h2").bounding_box()
    assert tab.inner_text(".strip h2") == "Wye River, Sat 2 Jan" and 0 <= box["x"] < 100 and 0 <= box["y"] < 300
    tab.click(square)
    tab.wait_for_timeout(900)
    assert tab.query_selector(".strip") is None and tab.query_selector(".ridge [aria-pressed=true]") is None
    assert tab.locator("#bets button").first.bounding_box()["x"] < 100


def test_summary_and_dates_stay_while_beaches_scroll(tab):
    tab.reload()
    tab.evaluate("scrollTo(0, 420)")
    tab.eval_on_selector("#sc", "e => { e.scrollLeft = 300 }")
    tab.wait_for_timeout(200)
    assert tab.locator("#top").bounding_box()["y"] == 0
    assert tab.evaluate("document.getElementById('dates').scrollLeft") == 300
    assert tab.evaluate("""[...document.querySelectorAll('#dates th')].slice(1).every((h, i) => Math.abs(h.getBoundingClientRect().left
      - document.querySelectorAll('.ridge')[0].querySelectorAll('button')[i].getBoundingClientRect().left) < 3)""")


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_wave_chart_stands_out_from_its_background(tab, scheme):
    tab.emulate_media(color_scheme=scheme)
    tab.wait_for_timeout(100)
    ratio = tab.evaluate("""() => { const lum = c => { const v = c.match(/[\\d.]+/g).slice(0, 3).map(x => { x /= 255; return x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4 }); return .2126 * v[0] + .7152 * v[1] + .0722 * v[2] };
      const probe = document.createElement('i'); document.body.append(probe);
      const col = v => { probe.style.color = `var(${v})`; return lum(getComputedStyle(probe).color) };
      const a = col('--ink'), b = col('--sky'), w = col('--wave'); probe.remove();
      return [(Math.max(a, b) + .05) / (Math.min(a, b) + .05), (Math.max(w, b) + .05) / (Math.min(w, b) + .05), document.querySelectorAll('.ridge svg path').length] }""")
    assert ratio[0] >= 4.5 and ratio[2] >= 12     # the crest line is always clear against the sky
    assert scheme == "light" or ratio[1] >= 2.5   # and in the dark the wave itself is lighter than the sky
    tab.emulate_media(color_scheme="light")


def at(tab, when):
    """The same page opened at another time, Melbourne."""
    ctx = tab.context.browser.new_context(viewport={"width": 390, "height": 844})
    t = ctx.new_page()
    t.errors = []
    t.on("pageerror", lambda e: t.errors.append(str(e)))
    t.clock.set_fixed_time(f"{when}:00+11:00")
    t.goto(tab.url)
    t.wait_for_timeout(300)
    return t


# The forecast was fetched on Monday 28 December at 7 pm
@pytest.mark.parametrize("when, date, days", [
    ("2026-12-28T05:00", "28 Dec", 15),   # the day it was fetched
    ("2026-12-28T23:59", "28 Dec", 15),   # that night
    ("2026-12-29T00:01", "29 Dec", 14),   # the next day, before the next evening check
    ("2026-12-31T12:00", "31 Dec", 12),   # evening checks missed
    ("2027-01-11T12:00", "11 Jan", 1),    # its last day
])
def test_today_is_always_the_first_day_and_on_screen(tab, when, date, days):
    t = at(tab, when)
    heads = t.query_selector_all("#dates th")[1:]
    assert len(heads) == days and heads[0].inner_text().split("\n")[:2] == ["Today", date]
    assert t.locator("#dates").inner_text().count("Today") == 1 and "°" in heads[0].inner_text()
    assert len(t.query_selector_all(".ridge button")) == days * len(NAMES)
    box, name = heads[0].bounding_box(), t.query_selector("#dates .nm").bounding_box()
    assert box["x"] >= name["x"] + name["width"] - 1 and box["x"] + box["width"] <= 390
    t.click('.ridge [data-g="0,2"]')
    assert date in t.inner_text(".strip h2") and len(t.query_selector_all(".strip .hb")) == 15
    assert t.errors == []
    t.context.close()


def test_the_first_bet_is_today_until_it_is_too_late(tab):
    for when, says in (("2026-12-29T05:00", "Best bet today, Tuesday 29 December"), ("2026-12-29T19:30", "Too late today. Next up, Wednesday 30 December")):
        t = at(tab, when)
        bets = [b.inner_text() for b in t.query_selector_all("#bets button")]
        assert bets[0].startswith(says) and len(bets) == 2
        t.context.close()


def test_a_page_left_open_overnight_moves_to_the_new_day(tab):
    t = at(tab, "2026-12-28T21:00")
    t.click('.ridge [aria-label^="Fairhaven, Sunday 3 January"]')
    t.clock.set_fixed_time("2026-12-29T06:00:00+11:00")
    t.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    assert t.inner_text("#dates th:nth-child(2)").split("\n")[:2] == ["Today", "29 Dec"]
    assert t.inner_text(".strip h2") == "Fairhaven, Sun 3 Jan" and t.get_attribute(".ridge [aria-pressed=true]", "aria-label").startswith("Fairhaven, Sunday 3 January")
    assert t.errors == []
    t.context.close()


def test_an_old_forecast_says_so(tab):
    t = at(tab, "2027-01-20T12:00")
    assert "Last day of an old forecast, Monday 11 January" in t.inner_text("#bets") and "Today" not in t.inner_text("#dates")
    assert t.errors == []
    t.context.close()
