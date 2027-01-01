import json
import sqlite3
import subprocess
import unittest
from datetime import date, datetime
from unittest import mock

import fetch_and_analyze as fa


def db_with_week():
    conn = sqlite3.connect(":memory:")
    fa.init_db(conn)
    conn.executemany("INSERT INTO daily_ohlcv (date,open,high,low,close,volume) VALUES (?,?,?,?,?,?)", [
        ("2026-09-11", 758.0, 762.0, 755.0, 760.00, 1),
        ("2026-09-14", 761.0, 766.0, 758.0, 764.00, 1),
        ("2026-09-15", 764.0, 772.5, 763.0, 771.00, 1),
        ("2026-09-16", 771.0, 773.0, 760.0, 762.00, 1),
        ("2026-09-17", 762.0, 765.0, 749.0, 751.00, 1),
        ("2026-09-18", 751.0, 758.0, 748.0, 757.00, 1),
    ])
    conn.execute("INSERT INTO weekly_em (week_start, week_end, friday_close, static_wem_low, static_wem_high, static_wem_range, static_wem_iv, static_band_status) "
                 "VALUES ('2026-09-14','2026-09-18',760.0,750.0,770.0,20.0,0.12,'ok')")
    return conn


class ScoringAgainstTheStaticBand(unittest.TestCase):
    def test_settled_week_is_scored_against_static_low_and_high(self):
        conn = db_with_week()
        self.addCleanup(conn.close)
        fa.score_week(conn, "2026-09-14", "2026-09-18", 760.0, settled=True)
        row = conn.execute("SELECT week_open, week_high, week_low, week_close, weekly_gap, closed_inside, breach, breach_side, breach_day, breach_intraweek FROM weekly_em").fetchone()
        self.assertEqual(row[:4], (761.0, 773.0, 748.0, 757.0))
        self.assertEqual(row[4], 1.0)
        self.assertEqual(row[5], 1)
        self.assertEqual((row[6], row[7], row[8]), (1, "HIGH", "TUESDAY"))
        self.assertEqual(row[9], 1)

    def test_open_week_has_no_close_and_no_inside_verdict(self):
        conn = db_with_week()
        self.addCleanup(conn.close)
        fa.score_week(conn, "2026-09-14", "2026-09-18", 760.0, settled=False)
        row = conn.execute("SELECT week_close, closed_inside, breach FROM weekly_em").fetchone()
        self.assertIsNone(row[0]); self.assertIsNone(row[1]); self.assertEqual(row[2], 1)

    def test_unavailable_band_yields_no_outcomes(self):
        conn = db_with_week()
        self.addCleanup(conn.close)
        conn.execute("UPDATE weekly_em SET static_band_status='unavailable'")
        fa.score_week(conn, "2026-09-14", "2026-09-18", 760.0, settled=True)
        row = conn.execute("SELECT week_close, closed_inside, breach, breach_intraweek FROM weekly_em").fetchone()
        self.assertEqual(row[0], 757.0)
        self.assertEqual(row[1:], (None, None, None))

    def test_gap_sign_follows_open_minus_prior_close(self):
        conn = db_with_week()
        self.addCleanup(conn.close)
        fa.score_week(conn, "2026-09-14", "2026-09-18", 763.0, settled=True)
        self.assertEqual(conn.execute("SELECT weekly_gap FROM weekly_em").fetchone()[0], -2.0)


