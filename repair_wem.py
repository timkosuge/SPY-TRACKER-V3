import os
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta

import requests

import fetch_and_analyze as fa

DB_PATH = "spy_data.db"
POLYGON_KEY = os.environ.get("POLYGON_API_KEY", "").strip()
POLYGON_PAUSE_SECONDS = 13


def option_minutes(close_date, expiry, strike, side):
    """Last traded price by minute, up to the 4:00 PM ET close, for one SPY option on one session."""
    ticker = f"O:SPY{expiry:%y%m%d}{side}{round(strike * 1000):08d}"
    url = f"{fa.BASE_URL}/v2/aggs/ticker/{ticker}/range/1/minute/{close_date}/{close_date}"
    for _ in range(3):
        r = requests.get(url, params={"adjusted": "false", "sort": "asc", "limit": 50000, "apiKey": POLYGON_KEY}, timeout=30)
        time.sleep(POLYGON_PAUSE_SECONDS)
        if r.status_code == 429:
            time.sleep(60)
            continue
        if r.status_code in (401, 403):
            sys.exit(f"Polygon refused {ticker}: {r.status_code} {r.text[:200]}")
        r.raise_for_status()
        out = {}
        for b in r.json().get("results") or []:
            t = datetime.fromtimestamp(b["t"] / 1000, fa.ET)
            if t.hour < 16:
                out[t.hour * 60 + t.minute] = b["c"]
        return out
    raise RuntimeError(f"Polygon rate limit held for {ticker}")


def traded_straddle(close_date, expiry, close):
    """ATM straddle from the last 30 minutes in which both sides traded in the same minute."""
    nearest = round(close)
    for strike in sorted((nearest - 1, nearest, nearest + 1), key=lambda k: abs(k - close)):
        calls = option_minutes(close_date, expiry, strike, "C")
        puts = option_minutes(close_date, expiry, strike, "P") if calls else {}
        both = sorted(set(calls) & set(puts))
        if both and both[-1] >= max(max(calls), max(puts)) - 30:
            return round(calls[both[-1]] + puts[both[-1]], 2)
    return None


def rebuild(conn, now=None):
    c = conn.cursor()
    sessions = [(d, v) for d, v in c.execute("SELECT date, close FROM daily_ohlcv WHERE close IS NOT NULL ORDER BY date") if fa.session_closed(d, now)]
    for ws in [r[0] for r in c.execute("SELECT week_start FROM weekly_em").fetchall()]:
        if date.fromisoformat(ws).weekday() != 0:
            c.execute("DELETE FROM weekly_em WHERE week_start=?", (ws,))

    last_close = {}
    for d, v in sessions:
        dt = date.fromisoformat(d)
        last_close[dt - timedelta(days=dt.weekday())] = (d, v)
    this_monday = max(last_close)
    counts = {}
    for prior_monday in sorted(last_close):
        close_date, close = last_close[prior_monday]
        monday = prior_monday + timedelta(days=7)
        if date.fromisoformat(close_date) != fa.last_session_of_week(prior_monday) and prior_monday == this_monday:
            continue
        expiry = fa.last_session_of_week(monday)
        days = (expiry - date.fromisoformat(close_date)).days
        held = c.execute("SELECT static_wem_iv, static_band_status, band_source, atm_straddle, static_wem_days FROM weekly_em WHERE week_start=?", (monday.isoformat(),)).fetchone()

        straddle, iv = fa.chain_straddle(conn, close_date, expiry.isoformat())
        if not straddle and held and held[2] == "Straddle":
            straddle, iv = held[3], held[0]
        if not straddle and POLYGON_KEY and (date.today() - date.fromisoformat(close_date)).days < 728:
            straddle = traded_straddle(close_date, expiry, close)
            iv = round(fa.STRADDLE_TO_RANGE * straddle / fa.expected_move(close, 1, days), 4) if straddle else None
        if straddle:
            half, status, source = fa.STRADDLE_TO_RANGE * straddle, "ok", "Straddle"
        elif held and held[1] == "ok" and held[0] and expiry.weekday() == 4:
            iv = held[0]
            half, status, source = fa.expected_move(close, iv, days), "ok", "ATM IV"
        else:
            iv, source = fa.estimate_atm_iv(conn, close_date)
            if not iv:
                print(f"  {monday}: no volatility index close for {close_date}")
                continue
            half, status = fa.expected_move(close, iv, days), "vix"
        fa.write_static_band(conn, monday, close_date, close, half, iv, status, source, straddle)
        fa.score_week(conn, monday.isoformat(), (monday + timedelta(days=4)).isoformat(), close, settled=fa.session_closed(expiry.isoformat(), now))
        counts[source] = counts.get(source, 0) + 1
        if straddle:
            conn.commit()
    conn.commit()
    return counts


def main():
    conn = sqlite3.connect(DB_PATH)
    fa.init_db(conn)
    print(f"Polygon key: {'present' if POLYGON_KEY else 'not set, past weeks without stored option prices are estimated'}")
    print("weeks by source:", rebuild(conn))
    for label, where in (("all weeks", "1=1"), ("2026", "week_start BETWEEN '2026-01-01' AND '2026-12-31'"), ("since 2011", "week_start>='2011-01-01'"), ("option prices only", "static_band_status='ok'")):
        n, k, half = conn.execute(f"SELECT COUNT(*), SUM(closed_inside), AVG(static_wem_range/2/friday_close*100) FROM weekly_em WHERE week_close IS NOT NULL AND {where}").fetchone()
        print(f"{label}: {k} of {n} closed inside ({k / n * 100:.1f}%), average move ±{half:.2f}%" if n else f"{label}: none")
    conn.close()


if __name__ == "__main__":
    main()
