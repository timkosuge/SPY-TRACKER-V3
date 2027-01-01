import json
import re
import subprocess
import unittest

PAGE = r"""
const fs = require('fs');
const read = f => fs.readFileSync(f, 'utf8').replace(/\r\n/g, '\n');
const el = { innerHTML: '' };
globalThis.$ = id => id === 'hubEventInsightContent' ? el : null;
const shared = read('shared.js'), page = read('dashboard1b.js');
const grab = (s, a, b) => s.slice(s.indexOf(a), b ? s.indexOf(b, s.indexOf(a)) : undefined);
const [today, data] = JSON.parse(process.argv[2]);
globalThis.etToday = () => today;
globalThis.RELEASE_DATA = data;
eval.call(null, shared.split('\n').find(l => l.startsWith('const fmtDate=')).replace('const fmtDate=', 'globalThis.fmtDate=') + '\n' + grab(shared, 'function eventDayStats(') + '\n' + grab(page, 'function renderHubEventInsight()', '// ─── DECLINE STATS'));
renderHubEventInsight();
console.log(JSON.stringify({ html: el.innerHTML, stats: eventDayStats(data.nfp) }));
"""


def event(date, day, oc, gap=0.1, before=1.0, after=-1.0, rng=8.0):
    return {"date": date, "day_ret": day, "oc_ret": oc, "gap": gap, "before_ret": before, "after_ret": after, "range": rng}


DATA = {"upcoming": {"cpi": ["2027-01-13"], "nfp": ["2027-01-08"], "fomc": ["2027-01-27"]}, "cpi": [], "fomc": [],
        "nfp": [event("2026-09-04", -0.39, -0.2), event("2026-10-02", 0.74, 0.5), event("2026-11-06", 0.31, 0.06), event("2026-12-04", -1.5, -0.76)]}


def show(today, data=DATA):
    r = subprocess.run(["node", "-", json.dumps([today, data])], input=PAGE, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    out["text"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", out["html"]))
    return out


class NextEvent(unittest.TestCase):
    def test_the_nearest_event_is_shown_with_its_own_history(self):
        t = show("2027-01-01")["text"]
        self.assertIn("NFP January 8, 2027 · 7 days away", t)
        self.assertIn("SPY on the last 4 NFP days, since 2026", t)
        self.assertIn("OPEN TO CLOSE Up 50% of the time, average -0.10%", t)
        self.assertIn("MOVED OVER 1% 25%", t)

    def test_the_event_stays_up_on_its_own_day_then_gives_way(self):
        self.assertIn("NFP January 8, 2027 · today", show("2027-01-08")["text"])
        self.assertIn("CPI January 13, 2027 · 4 days away", show("2027-01-09")["text"])

    def test_an_event_with_no_history_says_so(self):
        self.assertIn("No history stored for this event yet.", show("2027-01-09")["text"])

    def test_the_hub_and_the_history_page_share_one_calculation(self):
        for name in ("dashboard1b.js", "edge_stats.js"):
            with open(name, encoding="utf-8") as f:
                self.assertIn("eventDayStats(", f.read(), name)

    def test_nothing_on_the_site_calls_an_ai_service(self):
        for name in ("index.html", "shared.js", "dashboard1.js", "dashboard1b.js", "dashboard2.js", "ignition.js"):
            with open(name, encoding="utf-8") as f:
                self.assertNotRegex(f.read(), r"fetch\(['\"`]/(ai|tts|ollama)\b", name)


if __name__ == "__main__":
    unittest.main()
