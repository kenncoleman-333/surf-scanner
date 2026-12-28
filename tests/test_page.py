"""The page re-scores in the browser. Its answers must match the Python ones."""
import json
import shutil
import subprocess

import pytest

from surf.config import NAMES, ROOT, now_local
from surf.fetch import Forecast, load_raw
from surf.output import page_data
from surf.score import score_day


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_page_and_python_agree(tmp_path):
    now = now_local("2026-12-28T19:00")
    f = Forecast(load_raw(ROOT / "tests/fixtures/live-2026-12-28.json.gz"))
    d = page_data(f, now, "")
    (tmp_path / "d.json").write_text(json.dumps(d))
    js = """const {rules}=require(process.argv[1]),D=JSON.parse(require('fs').readFileSync(process.argv[2]));
    const o={};for(const s of['home','base']){const U=rules(D.cfg,D.beaches,{start:s});o[s]=D.days.map((x,i)=>D.beaches.map((_,b)=>{const r=U.score(b,x,D.w[i][b].filter(Boolean),D.v[i][b].filter(Boolean));return[r.s,r.p,r.win]}))}
    console.log(JSON.stringify(o))"""
    out = json.loads(subprocess.run(["node", "-e", js, str(ROOT / "surf/web/score.js"), str(tmp_path / "d.json")], capture_output=True, text=True, check=True).stdout)
    import datetime as dt
    checked = 0
    for start in ("home", "base"):
        for k in range(1, 15):
            for b, n in enumerate(NAMES):
                r = score_day(f, n, now.date() + dt.timedelta(days=k), k, start)
                s, p, win = out[start][k - 1][b]
                assert (s, p, tuple(win) if win else None) == (r["stars"], r["likely"], r["window"]), (start, k, n)
                checked += 1
    assert checked == 168
