import json
import os
import re
import sqlite3
import subprocess
import tempfile
import unittest
from datetime import datetime

import pytz

import generate_range_filter as R

ET = pytz.timezone("America/New_York")


def clock(now_hhmm, dow, event="schedule", schedule="30 13-21 * * 1-5"):
    with open(".github/workflows/spy_tracker.yml", encoding="utf-8") as f:
        s = f.read()
    body = s[s.index("- name: Session clock"):]
    body = body[body.index("run: |") + 6:body.index("- name:", 10)]
    script = "\n".join(l[10:] if l.startswith("          ") else l for l in body.split("\n"))
    script = script.replace("${{ github.event_name == 'workflow_dispatch' }}", "true" if event == "workflow_dispatch" else "false")
    script = script.replace("${{ github.event.schedule }}", schedule)
    fd, path = tempfile.mkstemp(dir=".", prefix="clock_", suffix=".out")
    os.close(fd)
    try:
        name = os.path.basename(path)
        fake = f'date() {{ case "$*" in *%H%M*) echo {now_hhmm};; *%u*) echo {dow};; *%M*) echo {now_hhmm[2:]};; esac; }}\nGITHUB_OUTPUT={name}\n'
        subprocess.run(["bash", "-c", fake + script], capture_output=True, text=True, check=True)
        with open(path, encoding="utf-8") as f:
            out = f.read()
    finally:
        os.remove(path)
    return dict(re.findall(r"^(run|close)=(\w+)\r?$", out, re.M))


class Clock(unittest.TestCase):
    def test_a_post_close_run_that_starts_late_still_does_the_close_work(self):
        self.assertEqual(clock("1845", 1), {"run": "true", "close": "true"})
        self.assertEqual(clock("1805", 1), {"run": "true", "close": "true"})

    def test_close_work_never_runs_in_a_run_that_is_not_allowed(self):
        self.assertEqual(clock("1845", 6), {"run": "false", "close": "false"})
        self.assertEqual(clock("0800", 2), {"run": "false", "close": "false"})

    def test_intraday_runs_do_not_do_close_work(self):
        self.assertEqual(clock("1459", 1), {"run": "true", "close": "false"})

    def test_only_the_ten_oclock_schedule_is_trimmed_to_ten(self):
        self.assertEqual(clock("1000", 1, schedule="0 14,15 * * 1-5"), {"run": "true", "close": "false"})
        self.assertEqual(clock("1100", 1, schedule="0 14,15 * * 1-5"), {"run": "false", "close": "false"})
        self.assertEqual(clock("1107", 1), {"run": "true", "close": "false"})

    def test_a_manual_run_always_does_everything(self):
        self.assertEqual(clock("0300", 7, event="workflow_dispatch", schedule=""), {"run": "true", "close": "true"})


class FinishedSessions(unittest.TestCase):
    def db(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute("CREATE TABLE daily_ohlcv (date TEXT PRIMARY KEY, open REAL, high REAL, low REAL, close REAL)")
        conn.executemany("INSERT INTO daily_ohlcv VALUES (?,?,?,?,?)", [
            ("2026-09-18", 764.0, 765.0, 761.0, 761.69), ("2026-09-21", 766.25, 774.62, 766.03, 773.1)])
        return conn

    def test_an_unfinished_session_is_left_out_until_the_close(self):
        mid = ET.localize(datetime(2026, 9, 21, 14, 59))
        after = ET.localize(datetime(2026, 9, 21, 16, 0))
        self.assertEqual([r[0] for r in R.daily_rows(self.db(), mid)], ["2026-09-18"])
        self.assertEqual([r[0] for r in R.daily_rows(self.db(), after)], ["2026-09-18", "2026-09-21"])


if __name__ == "__main__":
    unittest.main()
