"""The page must read plainly: no surf jargon on screen, big enough text, big enough buttons."""
import pytest

from surf.config import ROOT, now_local
from surf.fetch import Forecast, load_raw
from surf.output import page
from surf.score import score_all

pw = pytest.importorskip("playwright.sync_api")
# Offshore, onshore and cross are wanted on the page, so they are not listed
JARGON = ["glassy", "on the face", "re-score", "likelihood", "likely", "window", "nowcast", "model"]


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
        for beach in range(6):
            tab.click(f'.ridge [data-g="{day},{beach}"]')
            text = tab.inner_text("body").lower()
            assert [w for w in JARGON if w in text] == []
    assert tab.errors == []


def test_text_and_buttons_are_big_enough(tab):
    audit = tab.evaluate("""() => { const o = {small: [], tiny: []};
      for (const e of document.querySelectorAll('body *')) { if (!e.offsetParent) continue;
        if ([...e.childNodes].some(n => n.nodeType == 3 && n.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 13) o.small.push(e.textContent.slice(0, 30));
        if (e.matches('button, input, summary')) { const r = e.getBoundingClientRect(); const min = e.closest('.ridge') ? 28 : 44; if (r.height < min || r.width < 44) o.tiny.push(e.textContent.slice(0, 30) || e.id) } }
      o.wide = document.documentElement.scrollWidth - innerWidth; return o }""")
    assert audit == {"small": [], "tiny": [], "wide": 0}


def test_height_changes_the_words_not_the_score(tab):
    tab.click('.ridge [data-g="5,3"]')

    def tall(cm):
        tab.eval_on_selector("#r-tall", "(e, v) => { e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})) }", cm)
        return tab.inner_text(".strip h2"), tab.inner_text(".strip .tip")
    short, big = tall(120), tall(195)
    assert short[0] == big[0]
    assert short[1] != big[1] and "on you" in big[1]


def test_everything_shows_without_a_tap(tab):
    tab.reload()
    tab.wait_for_timeout(300)
    assert len(tab.query_selector_all(".ridge button")) == 84 and len(tab.query_selector_all(".ridge svg")) == 6
    assert tab.inner_text("#view thead").count("°") == 14 and len(tab.query_selector_all("#view thead svg")) == 14
    assert len(tab.query_selector_all(".strip .hb")) == 15
    tip = tab.inner_text(".strip .tip")
    assert "Alarm" in tip and "leave by" in tip and "°" in tip
    assert len(tab.query_selector_all("#bets button")) == 2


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
