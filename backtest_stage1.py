#!/usr/bin/env python3
r"""
Trading Desk Ruleset v1 - Stage 1 backtest (BTC-USD spot, long-only, Coinbase Advanced candles)

SETUP
  python3 -m venv .venv && source .venv/bin/activate      (Windows: .venv\Scripts\activate)
  pip install pandas numpy requests

RUN
  python backtest_stage1.py --events events.csv
  python backtest_stage1.py --events events.csv --years 3 --daily-years 10
  python backtest_stage1.py --synthetic            (offline self-test on fake data, results are meaningless)

EVENTS FILE (required for a valid Stage 1 result)
  CSV with one header "datetime_utc" and one FOMC/CPI/NFP release time per row, e.g. 2025-01-10T13:30:00Z
  Source the dates from the official Fed / BLS calendars. Without it the run is marked PROVISIONAL.

OUTPUT: console table plus out/summary.csv and out/trades_<run>.csv
"""
import argparse, os, re, sys, time
import numpy as np
import pandas as pd
import requests
from pandas.tseries.holiday import USFederalHolidayCalendar

API = "https://api.exchange.coinbase.com"
CT = "America/Chicago"
PRODUCT = "BTC-USD"


class Cfg:
    maker = 0.0040
    taker = 0.0060
    slip = 0.0005          # per market/stop fill; ruleset cap is 0.0015
    slip_cap = 0.0015
    risk_pct = 0.005       # equity risked per trade, fees and slippage included
    max_single = 0.20      # single-asset exposure cap
    swing_mult = 0.5       # reduced sizing for overnight/swing runs
    start_equity = 1000.0  # sim equity (percent-based; avoids $1.50 minimum-order artefacts)
    rr = 2.0
    blackout_min = 15
    allow_friday_swing = False
    gates = dict(trades=50, pf=1.25, mdd=10.0)


# ----------------------------------------------------------------- data
def fetch_candles(gran, start, end, cache_dir, refresh=False):
    path = os.path.join(cache_dir, f"{PRODUCT}_{gran}.csv")
    if os.path.exists(path) and not refresh:
        df = pd.read_csv(path)
        df["time"] = pd.to_datetime(df["time"], utc=True)
        df = df.set_index("time").sort_index()
        if df.index[0] <= start + pd.Timedelta(days=5):
            return df[df.index >= start]
    os.makedirs(cache_dir, exist_ok=True)
    rows, cur, step = [], start, pd.Timedelta(seconds=gran * 300)
    s = requests.Session()
    while cur < end:
        nxt = min(cur + step, end)
        for attempt in range(5):
            r = s.get(f"{API}/products/{PRODUCT}/candles", timeout=20,
                      params=dict(granularity=gran, start=cur.isoformat(), end=nxt.isoformat()))
            if r.status_code == 200:
                rows += r.json()
                break
            time.sleep(2 * (attempt + 1))
        else:
            sys.exit(f"STOP: Coinbase API failed 5x for {cur}. Workflow halted, not retrying further.")
        cur = nxt
        time.sleep(0.15)
    df = pd.DataFrame(rows, columns=["time", "low", "high", "open", "close", "volume"])
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df = df.drop_duplicates("time").set_index("time").sort_index()
    df.to_csv(path)
    return df


def synthetic(years):
    rng = np.random.default_rng(7)
    n = int(years * 365 * 96)
    idx = pd.date_range("2022-01-01", periods=n, freq="15min", tz="UTC")
    c = 30000 * np.exp(np.cumsum(rng.normal(0.00001, 0.0035, n)))
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.0015, n)))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.0015, n)))
    v = rng.gamma(2, 50, n)
    return pd.DataFrame(dict(open=o, high=h, low=l, close=c, volume=v), index=idx)


def resample(df, rule):
    return df.resample(rule).agg(dict(open="first", high="max", low="min", close="last", volume="sum")).dropna()


# ----------------------------------------------------------------- indicators
def ema(s, n): return s.ewm(span=n, adjust=False).mean()
def rma(s, n): return s.ewm(alpha=1 / n, adjust=False).mean()


