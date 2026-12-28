"""The page must read plainly: no surf jargon on screen, big enough text, big enough buttons."""
import pytest

from surf.config import ROOT, now_local
from surf.fetch import Forecast, load_raw
from surf.output import page
from surf.score import score_all

pw = pytest.importorskip("playwright.sync_api")
JARGON = ["glassy", "offshore", "onshore", "cross-off", "cross-on", "on the face", "re-score", "likelihood", "likely", "window", "nowcast", "model"]


@pytest.fixture(scope="module")
def tab(tmp_path_factory):
    now = now_local("2026-12-28T19:00")
    f = Forecast(load_raw(ROOT / "tests/fixtures/live-2026-12-28.json.gz"))
    path = tmp_path_factory.mktemp("page") / "index.html"
    path.write_text(page(f, now, "Latest alert: none.", score_all(f, now, range(1, 15), "home")))
    with pw.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as err:  # no browser on this machine
            pytest.skip(str(err))
        t = browser.new_page(viewport={"width": 390, "height": 844})
        t.errors = []
        t.on("pageerror", lambda e: t.errors.append(str(e)))
        t.goto(f"file://{path}")
        t.wait_for_timeout(400)
        yield t
        browser.close()


def test_no_jargon_on_screen(tab):
    for d in tab.query_selector_all("details"):
        d.evaluate("e => e.open = true")
    for day in range(14):
        tab.click(f'#days [data-d="{day}"]')
        for hour in (6, 12, 17):
            tab.eval_on_selector("#r-hour", "(e, v) => { e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})) }", hour)
            text = tab.inner_text("body").lower()
            assert [w for w in JARGON if w in text] == []
    assert tab.errors == []


def test_text_and_buttons_are_big_enough(tab):
    audit = tab.evaluate("""() => { const o = {small: [], tiny: []};
      for (const e of document.querySelectorAll('body *')) { if (!e.offsetParent) continue;
        if ([...e.childNodes].some(n => n.nodeType == 3 && n.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 13) o.small.push(e.textContent.slice(0, 30));
        if (e.matches('button, input, summary')) { const r = e.getBoundingClientRect(); if (r.height < 44 || r.width < 44) o.tiny.push(e.textContent.slice(0, 30) || e.id) } }
      o.wide = document.documentElement.scrollWidth - innerWidth; return o }""")
    assert audit == {"small": [], "tiny": [], "wide": 0}


def test_height_changes_the_words_not_the_score(tab):
    tab.click('#days [data-d="5"]')
    before = tab.inner_text("#plan")

    def tall(cm):
        tab.eval_on_selector("#r-tall", "(e, v) => { e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})) }", cm)
        return tab.inner_text("#plan")
    short, big = tall(120), tall(195)
    assert short != big and "on you" in short + big or "over your head" in short
    strip = lambda s: [line for line in s.splitlines() if "waves" not in line]
    assert strip(short) == strip(big) == strip(before)


def test_all_beaches_weather_and_wind_show_without_a_tap(tab):
    tab.reload()
    tab.wait_for_timeout(300)
    assert len(tab.query_selector_all("#grid td button")) == 84
    head = tab.inner_text("#grid thead")
    assert head.count("°") == 14 and len(tab.query_selector_all("#grid thead svg")) == 14
    lanes = tab.inner_text("#lanes")
    assert lanes.count("Wind ") == 6 and " am" in lanes
    assert "°C" in tab.inner_text("#plan") and "°C" in tab.inner_text("#read")
    assert [h.inner_text() for h in tab.query_selector_all("h2")]== ["Every beach for the next 14 days", "Wave size at Fairhaven", "The plan for Sunday 3 January", "Each beach, hour by hour"]