class StaticCapture(unittest.TestCase):
    def test_capture_prices_the_straddle_on_calendar_days_to_expiry(self):
        conn = db_with_week()
        self.addCleanup(conn.close)
        fa.set_next_week_static_wem(conn, "2026-09-18", 0.20)
        row = conn.execute("SELECT static_wem_low, static_wem_high, static_band_status FROM weekly_em WHERE week_start='2026-09-21'").fetchone()
        half = 0.8 * 757.0 * 0.20 * (7 / 365) ** 0.5
        self.assertAlmostEqual(row[0], round(757.0 - half, 2), places=2)
        self.assertAlmostEqual(row[1], round(757.0 + half, 2), places=2)
        self.assertEqual(row[2], "ok")

    def test_capture_prices_the_band_off_the_atm_straddle_when_one_is_given(self):
        conn = db_with_week()
        self.addCleanup(conn.close)
        fa.set_next_week_static_wem(conn, "2026-09-18", 0.20, atm_straddle=12.14)
        lo, hi, straddle, days = conn.execute(
            "SELECT static_wem_low, static_wem_high, atm_straddle, static_wem_days FROM weekly_em WHERE week_start='2026-09-21'").fetchone()
        self.assertAlmostEqual(hi, round(757.0 + 12.14, 2), places=2)
        self.assertAlmostEqual(lo, round(757.0 - 12.14, 2), places=2)
        self.assertEqual(straddle, 12.14)
        self.assertEqual(days, 7)

    def test_the_range_is_the_size_of_the_theotrade_script(self):
        script = 723.41 * 0.1769 * (6 / 365) ** 0.5 * 0.70
        self.assertAlmostEqual(fa.expected_move(723.41, 0.1359, 8), script, delta=0.25)

    def test_the_formula_matches_a_traded_straddle(self):
        self.assertAlmostEqual(fa.expected_move(723.41, 0.1359, 8), 11.77, delta=0.25)

    def test_capture_is_written_once(self):
        conn = db_with_week()
        self.addCleanup(conn.close)
        fa.set_next_week_static_wem(conn, "2026-09-18", 0.20)
        fa.set_next_week_static_wem(conn, "2026-09-18", 0.50)
        self.assertEqual(conn.execute("SELECT static_wem_iv FROM weekly_em WHERE week_start='2026-09-21'").fetchone()[0], 0.20)

    def test_null_close_does_not_raise_and_writes_nothing(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        fa.init_db(conn)
        conn.execute("INSERT INTO daily_ohlcv (date,open,high,low,close,volume) VALUES ('2026-09-18', 751.0, 758.0, 748.0, NULL, 1)")
        fa.set_next_week_static_wem(conn, "2026-09-18", 0.20)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM weekly_em").fetchone()[0], 0)


class VixFallback(unittest.TestCase):
    def test_capture_uses_the_vix_close_when_no_weekly_iv_and_labels_it(self):
        conn = db_with_week()
        self.addCleanup(conn.close)
        original = fa.vix_close_on
        fa.vix_close_on = lambda d: 0.1481
        try:
            fa.set_next_week_static_wem(conn, "2026-09-18", None)
        finally:
            fa.vix_close_on = original
        row = conn.execute("SELECT static_wem_iv, static_band_status FROM weekly_em WHERE week_start='2026-09-21'").fetchone()
        self.assertAlmostEqual(row[0], 0.1481 / fa.VIX_TO_ATM, places=6)
        self.assertEqual(row[1], "vix")

    def test_a_weekly_iv_capture_replaces_a_vix_band(self):
        conn = db_with_week()
        self.addCleanup(conn.close)
        original = fa.vix_close_on
        fa.vix_close_on = lambda d: 0.1481
        try:
            fa.set_next_week_static_wem(conn, "2026-09-18", None)
        finally:
            fa.vix_close_on = original
        fa.set_next_week_static_wem(conn, "2026-09-18", 0.20)
        row = conn.execute("SELECT static_wem_iv, static_band_status FROM weekly_em WHERE week_start='2026-09-21'").fetchone()
        self.assertEqual(row, (0.20, "ok"))

    def test_vix_bands_are_scored(self):
        conn = db_with_week()
        self.addCleanup(conn.close)
        conn.execute("UPDATE weekly_em SET static_band_status='vix'")
        fa.score_week(conn, "2026-09-14", "2026-09-18", 760.0, settled=True)
        self.assertEqual(conn.execute("SELECT closed_inside FROM weekly_em").fetchone()[0], 1)


class WeeklyExpiry(unittest.TestCase):
    def test_a_holiday_friday_uses_that_weeks_thursday_expiry(self):
        exps = [date(2026, 12, 18), date(2026, 12, 21), date(2026, 12, 24), date(2026, 12, 31), date(2027, 1, 8)]
        self.assertEqual(fa.pick_weekly_expiry(exps, date(2026, 12, 18)), date(2026, 12, 24))
        self.assertEqual(fa.pick_weekly_expiry(exps, date(2026, 12, 24)), date(2026, 12, 31))
        self.assertEqual(fa.pick_weekly_expiry(exps, date(2026, 12, 31)), date(2027, 1, 8))

    def test_an_unlisted_weekly_expiry_is_not_replaced_by_another(self):
        self.assertIsNone(fa.pick_weekly_expiry([date(2026, 9, 18), date(2026, 10, 2)], date(2026, 9, 18)))

    def test_same_day_expiry_is_never_the_weekly(self):
        friday = date(2026, 9, 18)
        exps = [date(2026, 9, 18), date(2026, 9, 21), date(2026, 9, 25), date(2026, 10, 2)]
        self.assertEqual(fa.pick_weekly_expiry(exps, friday), date(2026, 9, 25))

    def test_midweek_picks_this_friday(self):
        self.assertEqual(fa.pick_weekly_expiry([date(2026, 9, 16), date(2026, 9, 18)], date(2026, 9, 16)), date(2026, 9, 18))


class RebuildEveryWeek(unittest.TestCase):
    NOW = fa.ET.localize(datetime(2026, 12, 31, 17, 0))

    def db(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        fa.init_db(conn)
        for d, c, v in (("2026-12-11", 705.29, 20.0), ("2026-12-14", 710.0, 19.0), ("2026-12-18", 727.39, 14.0), ("2026-12-24", 740.23, 11.0), ("2026-12-31", 723.41, 15.0)):
            conn.execute("INSERT INTO daily_ohlcv (date,open,high,low,close,volume) VALUES (?,?,?,?,?,1)", (d, c, c, c, c))
            conn.execute("INSERT INTO vix_daily VALUES (?,?,?,?,?)", (d, v, v, v, v))
        conn.executemany("INSERT INTO option_chain (captured_at,session_date,spot,expiry,cp,strike,bid,ask,iv) VALUES (?,?,?,?,?,?,?,?,?)", [
            ("2026-12-18T17:19:57-05:00", "2026-12-18", 727.17, e, cp, 727.0, m, m, iv)
            for e, cp, m, iv in (("2026-12-24", "C", 4.845, 0.1164), ("2026-12-24", "P", 3.895, 0.116), ("2027-01-08", "C", 10.755, 0.136), ("2027-01-08", "P", 8.5, 0.1361))])
        conn.execute("INSERT INTO weekly_em (week_start, week_end) VALUES ('2026-12-15','2026-12-18')")
        return conn

    def rows(self, conn):
        return {r[0]: r[1:] for r in conn.execute("SELECT week_start, band_source, static_wem_range/2, static_wem_days, week_close, closed_inside FROM weekly_em ORDER BY 1")}

    def test_every_week_gets_one_monday_row_with_a_source(self):
        import repair_wem as R
        conn = self.db()
        with mock.patch.object(R, "POLYGON_KEY", ""):
            R.rebuild(conn, self.NOW)
            first = self.rows(conn)
            R.rebuild(conn, self.NOW)
        self.assertEqual(self.rows(conn), first)
        self.assertEqual(list(first), ["2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"])
        self.assertEqual([r[0] for r in first.values()], ["VIX", "Straddle", "VIX", "VIX"])
        self.assertAlmostEqual(first["2026-12-21"][1], 8.74, delta=0.011)
        self.assertEqual([r[2] for r in first.values()], [7, 6, 7, 8])
        self.assertEqual(first["2026-12-28"][3:], (723.41, 0))
        self.assertEqual(first["2027-01-04"][3:], (None, None))

    def test_traded_prices_replace_an_estimate_when_a_key_is_set(self):
        import repair_wem as R
        asked = []
        stamp = lambda h, m: int(fa.ET.localize(datetime(2026, 12, 24, h, m)).timestamp() * 1000)

        class Reply:
            status_code, text = 200, ""
            def __init__(self, url): self.c = 4.0 if "C00740000" in url else 3.7
            def raise_for_status(self): pass
            def json(self): return {"results": [{"t": stamp(15, 58), "c": self.c - 1}, {"t": stamp(15, 59), "c": self.c}, {"t": stamp(16, 5), "c": 99}]}

        def get(url, **kw):
            asked.append(url)
            return Reply(url)

        conn = self.db()
        with mock.patch.object(R, "POLYGON_PAUSE_SECONDS", 0), mock.patch.object(R.requests, "get", get):
            self.assertEqual(R.traded_straddle("2026-12-24", date(2026, 12, 31), 740.23), 7.7)
        self.assertIn("O:SPY261231C00740000/range/1/minute/2026-12-24/2026-12-24", asked[0])
        with mock.patch.object(R, "POLYGON_KEY", "k"), mock.patch.object(R, "traded_straddle", lambda d, e, c: 7.7 if d == "2026-12-24" else None):
            R.rebuild(conn, self.NOW)
        source, half = self.rows(conn)["2026-12-28"][:2]
        self.assertEqual(source, "Straddle")
        self.assertAlmostEqual(half, 7.7, delta=0.011)


class SettledWeek(unittest.TestCase):
    def week_close_at(self, target, now):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        fa.init_db(conn)
        conn.executemany("INSERT INTO daily_ohlcv (date,open,high,low,close,volume) VALUES (?,?,?,?,?,1)", [
            ("2026-12-24", 739.0, 741.0, 738.0, 740.23),
            ("2026-12-28", 739.0, 740.0, 736.0, 737.00),
            ("2026-12-31", 728.0, 729.0, 721.0, 723.41),
        ])
        real = fa.session_closed
        with mock.patch.object(fa, "session_closed", lambda d: real(d, fa.ET.localize(now))), mock.patch.object(fa, "_get_vix_iv", lambda: 0.17):
            fa.compute_weekly_em(conn, target, atm_iv_override=0.13)
        return conn.execute("SELECT week_close FROM weekly_em WHERE week_start='2026-12-28'").fetchone()[0]

    def test_a_week_ending_on_a_thursday_settles_at_that_close(self):
        self.assertIsNone(self.week_close_at("2026-12-31", datetime(2026, 12, 31, 15, 40)))
        self.assertEqual(self.week_close_at("2026-12-31", datetime(2026, 12, 31, 16, 7)), 723.41)

    def test_a_holiday_friday_morning_run_keeps_the_settled_close(self):
        self.assertEqual(self.week_close_at("2027-01-01", datetime(2027, 1, 1, 9, 7)), 723.41)


class DotPlot(unittest.TestCase):
    def test_no_week_is_pinned_to_the_edge_of_the_chart(self):
        with open("dashboard2.js", encoding="utf-8") as f:
            s = f.read()
        plot = s[s.index("// ── DOT PLOT"):s.index("// ── THERMOMETER + BELL")]
        self.assertIn("cy=\"${Y(histZ[i]).toFixed(1)}\"", plot)
        self.assertNotIn(", 1)) * ", plot)
        self.assertNotIn("* 0.5), 1)", plot)


class ActiveWeek(unittest.TestCase):
    OLD = {"week_start": "2026-12-28", "week_end": "2027-01-01", "week_close": 723.41, "wem_low": 733.0, "static_wem_low": 729.55}
    NEW = {"week_start": "2027-01-04", "week_end": "2027-01-08", "week_close": None, "wem_low": None, "wem_high": None, "wem_mid": None, "dte": None,
           "friday_close": 723.41, "static_wem_low": 711.64, "static_wem_high": 735.18, "static_wem_range": 23.54, "static_wem_days": 5}

    def pick(self, rows, today):
        with open("shared.js", encoding="utf-8") as f:
            src = f.read()
        js = src[:src.index("const $=id=>")] + f"\nprocess.stdout.write(JSON.stringify(activeWem({json.dumps(rows)}, '{today}') ?? null));"
        return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", check=True).stdout)

    def test_the_next_band_shows_once_the_week_has_closed(self):
        w = self.pick([self.NEW, self.OLD], "2026-12-31")
        self.assertEqual((w["week_start"], w["wem_low"], w["wem_high"], w["wem_mid"], w["dte"]), ("2027-01-04", 711.64, 735.18, 723.41, 5))

    def test_an_open_week_stays_on_screen(self):
        self.assertEqual(self.pick([dict(self.OLD, week_close=None)], "2026-12-30")["week_start"], "2026-12-28")
        self.assertEqual(self.pick([self.NEW, dict(self.OLD, week_close=None)], "2026-12-31")["week_start"], "2026-12-28")

    def test_a_closed_week_shows_when_no_next_band_is_locked(self):
        self.assertEqual(self.pick([self.OLD], "2026-12-31")["week_start"], "2026-12-28")
        self.assertIsNone(self.pick([], "2026-12-31"))

    def test_the_week_is_picked_in_one_place(self):
        for name in ("dashboard1.js", "dashboard1b.js", "dashboard2.js", "index.html"):
            with open(name, encoding="utf-8") as f:
                self.assertNotRegex(f.read(), r"const (wem|cur)\s*=[^;]*(\.find\(w=>|weekly_em\?*\.*\[0\])", name)


class Stats(unittest.TestCase):
    def test_stats_count_only_scored_weeks_and_carry_the_window(self):
        rows = [
            dict(week_start="2026-01-05", week_end="2026-01-09", week_close=1, static_band_status="ok", static_wem_range=20.0, closed_inside=1, breach=0, breach_intraweek=0, weekly_gap=1.0, friday_close=700.0, gap_filled=1, breach_side=None, breach_amount=None, breach_day=None),
            dict(week_start="2026-01-12", week_end="2026-01-16", week_close=1, static_band_status="unavailable", static_wem_range=20.0, closed_inside=None, breach=None, breach_intraweek=None, weekly_gap=1.0, friday_close=700.0, gap_filled=1, breach_side=None, breach_amount=None, breach_day=None),
        ]
        st = fa.build_wem_stats(rows)
        self.assertEqual(st["total_weeks"], 1)
        self.assertEqual(st["window"], {"from": "2026-01-05", "to": "2026-01-09"})
        self.assertEqual(st["pct_inside"], 100.0)


if __name__ == "__main__":
    unittest.main()
