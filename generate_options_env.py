"""Builds options_env.js: whether the next session is likely to pay or punish someone buying short-dated options for a few hours."""
import csv
import json
import math
import os
import sqlite3
from datetime import date

from payload_meta import session_closed, stamp
from stats_helpers import percentile, wilson
from trading_days import add_trading_days

DB_PATH = "spy_data.db"
OUTPUT = "options_env.js"
FLOOR = 30
SESSION_MINUTES = 390
VIX9D_TO_ATM = 1.15
NEAR_HIGH_PCT = 1.0
FLAT_GAP = 0.25
UNDERMOVING = 1.0
CALM_FRONT = 0.90
OPENING_MINUTES = 30
HOLD_MINUTES = 60
ENTRY_STEP = 10
SPREAD = 0.02
TARGET_GAIN = 0.25
MINUTE_SESSIONS = 250
RECORD_SESSIONS = 20
BAD_RATE, GOOD_RATE = 58.0, 45.0
TIMES_OF_DAY = [("9:00 to 10:30 AM CT", 30, 120), ("11:00 AM to 1:00 PM CT", 150, 270), ("1:00 to 2:00 PM CT", 270, 330)]
EVENTS = [("fomc", "Fed decision", "fomc_dates.csv"), ("nfp", "jobs report", "nfp_dates.csv"), ("cpi", "CPI", "cpi_dates.csv")]


def rate(k, n):
    ci = wilson(k, n)
    return {"k": k, "n": n, "rate": round(k / n * 100, 1) if n else None, "lo": round(ci[0], 1) if ci else None, "hi": round(ci[1], 1) if ci else None}


def bs_price(spot, strike, iv, years, call):
    """Black-Scholes price at a zero rate; intrinsic value once there is no time left."""
    if years <= 0:
        return max(0.0, (spot - strike) if call else (strike - spot))
    rt = iv * math.sqrt(years)
    d1 = (math.log(spot / strike) + 0.5 * iv * iv * years) / rt
    nc = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    return spot * nc(d1) - strike * nc(d1 - rt) if call else strike * nc(rt - d1) - spot * nc(-d1)


def priced_move(close, vix9d):
    """Dollars options price SPY to move in one session, from the 9-day index converted to at-the-money volatility."""
    return close * vix9d / 100 / VIX9D_TO_ATM / math.sqrt(252)


def level(r):
    if not r or r["n"] < FLOOR:
        return None
    return "bad" if r["rate"] >= BAD_RATE else "good" if r["rate"] < GOOD_RATE else "mixed"


def event_dates():
    out = {}
    for key, _, name in EVENTS:
        path = os.path.join("release_dates", name)
        if os.path.exists(path):
            with open(path, newline="", encoding="utf-8") as f:
                out[key] = {r["Date"] for r in csv.DictReader(f) if not (r.get("Notes") or "").strip()}
    return out


def session_frame(conn):
    """One row per session: its high-to-low travel over what options priced, and the conditions known beforehand."""
    rows = [r for r in conn.execute("SELECT date, open, high, low, close FROM daily_ohlcv WHERE close IS NOT NULL AND high IS NOT NULL AND open > 0 ORDER BY date") if session_closed(r[0])]
    term = {d: (a, b) for d, a, b in conn.execute("SELECT date, vix9d, vix FROM vol_term_daily WHERE vix9d > 0 AND vix > 0")}
    ratio, frame = {}, []
    for i in range(20, len(rows) + 1):
        prior = rows[i - 1]
        if prior[0] not in term:
            continue
        v9, vx = term[prior[0]]
        priced = priced_move(prior[4], v9)
        if i < len(rows):
            ratio[i] = (rows[i][2] - rows[i][3]) / priced
        last5 = [ratio.get(k) for k in range(i - 5, i)]
        if any(x is None for x in last5):
            continue
        high20 = max(r[4] for r in rows[i - 20:i])
        row = {"date": rows[i][0] if i < len(rows) else None, "prior": prior[0], "prior_close": prior[4], "priced": priced,
               "below_high_pct": (1 - prior[4] / high20) * 100, "last5": sum(last5) / 5, "front": v9 / vx,
               "travel": ratio.get(i), "gap": abs(rows[i][1] - prior[4]) / priced if i < len(rows) else None}
        row["near_high"] = row["below_high_pct"] < NEAR_HIGH_PCT
        row["undermoving"] = row["last5"] < UNDERMOVING
        row["calm_front"] = row["front"] < CALM_FRONT
        row["before"] = row["near_high"] + row["undermoving"] + row["calm_front"]
        row["flat_gap"] = None if row["gap"] is None else row["gap"] < FLAT_GAP
        row["full"] = None if row["gap"] is None else row["before"] + row["flat_gap"]
        frame.append(row)
    return frame


