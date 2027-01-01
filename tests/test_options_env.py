import json
import os
import re
import sqlite3
import subprocess
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, ".")
import generate_options_env as O
from trading_days import is_trading_day


def sessions(n, last=date(2026, 6, 30)):
    out = []
    while len(out) < n:
        if is_trading_day(last):
            out.append(last.isoformat())
        last -= timedelta(days=1)
    return out[::-1]


def market(n=120, travel=0.5, vix9d=12.0, vix=16.0, step=0.0):
    """A market whose daily travel is a fixed multiple of what options priced."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE daily_ohlcv (date TEXT, open REAL, high REAL, low REAL, close REAL, volume INTEGER)")
    conn.execute("CREATE TABLE vol_term_daily (date TEXT PRIMARY KEY, vix9d REAL, vix REAL, vix3m REAL, vvix REAL)")
    px = 500.0
    for d in sessions(n):
        half = O.priced_move(px, vix9d) * travel / 2
        conn.execute("INSERT INTO daily_ohlcv VALUES (?,?,?,?,?,0)", (d, px, px + half, px - half, px))
        conn.execute("INSERT INTO vol_term_daily VALUES (?,?,?,?,?)", (d, vix9d, vix, vix + 2, 90))
        px += step
    return conn


class PricedMove(unittest.TestCase):
    def test_price_is_intrinsic_once_there_is_no_time_left(self):
        self.assertAlmostEqual(O.bs_price(105.0, 100.0, 0.2, 0, True), 5.0)
        self.assertAlmostEqual(O.bs_price(105.0, 100.0, 0.2, 0, False), 0.0)

    def test_the_priced_move_uses_the_close_and_the_nine_day_index(self):
        self.assertAlmostEqual(O.priced_move(723.41, 15.28), 6.05, delta=0.02)


class Reading(unittest.TestCase):
    def build(self, **kw):
        conn = market(**kw)
        self.addCleanup(conn.close)
        return O.build(conn)

    def test_a_quiet_market_at_its_high_has_every_sign_and_always_falls_short(self):
        o = self.build()
        self.assertEqual(o["signs_before_open"], 3)
        self.assertEqual(o["before_open"][3]["fell_short"]["rate"], 100.0)
        self.assertEqual(o["before_open"][3]["level"], "bad")

    def test_a_market_that_outruns_its_price_reads_better(self):
        o = self.build(travel=2.0)
        self.assertEqual(o["signs_before_open"], 2)
        self.assertEqual(o["before_open"][2]["level"], "good")

    def test_a_falling_market_drops_the_near_high_sign(self):
        o = self.build(step=-3.0)
        self.assertFalse(next(s for s in o["signs"] if s["id"] == "near_high")["on"])

    def test_near_dated_volatility_above_the_vix_drops_its_sign(self):
        o = self.build(vix9d=20.0, vix=18.0)
        self.assertFalse(next(s for s in o["signs"] if s["id"] == "calm_front")["on"])

    def test_it_is_about_the_session_after_the_last_close(self):
        o = self.build()
        self.assertEqual(o["as_of"], "2026-06-30")
        self.assertEqual(o["next_session"], "2026-07-01")

    def test_a_thin_group_has_no_rating(self):
        self.assertIsNone(O.level(O.rate(20, O.FLOOR - 1)))
        self.assertIsNone(O.level(O.rate(0, 0)))

    def test_every_session_is_in_exactly_one_group(self):
        o = self.build()
        for key in ("before_open", "after_open"):
            self.assertEqual(sum(r["fell_short"]["n"] for r in o[key]), o["all_sessions"]["n"])

    def test_signs_use_only_what_was_known_before_the_session(self):
        conn = market()
        self.addCleanup(conn.close)
        before = O.session_frame(conn)[-2]
        conn.execute("UPDATE daily_ohlcv SET high=high+50, low=low-50, close=close-40 WHERE date=?", (before["date"],))
        after = O.session_frame(conn)[-2]
        self.assertEqual([before[k] for k in ("near_high", "undermoving", "calm_front", "priced")], [after[k] for k in ("near_high", "undermoving", "calm_front", "priced")])

    def test_no_index_for_the_last_close_gives_no_reading(self):
        conn = market()
        self.addCleanup(conn.close)
        conn.execute("DELETE FROM vol_term_daily WHERE date='2026-06-30'")
        self.assertEqual(O.build(conn), {"available": False})

    def test_no_minute_bars_leaves_the_rest_standing(self):
        self.assertIsNone(self.build()["minutes"])


class Holding(unittest.TestCase):
    def test_a_still_market_costs_a_holder_and_costs_more_later_in_the_day(self):
        flat = [500.0] * 390
        morning, afternoon = O.hold_cost(flat, 30, 120, 0.12), O.hold_cost(flat, 270, 330, 0.12)
        self.assertLess(morning, 0)
        self.assertLess(afternoon, morning)

    def test_the_right_side_never_wins_in_a_still_market_and_wins_in_a_trend(self):
        self.assertEqual(O.right_side_wins([500.0] * 390, 0.12)[0], 0)
        wins, n = O.right_side_wins([500.0 + i * 0.05 for i in range(390)], 0.12)
        self.assertEqual(wins, n)


PAYLOAD = {"available": True, "next_session": "2027-01-04", "as_of": "2026-12-31", "prior_close": 723.41, "priced_dollars": 6.00, "flat_gap_dollars": 1.50, "opening_minutes": 30,
           "first": "2011-01-11", "signs_before_open": 2,
           "before_open": [{"signs": i, "fell_short": {"rate": r, "n": 900}, "level": v} for i, (r, v) in enumerate([(36, "good"), (49, "mixed"), (56, "mixed"), (63, "bad")])],
           "after_open": [{"signs": i, "fell_short": {"rate": r, "n": 900}, "level": v} for i, (r, v) in enumerate([(33, "good"), (44, "good"), (52, "mixed"), (60, "bad"), (70, "bad")])],
           "minutes": {"sessions": 250, "narrow_at_or_below": 0.35, "wide_at_or_above": 0.50,
                       "groups": {"narrow": {"n": 84, "level": "bad", "fell_short": {"rate": 68}}, "middle": {"n": 82, "level": "mixed", "fell_short": {"rate": 54}}, "wide": {"n": 84, "level": "good", "fell_short": {"rate": 24}}}}}


class LivePanel(unittest.TestCase):
    def read(self, live):
        with open("options_env_panel.js", encoding="utf-8") as f:
            panel = f.read()
        js = ("globalThis.window=globalThis;" + panel + f";console.log(JSON.stringify(window.optionsEnvReading({json.dumps(PAYLOAD)},{json.dumps(live)})))")
        r = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def session(self, minutes, width, opened=723.50, day="2027-01-04"):
        bars = [{"t": 1799073000 + 60 * i, "h": opened + (width if i == 5 else 0), "l": opened, "c": opened} for i in range(minutes)]
        return {"available": True, "session_live": True, "session_date": day, "open": opened, "high": opened + width, "low": opened, "rawBars": bars}

    def test_before_the_open_it_uses_the_three_signs(self):
        for live in (None, {"available": False}, self.session(390, 9, day="2026-12-31")):
            r = self.read(live)
            self.assertEqual((r["stage"], r["signs"], r["level"]), ("before", 2, "mixed"))

    def test_the_open_adds_the_fourth_sign(self):
        self.assertEqual(self.read(self.session(10, 1))["signs"], 3)
        self.assertEqual(self.read(self.session(10, 1, opened=730.0))["signs"], 2)

    def test_the_first_half_hour_takes_over_once_it_is_complete(self):
        self.assertEqual(self.read(self.session(30, 1))["stage"], "open")
        narrow, wide = self.read(self.session(31, 1)), self.read(self.session(31, 4))
        self.assertEqual((narrow["stage"], narrow["level"]), ("opening", "bad"))
        self.assertEqual((wide["stage"], wide["level"]), ("opening", "good"))

    def test_the_page_refreshes_with_the_live_price(self):
        with open("dashboard2.js", encoding="utf-8") as f:
            self.assertIn("if (active('options-env') && typeof renderOptionsEnv === 'function') renderOptionsEnv();", f.read())


class SourceDirectives(unittest.TestCase):
    def test_no_source_file_uses_a_platform_specific_strftime_directive(self):
        pattern = re.compile(r"""strftime\(\s*["'][^"']*%-""")
        offenders = []
        for root, dirs, names in os.walk("."):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules")]
            for name in names:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(root, name)
                with open(path, encoding="utf-8") as f:
                    if pattern.search(f.read()):
                        offenders.append(path)
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
