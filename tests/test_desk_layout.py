import json
import re
import subprocess
import unittest

import generate_clock as K
import generate_range_filter as R


class ClockHeadlines(unittest.TestCase):
    def test_every_verdict_gets_a_headline_that_matches_its_result(self):
        daily = {"2010_on": {"cum_overnight": 207.0, "cum_session": 123.0, "median_abs_session": 0.39, "median_abs_overnight": 0.28,
                               "monday_continues_friday": R.rate(48, 100), "weekday_continues_prior": R.rate(50, 100),
                               "monday_gap_median_abs": 0.31, "other_gap_median_abs": 0.28,
                               "monday_gap_fades": R.rate(52, 100), "other_gap_fades": R.rate(49, 100), "overnight_share_of_variance": 42.0}}
        V = K.add_headlines(K.verdicts(daily, {"sessions": 0}, {"sessions": 0}), daily, {"sessions": 0}, {"sessions": 0})
        heads = {v["topic"]: v for v in V}
        self.assertEqual(heads["Overnight vs session"]["headline"], "The gain is made overnight. The movement happens in the session.")
        self.assertEqual(heads["Monday as continuation"]["headline"], "Monday does not continue Friday.")
        for v in V:
            self.assertTrue(v["headline"])

    def test_event_times_are_stated_in_central(self):
        self.assertEqual(K.ct_time("20:00"), "7:00 PM CT")
        self.assertEqual(K.ct_time("03:00"), "2:00 AM CT")
        self.assertEqual(K.ct_time("11:30"), "10:30 AM CT")
        self.assertEqual(K.ct_time("00:30"), "11:30 PM CT")


FOLD = r"""
const fs = require('fs');
global.window = {};
const src = fs.readFileSync('shared.js', 'utf8').replace(/\r\n/g, '\n');
const i = src.indexOf('function evidenceFold');
eval(src.slice(i).replace('function evidenceFold', 'global.evidenceFold = function'));
const closed = evidenceFold('x', 'LABEL', '<p>body</p>');
window._folds = { x: true };
const opened = evidenceFold('x', 'LABEL', '<p>body</p>');
process.stdout.write(JSON.stringify({ closed, opened }));
"""


class Fold(unittest.TestCase):
    def test_a_fold_stays_open_across_a_re_render(self):
        out = json.loads(subprocess.run(["node", "-e", FOLD], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
        self.assertNotIn(" open", out["closed"].split(">")[0])
        self.assertIn(" open", out["opened"].split(">")[0])
        self.assertIn("<p>body</p>", out["opened"])


class Order(unittest.TestCase):
    def read(self, name):
        with open(name, encoding="utf-8") as f:
            return f.read().replace("\r\n", "\n")

    def test_opening_a_menu_group_highlights_the_tab_it_opens(self):
        s = self.read("dashboard1.js")
        fn = s[s.index("function switchGroupTab("):s.index("function switchGroupSub(")]
        self.assertIn("grp.querySelector(`.subtab[onclick*=\"('${firstTab}',\"]`)", fn)

    def test_the_range_filter_shows_the_live_steps_before_the_fold(self):
        s = self.read("range_filter_panel.js")
        page = s[s.index("el.innerHTML = `"):]
        self.assertLess(page.index("STEP 1"), page.index("STEP 2"))
        self.assertLess(page.index("STEP 2"), page.index("evidenceFold('rfEvidence'"))
        self.assertLess(page.index("evidenceFold('rfEvidence'"), page.index("REGIME AT THE CLOSE"))
        self.assertLess(page.index("evidenceFold('rfEvidence'"), page.index("MODE A"))

    def test_the_clock_shows_what_held_then_what_did_not_before_the_fold(self):
        s = self.read("clock_panel.js")
        page = s[s.index("el.innerHTML = `"):]
        self.assertLess(page.index("WHAT HOLDS UP"), page.index("TESTED AND NOT SUPPORTED"))
        self.assertLess(page.index("TESTED AND NOT SUPPORTED"), page.index("evidenceFold('clockEvidence'"))
        self.assertLess(page.index("evidenceFold('clockEvidence'"), page.index("30-MINUTE SLOTS"))

    def test_the_clock_reads_a_payload_written_before_headlines_existed(self):
        s = self.read("clock_panel.js")
        self.assertNotIn("${v.headline}", s)
        self.assertIn("${v.headline || v.text}", s)
        self.assertIn("${v.why || ''}", s)


if __name__ == "__main__":
    unittest.main()