def ladder(done, key, steps):
    out = []
    for k in range(steps):
        sub = [r["travel"] for r in done if r[key] == k]
        r = rate(sum(1 for x in sub if x < 1), len(sub))
        out.append({"signs": k, "fell_short": r, "median_travel": round(percentile(sub, 0.5), 2) if sub else None, "level": level(r)})
    return out


def minute_closes(conn):
    """Regular-session minute bars for the most recent full sessions."""
    if not conn.execute("SELECT name FROM sqlite_master WHERE name='intraday_bars'").fetchone():
        return {}
    days = [r[0] for r in conn.execute("SELECT date FROM intraday_bars WHERE high IS NOT NULL AND low IS NOT NULL GROUP BY date HAVING COUNT(*) >= 380 ORDER BY date DESC LIMIT ?", (MINUTE_SESSIONS,)) if session_closed(r[0])]
    return {d: conn.execute("SELECT high, low, close FROM intraday_bars WHERE date=? AND high IS NOT NULL AND low IS NOT NULL ORDER BY timestamp", (d,)).fetchall() for d in sorted(days)}


def hold_cost(closes, start, stop, iv):
    """Average percent gained by buying a call and a put together and selling an hour later, entering between two minutes of the session."""
    out = []
    for t in range(start, stop, ENTRY_STEP):
        if t + HOLD_MINUTES >= len(closes):
            break
        s, k = closes[t], round(closes[t])
        t0, t1 = ((1 + (SESSION_MINUTES - m) / SESSION_MINUTES) / 252 for m in (t, t + HOLD_MINUTES))
        paid = bs_price(s, k, iv, t0, True) + bs_price(s, k, iv, t0, False)
        sold = bs_price(closes[t + HOLD_MINUTES], k, iv, t1, True) + bs_price(closes[t + HOLD_MINUTES], k, iv, t1, False)
        out.append((sold - paid - 2 * SPREAD) / paid * 100)
    return sum(out) / len(out) if out else None


def right_side_wins(closes, iv):
    """Entries after the opening range where the side SPY went on to favor gained the target within the hour, as (wins, entries)."""
    wins = n = 0
    for t in range(OPENING_MINUTES, len(closes) - HOLD_MINUTES, ENTRY_STEP):
        s, k = closes[t], round(closes[t])
        t0 = (1 + (SESSION_MINUTES - t) / SESSION_MINUTES) / 252
        need = [(call, (bs_price(s, k, iv, t0, call) + SPREAD) * (1 + TARGET_GAIN)) for call in (True, False)]
        hit = any(bs_price(closes[u], k, iv, (1 + (SESSION_MINUTES - u) / SESSION_MINUTES) / 252, call) > goal
                  for u in range(t + 5, t + HOLD_MINUTES + 1, 5) for call, goal in need)
        wins += hit
        n += 1
    return wins, n