def true_range(df):
    pc = df.close.shift()
    return pd.concat([df.high - df.low, (df.high - pc).abs(), (df.low - pc).abs()], axis=1).max(axis=1)


def atr(df, n=14): return rma(true_range(df), n)


def rsi(c, n=14):
    d = c.diff()
    return 100 - 100 / (1 + rma(d.clip(lower=0), n) / rma((-d).clip(lower=0), n))


def adx(df, n=14):
    up, dn = df.high.diff(), -df.low.diff()
    plus = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=df.index)
    minus = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=df.index)
    a = atr(df, n)
    pdi, mdi = 100 * rma(plus, n) / a, 100 * rma(minus, n) / a
    return rma(100 * (pdi - mdi).abs() / (pdi + mdi), n)


# ----------------------------------------------------------------- calendar helpers
def epoch_s(idx):
    return ((idx - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta("1s")).to_numpy()


def load_events(path, before=None):
    if not path or not os.path.exists(path):
        return None
    ev = pd.read_csv(path)
    ev = pd.to_datetime(ev["datetime_utc"], utc=True).sort_values().reset_index(drop=True)
    if before is not None:
        cutoff = pd.to_datetime(before, utc=True)
        future = ev >= cutoff
        if future.any():
            print(f"WARNING: ignoring {int(future.sum())} event(s) at or after candle data end "
                  f"{cutoff.isoformat()}; verify future dates before adding them to events.csv.")
            ev = ev[~future]
    return ev.reset_index(drop=True)


def blackout_mask(close_times, events, minutes):
    if events is None or len(events) == 0:
        return np.zeros(len(close_times), bool)
    ev = epoch_s(pd.DatetimeIndex(events))
    t = epoch_s(close_times)
    pos = np.searchsorted(ev, t)
    left = np.abs(t - ev[np.clip(pos - 1, 0, len(ev) - 1)])
    right = np.abs(t - ev[np.clip(pos, 0, len(ev) - 1)])
    return np.minimum(left, right) <= minutes * 60


class Cal:
    def __init__(self, df, tf, events, cfg):
        self.close_utc = df.index + pd.Timedelta(seconds=tf)
        ct_close = self.close_utc.tz_convert(CT)
        ct_start = df.index.tz_convert(CT)
        self.start_min = (ct_start.hour * 60 + ct_start.minute).to_numpy()
        self.close_min = (ct_close.hour * 60 + ct_close.minute).to_numpy()
        self.wd = ct_close.weekday.to_numpy()
        self.day = np.array(ct_start.date)
        hol = set(USFederalHolidayCalendar().holidays(df.index[0] - pd.Timedelta(days=2),
                                                     df.index[-1] + pd.Timedelta(days=2)).date)
        self.holiday = np.array([d in hol for d in ct_close.date])
        self.black = blackout_mask(self.close_utc, events, cfg.blackout_min)
        self.event_days = set(pd.DatetimeIndex(events).tz_convert(CT).date) if events is not None else set()
        self.is_event_day = np.array([d in self.event_days for d in self.day])
        self.weekday_ok = (self.wd < 5) & ~self.holiday
        # entry window: candle closes after 8:30 CT and strictly before 14:30 CT
        self.in_hours = (self.close_min > 510) & (self.close_min < 870)
        self.flat = self.close_min >= 870


# ----------------------------------------------------------------- simulator
def run_strategy(name, df, tf, entry_ok, stop, exit_sig, flat, cfg, swing, intraday, day,
                 once_per_day=False, *, diagnostic_include_fee_skips=False):
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    n = len(df)
    raw, taken_days = [], set()
    last_exit, fee_skips, signals = -1, 0, 0
    for i in np.flatnonzero(entry_ok):
        if i <= last_exit or i >= n - 1:
            continue
        st = stop[i]
        if not np.isfinite(st) or st >= c[i]:
            continue
        if once_per_day and day[i] in taken_days:
            continue
        signals += 1
        target = c[i] + cfg.rr * (c[i] - st)
        if cfg.maker + cfg.taker > 0.5 * (target / c[i] - 1):
            fee_skips += 1
            if not diagnostic_include_fee_skips:
                continue
        taken_days.add(day[i])
        ef = c[i] * (1 + cfg.slip)
        xr = xf = reason = fee = None
        for j in range(i + 1, n):
            if intraday and day[j] != day[i]:
                j -= 1
                xr, reason, fee = c[j], "flat_gap", cfg.taker
                xf = xr * (1 - cfg.slip)
                break
            if l[j] <= st:
                xr, reason, fee = min(st, o[j]), "stop", cfg.taker
                xf = xr * (1 - cfg.slip)
                break
            if h[j] >= target:
                xr, reason, fee = target, "target", cfg.maker
                xf = xr
                break
            if flat[j] or exit_sig[j]:
                xr, reason, fee = c[j], "flat" if flat[j] else "signal", cfg.taker
                xf = xr * (1 - cfg.slip)
                break
        if xr is None:
            j = n - 1
            xr, reason, fee = c[j], "data_end", cfg.taker
            xf = xr * (1 - cfg.slip)
        net = xf * (1 - fee) / (ef * (1 + cfg.taker)) - 1
        gross = xr / c[i] - 1
        loss_at_stop = 1 - st * (1 - cfg.slip) * (1 - cfg.taker) / (ef * (1 + cfg.taker))
        frac = min(cfg.risk_pct / loss_at_stop, cfg.max_single) * (cfg.swing_mult if swing else 1.0)
        raw.append(dict(entry_time=df.index[i], exit_time=df.index[j], entry=c[i], stop=st, target=target,
                        exit=xr, reason=reason, gross_ret=gross, net_ret=net, size_frac=frac,
                        bars=j - i))
        last_exit = j
    tr = pd.DataFrame(raw)
    return tr, dict(signals=signals, fee_skips=fee_skips)


def metrics(tr, cfg):
    if tr.empty:
        return dict(trades=0, win_rate=np.nan, pf_net=np.nan, pf_gross=np.nan, mdd=np.nan,
                    net_ret_pct=0.0, avg_gross_pct=np.nan, avg_net_pct=np.nan)
    eq = cfg.start_equity
    curve, pnl_n, pnl_g = [eq], [], []
    for r in tr.itertuples():
        pnl_n.append(eq * r.size_frac * r.net_ret)
        pnl_g.append(eq * r.size_frac * r.gross_ret)
        eq += pnl_n[-1]
        curve.append(eq)
    curve = np.array(curve)
    mdd = ((np.maximum.accumulate(curve) - curve) / np.maximum.accumulate(curve)).max() * 100
    pn, pg = np.array(pnl_n), np.array(pnl_g)

    def pf(p):
        loss = -p[p < 0].sum()
        return p[p > 0].sum() / loss if loss > 0 else (np.inf if p[p > 0].sum() > 0 else np.nan)
    tr["pnl_net"] = pn
    return dict(trades=len(tr), win_rate=(pn > 0).mean() * 100, pf_net=pf(pn), pf_gross=pf(pg), mdd=mdd,
                net_ret_pct=(curve[-1] / cfg.start_equity - 1) * 100,
                avg_gross_pct=tr.gross_ret.mean() * 100, avg_net_pct=tr.net_ret.mean() * 100)


def fee_sensitivity_flag(m, cfg):
    if not m["trades"]:
        return "NO_TRADES"
    if m["pf_net"] > cfg.gates["pf"]:
        return "NET_PF_ABOVE_THRESHOLD"
    if m["pf_gross"] > cfg.gates["pf"]:
        return "GROSS_EDGE_ERASED_BY_FEES"
    return "NO_GROSS_EDGE"


def safe_output_path(out_dir, filename):
    filename = str(filename).replace("<", "lt").replace(">", "gt")
    filename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    stem, extension = os.path.splitext(filename)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip(" ._")
    extension = re.sub(r"[^A-Za-z0-9.]+", "", extension)
    if not stem or stem in {".", ".."}:
        stem = "output"
    if stem.upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        stem = f"_{stem}"
    return os.path.join(out_dir, f"{stem}{extension}")


# ----------------------------------------------------------------- strategies
def s1_orb(df, events, cfg):
    cal = Cal(df, 900, events, cfg)
    is_or = (cal.start_min == 510) | (cal.start_min == 525)
    g = pd.DataFrame(dict(day=cal.day[is_or], h=df.high.to_numpy()[is_or], l=df.low.to_numpy()[is_or])).groupby("day")
    agg = g.agg(hi=("h", "max"), lo=("l", "min"), n=("h", "size"))
    agg = agg[agg.n == 2]
    d = pd.Series(cal.day)
    or_hi = d.map(agg.hi).to_numpy(float)
    or_lo = d.map(agg.lo).to_numpy(float)
    vol_ok = (df.volume >= 1.2 * df.volume.shift(1).rolling(20).mean()).to_numpy()
    a = atr(df, 14).to_numpy()
    c = df.close.to_numpy()
    mid = (or_hi + or_lo) / 2
    stop = np.maximum(mid, c - 1.5 * a)                       # closer (higher) of the two
    ok = (cal.start_min >= 540) & cal.in_hours & cal.weekday_ok & ~cal.black & ~cal.is_event_day \
         & (c > or_hi) & vol_ok & np.isfinite(or_hi)
    z = np.zeros(len(df), bool)
    return run_strategy("ORB_15m", df, 900, ok, stop, z, cal.flat, cfg, False, True, cal.day, once_per_day=True)


def s2_ema(df, tf, events, cfg, swing, swing_n=10):
    cal = Cal(df, tf, events, cfg)
    e9, e21, e200 = ema(df.close, 9), ema(df.close, 21), ema(df.close, 200)
    ax = adx(df, 14)
    cross_up = (e9 > e21) & (e9.shift() <= e21.shift())
    cross_dn = ((e9 < e21) & (e9.shift() >= e21.shift())).to_numpy()
    a = atr(df, 14)
    swing_low = df.low.rolling(swing_n).min()
    stop = np.maximum(swing_low, df.close - 2.0 * a).to_numpy()   # closer (higher) of the two
    ok = (cross_up & (df.close > e200) & (ax > 20)).to_numpy() & cal.in_hours & cal.weekday_ok & ~cal.black
    if swing and not cfg.allow_friday_swing:
        ok &= cal.wd != 4
    flat = np.zeros(len(df), bool) if swing else cal.flat
    return run_strategy("EMA", df, tf, ok, stop, cross_dn, flat, cfg, swing, not swing, cal.day)


def s3_pullback(df, events, cfg, rsi_max):
    cal = Cal(df, 86400, events, cfg)
    c = df.close
    sma200 = c.rolling(200).mean()
    r = rsi(c, 14)
    a = atr(df, 14)
    pct = (1.5 * a / c).clip(0.03, 0.05)
    stop = (c * (1 - pct)).to_numpy()
    ok = ((c > sma200) & (r < rsi_max) & (c > c.shift())).to_numpy() & cal.weekday_ok & ~cal.black
    if not cfg.allow_friday_swing:
        ok &= cal.wd != 4
    ex = (r > 60).to_numpy()
    z = np.zeros(len(df), bool)
    return run_strategy("PULLBACK", df, 86400, ok, stop, ex, z, cfg, True, False, cal.day)


# ----------------------------------------------------------------- main
def verdict(m, cfg):
    g = cfg.gates
    chk = dict(trades=m["trades"] >= g["trades"], pf=bool(m["pf_net"] > g["pf"]) if np.isfinite(m["pf_net"]) or m["pf_net"] == np.inf else False,
               mdd=bool(m["mdd"] < g["mdd"]) if np.isfinite(m["mdd"]) else False)
    return chk, all(chk.values())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=float, default=3.0)
    ap.add_argument("--daily-years", type=float, default=10.0)
    ap.add_argument("--events", default=None)
    ap.add_argument("--cache", default="cache")
    ap.add_argument("--out", default="out")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--slip-bps", type=float, default=5.0)
    ap.add_argument("--allow-friday-swing", action="store_true")
    a = ap.parse_args()
    cfg = Cfg()
    cfg.slip = a.slip_bps / 1e4
    cfg.allow_friday_swing = a.allow_friday_swing
    if cfg.slip > cfg.slip_cap:
        sys.exit("STOP: modelled slippage exceeds the 0.15% ruleset cap.")
    os.makedirs(a.out, exist_ok=True)
    end = pd.Timestamp.now(tz="UTC").floor("D")
    events = load_events(a.events, before=end)
    provisional = events is None or events.empty
    if events is None:
        print("WARNING: no events file. FOMC/CPI/NFP filters NOT applied -> results are PROVISIONAL, not valid for Stage 1.\n")
    elif events.empty:
        print("WARNING: no event dates remain before the candle data end -> results are PROVISIONAL, not valid for Stage 1.\n")

    if a.synthetic:
        m15 = synthetic(a.years)
        m1h, m1d = resample(m15, "1h"), resample(m15, "1D")
    else:
        print("Fetching Coinbase candles (cached after first run)...")
        m15 = fetch_candles(900, end - pd.Timedelta(days=int(365 * a.years)), end, a.cache, a.refresh)
        m1h = fetch_candles(3600, end - pd.Timedelta(days=int(365 * a.years)), end, a.cache, a.refresh)
        m1d = fetch_candles(86400, end - pd.Timedelta(days=int(365 * a.daily_years)), end, a.cache, a.refresh)

    runs = [("1_ORB_15m", lambda: s1_orb(m15, events, cfg)),
            ("2a_EMA_15m_intraday", lambda: s2_ema(m15, 900, events, cfg, False)),
            ("2b_EMA_1H_swing", lambda: s2_ema(m1h, 3600, events, cfg, True)),
            ("3a_Pullback_RSI<35", lambda: s3_pullback(m1d, events, cfg, 35)),
            ("3b_Pullback_RSI<40", lambda: s3_pullback(m1d, events, cfg, 40))]
    rows = []
    for name, fn in runs:
        tr, info = fn()
        m = metrics(tr, cfg)
        chk, ok = verdict(m, cfg)
        if not tr.empty:
            tr.to_csv(safe_output_path(a.out, f"trades_{name}.csv"), index=False)
        rows.append(dict(run=name, signals=info["signals"], fee_drag_skips=info["fee_skips"], trades=m["trades"],
                         win_rate_pct=m["win_rate"], pf_gross=m["pf_gross"], pf_net=m["pf_net"], max_dd_pct=m["mdd"],
                         net_return_pct=m["net_ret_pct"], avg_gross_pct=m["avg_gross_pct"], avg_net_pct=m["avg_net_pct"],
                         fee_sensitivity_flag=fee_sensitivity_flag(m, cfg),
                         gate_trades="PASS" if chk["trades"] else "FAIL", gate_pf="PASS" if chk["pf"] else "FAIL",
                         gate_mdd="PASS" if chk["mdd"] else "FAIL",
                         STAGE1="PASS" if ok and not provisional else ("PASS (PROVISIONAL)" if ok else "FAIL")))
    res = pd.DataFrame(rows)
    res.to_csv(safe_output_path(a.out, "summary.csv"), index=False)
    pd.set_option("display.width", 250, "display.max_columns", 30)
    print(res.round(2).to_string(index=False))
    print(f"\nAssumptions: maker {cfg.maker:.2%}, taker {cfg.taker:.2%}, slippage {cfg.slip:.3%}/market fill, "
          f"risk {cfg.risk_pct:.2%} incl. costs, single-asset cap {cfg.max_single:.0%}, swing size x{cfg.swing_mult}.")
    print("Not testable from OHLCV: spread cap (0.10%), top-of-book depth, 24h volume floor. Verify these live in Stage 2.")
    print("Max drawdown is measured on the closed-trade equity curve, not intra-trade.")
    print("Gates: trades>=50, net PF>1.25, max DD<10%. Overall verdict is in STAGE1.")


if __name__ == "__main__":
    main()