def minute_study(conn, done):
    """What the opening range and the time of day have meant for someone holding a one-day contract for an hour."""
    by_date = {r["date"]: r for r in done}
    study = []
    for d, bars in minute_closes(conn).items():
        r = by_date.get(d)
        if not r:
            continue
        iv = r["priced"] / r["prior_close"] * math.sqrt(252)
        closes = [b[2] for b in bars]
        opening = bars[:OPENING_MINUTES]
        wins, n = right_side_wins(closes, iv)
        study.append({"opening": (max(b[0] for b in opening) - min(b[1] for b in opening)) / r["priced"], "travel": r["travel"], "wins": wins, "entries": n,
                      "cost": hold_cost(closes, OPENING_MINUTES, len(closes), iv), "times": [hold_cost(closes, a, b, iv) for _, a, b in TIMES_OF_DAY]})
    if len(study) < 3 * FLOOR:
        return None
    lo, hi = (percentile([s["opening"] for s in study], q) for q in (1 / 3, 2 / 3))
    avg = lambda v: round(sum(v) / len(v), 1) if v else None
    groups = {}
    for name, test in (("narrow", lambda x: x <= lo), ("middle", lambda x: lo < x < hi), ("wide", lambda x: x >= hi)):
        sub = [s for s in study if test(s["opening"])]
        r = rate(sum(1 for s in sub if s["travel"] < 1), len(sub))
        groups[name] = {"n": len(sub), "fell_short": r, "level": level(r), "hour_cost_pct": avg([s["cost"] for s in sub]),
                        "right_side_win_pct": round(sum(s["wins"] for s in sub) / sum(s["entries"] for s in sub) * 100)}
    return {"sessions": len(study), "narrow_at_or_below": round(lo, 3), "wide_at_or_above": round(hi, 3), "groups": groups,
            "hour_cost_pct": avg([s["cost"] for s in study]),
            "times": [{"label": t[0], "hour_cost_pct": avg([s["times"][i] for s in study if s["times"][i] is not None])} for i, t in enumerate(TIMES_OF_DAY)]}


def build(conn):
    frame = session_frame(conn)
    done = [r for r in frame if r["travel"] is not None]
    if not frame or frame[-1]["date"] is not None:
        return {"available": False}
    now = frame[-1]
    nxt = add_trading_days(date.fromisoformat(now["prior"]), 1).isoformat()
    before, full = ladder(done, "before", 4), ladder(done, "full", 5)
    dates = event_dates()
    event = next(({"name": label, "fell_short": rate(sum(1 for r in done if r["date"] in dates.get(key, ()) and r["travel"] < 1), sum(1 for r in done if r["date"] in dates.get(key, ())))}
                  for key, label, _ in EVENTS if nxt in dates.get(key, ())), None)
    return {"available": True, "as_of": now["prior"], "next_session": nxt, "prior_close": round(now["prior_close"], 2), "priced_dollars": round(now["priced"], 2),
            "flat_gap_dollars": round(now["priced"] * FLAT_GAP, 2), "target_gain_pct": round(TARGET_GAIN * 100), "bad_rate": BAD_RATE, "good_rate": GOOD_RATE, "opening_minutes": OPENING_MINUTES,
            "signs": [{"id": "near_high", "on": now["near_high"], "value": round(now["below_high_pct"], 1)},
                      {"id": "undermoving", "on": now["undermoving"], "value": round(now["last5"] * 100)},
                      {"id": "calm_front", "on": now["calm_front"], "value": round(now["front"] * 100)}],
            "signs_before_open": now["before"], "before_open": before, "after_open": full,
            "all_sessions": rate(sum(1 for r in done if r["travel"] < 1), len(done)), "first": done[0]["date"] if done else None,
            "event": event, "minutes": minute_study(conn, done),
            "record": [{"date": r["date"], "signs": r["full"], "level": full[r["full"]]["level"], "priced": round(r["priced"], 2),
                        "traveled": round(r["travel"] * r["priced"], 2), "fell_short": r["travel"] < 1} for r in done[-RECORD_SESSIONS:]][::-1]}


def main():
    conn = sqlite3.connect(DB_PATH)
    out = build(conn)
    conn.close()
    out.update(stamp(out.get("as_of")))
    with open(OUTPUT, "w") as f:
        f.write("const OPTIONS_ENV = " + json.dumps(out, separators=(",", ":")) + ";\n")
    if out["available"]:
        b = out["before_open"][out["signs_before_open"]]
        print(f"{OUTPUT}: {out['next_session']} has {out['signs_before_open']} of 3 warning signs, SPY fell short of priced on {b['fell_short']['rate']}% of {b['fell_short']['n']} sessions like it")
    else:
        print(f"{OUTPUT}: no reading, the 9-day index is missing for the last session")


if __name__ == "__main__":
    main()
