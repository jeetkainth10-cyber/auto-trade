"""
Backtest of the "Zow ScalPro AI V1.3" TradingView indicator, ported line by line from Pine v6.

It answers two questions:
  1. What the indicator's dashboard claims (its "Day Win / Day Loss" pips).
  2. What a real account would actually make from the same signals, starting with $100.

Signal modes:
  zow        the indicator's own BUY/SELL signals (filtered EMA cross OR new trend continuation)
  ema_stack  enter only when all 3 EMAs line up fresh in one direction
             (fast > mid > slow for BUY, fast < mid < slow for SELL)

Trade management (identical levels to the indicator):
  SL = entry -/+ ATR(8) * 1.91, TP1/TP2/TP3 = 1.0R / 1.8R / 2.8R
  Position split into 3 equal parts, one part closed at each TP, the rest stops at SL.
  If SL and a TP are touched in the same bar the SL counts first (same as the indicator).
  An opposite signal closes the open trade at that bar's close and reverses.
  --breakeven moves the SL to entry after TP1 (optional improvement).

Data:
  --file any OHLC CSV (TradingView export, MT5 "Export Bars", or this repo's nifty/banknifty files)
  --sim-gold N   simulate N independent months of 1-minute gold instead

Examples:
  python backtest/zow_backtest.py --file nifty50_5m.csv --cost 1.0
  python backtest/zow_backtest.py --file XAUUSD_M1.csv --gold
  python backtest/zow_backtest.py --sim-gold 12 --mode ema_stack
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd


# ------------------------------------------------------------------ Pine-equivalent indicators

def pine_rma(x, n):
    """ta.rma: Wilder's average, seeded with an SMA of the first n valid values."""
    out = np.full(len(x), np.nan)
    s, cnt, prev = 0.0, 0, np.nan
    for i, v in enumerate(x):
        if np.isnan(v):
            continue
        if np.isnan(prev):
            s += v
            cnt += 1
            if cnt == n:
                prev = s / n
                out[i] = prev
        else:
            prev = (prev * (n - 1) + v) / n
            out[i] = prev
    return out


def pine_ema(x, n):
    """ta.ema: alpha = 2/(n+1), seeded with an SMA."""
    out = np.full(len(x), np.nan)
    a = 2.0 / (n + 1)
    s, cnt, prev = 0.0, 0, np.nan
    for i, v in enumerate(x):
        if np.isnan(prev):
            s += v
            cnt += 1
            if cnt == n:
                prev = s / n
                out[i] = prev
        else:
            prev = a * v + (1 - a) * prev
            out[i] = prev
    return out


def indicators(df, fast=10, mid=20, slow=50, rsi_len=8, adx_len=8, atr_len=8):
    c, h, l = df["close"].values, df["high"].values, df["low"].values
    pc = np.r_[np.nan, c[:-1]]
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    tr[0] = h[0] - l[0]

    ch = np.r_[np.nan, np.diff(c)]
    up = pine_rma(np.where(np.isnan(ch), np.nan, np.maximum(ch, 0)), rsi_len)
    dn = pine_rma(np.where(np.isnan(ch), np.nan, np.maximum(-ch, 0)), rsi_len)
    with np.errstate(divide="ignore", invalid="ignore"):
        rsi = np.where(dn == 0, 100.0, np.where(up == 0, 0.0, 100 - 100 / (1 + up / dn)))

    upm = np.r_[np.nan, np.diff(h)]
    dnm = np.r_[np.nan, -np.diff(l)]
    plus_dm = np.where(np.isnan(upm), np.nan, np.where((upm > dnm) & (upm > 0), upm, 0.0))
    minus_dm = np.where(np.isnan(dnm), np.nan, np.where((dnm > upm) & (dnm > 0), dnm, 0.0))
    trur = pine_rma(tr, adx_len)
    with np.errstate(divide="ignore", invalid="ignore"):
        dip = 100 * pine_rma(plus_dm, adx_len) / trur
        dim = 100 * pine_rma(minus_dm, adx_len) / trur
        ssum = dip + dim
        adx = 100 * pine_rma(np.abs(dip - dim) / np.where(ssum == 0, 1, ssum), adx_len)

    return dict(ef=pine_ema(c, fast), em=pine_ema(c, mid), es=pine_ema(c, slow),
                rsi=rsi, atr=pine_rma(tr, atr_len), dip=dip, dim=dim, adx=adx)


def signals(df, ind, mode="zow", adx_min=20.0, cross_filter=True):
    c = df["close"].values
    ef, em, es, rsi, adx, dip, dim = (ind[k] for k in ("ef", "em", "es", "rsi", "adx", "dip", "dim"))
    with np.errstate(invalid="ignore"):
        bull_trend = (ef > em) & (em > es)
        bear_trend = (ef < em) & (em < es)
        prev = lambda a: np.r_[False, a[:-1]]
        if mode == "ema_stack":
            raw_buy = bull_trend & ~prev(bull_trend)
            raw_sell = bear_trend & ~prev(bear_trend)
        else:
            ef1, em1 = np.r_[np.nan, ef[:-1]], np.r_[np.nan, em[:-1]]
            bull_x = (ef > em) & (ef1 <= em1)
            bear_x = (ef < em) & (ef1 >= em1)
            if cross_filter:
                bull_x &= (c > es) & (adx >= adx_min)
                bear_x &= (c < es) & (adx >= adx_min)
            bull_cont = bull_trend & (c > ef) & (rsi > 50) & (dip > dim) & (adx >= adx_min)
            bear_cont = bear_trend & (c < ef) & (rsi < 50) & (dim > dip) & (adx >= adx_min)
            raw_buy = bull_x | (bull_cont & ~prev(bull_cont))
            raw_sell = bear_x | (bear_cont & ~prev(bear_cont))
    ready = ~np.isnan(es) & ~np.isnan(adx) & ~np.isnan(ind["atr"])
    buy = raw_buy & ~raw_sell & ready
    sell = raw_sell & ~raw_buy & ready
    return buy, sell


# ------------------------------------------------------------------ simulation

@dataclass
class Config:
    start: float = 100.0
    risk: float = 0.01          # fraction of equity risked per trade
    cost: float = 0.20          # round-trip spread/slippage in price units, charged at entry
    contract: float = 100.0     # units per lot (gold: 100 oz)
    min_lot: float = 0.01       # 0 = fractional sizing (no lot rounding)
    max_lots: float = 50.0
    sl_atr: float = 1.91
    rr: tuple = (1.0, 1.8, 2.8)
    breakeven: bool = False
    pip: float = 0.1            # only for the "indicator claims" pip count (gold = 0.1)


@dataclass
class Result:
    trades: list = field(default_factory=list)   # dicts
    equity: list = field(default_factory=list)
    dropped_reversals: int = 0


def split_lots(lots, cfg):
    """Split a position into 3 parts. With lot rounding, 0.01-lot units are dealt TP1, TP2, TP3, TP1..."""
    if cfg.min_lot <= 0:
        return [lots / 3] * 3
    units = int(round(lots / cfg.min_lot))
    parts = [units // 3 + (1 if i < units % 3 else 0) for i in range(3)]
    return [p * cfg.min_lot for p in parts]


def run(df, buy, sell, atr, cfg: Config) -> Result:
    o, h, l, c = (df[k].values for k in ("open", "high", "low", "close"))
    n = len(c)
    res = Result()
    eq = cfg.start
    active = False
    d = 0
    entry = sl = 0.0
    tps = [0.0, 0.0, 0.0]
    hit = [False] * 3
    parts = [0.0] * 3
    start_bar = 0
    risk_dist = 0.0
    trade = None

    def close_trade(exit_reason):
        nonlocal active, trade
        trade["exit"] = exit_reason
        trade["R"] = trade["pnl"] / trade["risk_usd"]
        res.trades.append(trade)
        active = False
        trade = None

    for i in range(n):
        # ---- 1) manage the open trade on this bar (skip the entry bar, like the indicator)
        if active and i > start_bar:
            adverse = h[i] if d < 0 else l[i]
            if (d < 0 and adverse >= sl) or (d > 0 and adverse <= sl):
                remaining = [p for p, hh in zip(parts, hit) if not hh]
                pnl = (sl - entry) * d * cfg.contract * sum(remaining)
                eq += pnl
                trade["pnl"] += pnl
                rem_frac = sum(1 for hh in hit if not hh) / 3
                trade["pnl_price_R"] += (sl - entry) * d / risk_dist * rem_frac
                close_trade("SL" if not hit[0] else ("BE" if cfg.breakeven else f"SL after TP{sum(hit)}"))
            else:
                fav = l[i] if d < 0 else h[i]
                for k in range(3):
                    if not hit[k] and ((d < 0 and fav <= tps[k]) or (d > 0 and fav >= tps[k])):
                        hit[k] = True
                        pnl = (tps[k] - entry) * d * cfg.contract * parts[k]
                        eq += pnl
                        trade["pnl"] += pnl
                        trade["pnl_price_R"] += cfg.rr[k] / 3
                        trade["tp_hits"] = k + 1
                        if k == 0 and cfg.breakeven:
                            sl = entry
                if hit[2]:
                    close_trade("TP3")

        # ---- 2) new signal at bar close
        new_buy = buy[i] and not (active and d == 1)
        new_sell = sell[i] and not (active and d == -1)
        if (new_buy or new_sell) and not math.isnan(atr[i]):
            nd = 1 if new_buy else -1
            if active:  # opposite signal: indicator silently overwrites; a real account must close it
                remaining = [p for p, hh in zip(parts, hit) if not hh]
                pnl = (c[i] - entry) * d * cfg.contract * sum(remaining) - 0  # exit at close
                eq += pnl
                trade["pnl"] += pnl
                rem_frac = sum(1 for hh in hit if not hh) / 3
                trade["pnl_price_R"] += (c[i] - entry) * d / risk_dist * rem_frac
                res.dropped_reversals += 1
                close_trade("reversed")
            if eq <= 0:
                break
            rd = atr[i] * cfg.sl_atr
            if rd <= 0:
                continue
            lots = eq * cfg.risk / (rd * cfg.contract)
            lots = min(lots, cfg.max_lots)
            if cfg.min_lot > 0:
                lots = max(math.floor(lots / cfg.min_lot) * cfg.min_lot, cfg.min_lot)
                # can we even afford the stop with the minimum lot?
                if rd * cfg.contract * lots + cfg.cost * cfg.contract * lots > eq:
                    continue
            d, entry, risk_dist = nd, c[i], rd
            sl = entry - d * rd
            tps = [entry + d * rd * r for r in cfg.rr]
            hit = [False] * 3
            parts = split_lots(lots, cfg)
            cost = cfg.cost * cfg.contract * lots
            eq -= cost
            active, start_bar = True, i
            trade = dict(bar=i, time=df.index[i] if isinstance(df.index, pd.DatetimeIndex) else i,
                         dir="BUY" if d > 0 else "SELL", entry=entry, lots=lots,
                         risk_pct=(rd * cfg.contract * lots) / (eq + cost) * 100,
                         pnl=-cost, pnl_price_R=-cfg.cost / rd, tp_hits=0,
                         risk_usd=rd * cfg.contract * lots)
        res.equity.append(eq)
    return res


def claimed_pips(df, buy, sell, atr, cfg):
    """Exact replica of the indicator's dashboard counting (no money, no costs, reversals ignored)."""
    h, l, c = df["high"].values, df["low"].values, df["close"].values
    win = loss = 0.0
    active, d, start = False, 0, 0
    entry = sl = 0.0
    tps, hit = [0, 0, 0], [False] * 3
    for i in range(len(c)):
        nb = buy[i] and not (active and d == 1)
        ns = sell[i] and not (active and d == -1)
        if ns or nb:
            d = -1 if ns else 1
            rd = atr[i] * cfg.sl_atr
            entry, sl = c[i], c[i] - d * rd
            tps = [entry + d * rd * r for r in cfg.rr]
            hit, active, start = [False] * 3, True, i
        if active and i > start:
            if (d < 0 and h[i] >= sl) or (d > 0 and l[i] <= sl):
                loss += abs(sl - entry) / cfg.pip
                active = False
            else:
                for k in range(3):
                    if not hit[k] and ((d < 0 and l[i] <= tps[k]) or (d > 0 and h[i] >= tps[k])):
                        hit[k] = True
                        win += abs(tps[k] - (entry if k == 0 else tps[k - 1])) / cfg.pip
                if hit[2]:
                    active = False
    return win, loss


# ------------------------------------------------------------------ data

def load_csv(path, resample=None):
    with open(path) as fh:
        first = fh.readline()
    if first[:8].isdigit() and ";" in first:   # NinjaTrader export: yyyyMMdd HHmmss;o;h;l;c;v
        df = pd.read_csv(path, sep=";", header=None, names=["dt", "open", "high", "low", "close", "volume"])
        df.index = pd.to_datetime(df["dt"], format="%Y%m%d %H%M%S")
        df = df[["open", "high", "low", "close"]].astype(float).sort_index()
        return _resample(df, resample)
    df = pd.read_csv(path, sep=None, engine="python")
    df.columns = [c.strip().lower().strip("<>") for c in df.columns]
    if "datetime" not in df.columns:
        if {"date", "time"} <= set(df.columns):
            df["datetime"] = df["date"].astype(str) + " " + df["time"].astype(str)
        elif "time" in df.columns:
            df["datetime"] = df["time"]
        else:
            df["datetime"] = df.iloc[:, 0]
    dt = df["datetime"]
    df["datetime"] = pd.to_datetime(dt, unit="s") if pd.api.types.is_numeric_dtype(dt) else pd.to_datetime(dt)
    df = df.set_index("datetime").sort_index()
    df = df[["open", "high", "low", "close"]].astype(float)
    df = df[(df["high"] > df["low"]) | (df.index == df.index[-1])]  # drop flat filler bars
    return _resample(df, resample)


def _resample(df, rule):
    if not rule:
        return df
    return df.resample(rule).agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()


def sim_gold(months, seed=0, start=3600.0, vol=0.20, sub=4):
    """1-minute gold-like bars: zero drift random walk with fat tails (no built-in edge for anyone)."""
    rng = np.random.default_rng(seed)
    n = 23 * 60 * 21  # one month of 1m bars
    sig = vol / math.sqrt(23 * 60 * 252 * sub)
    frames = []
    for m in range(months):
        z = rng.standard_t(4, n * sub) / math.sqrt(2)
        p = start * np.exp(np.cumsum(sig * z))
        p = np.r_[start, p]
        blk = p[1:].reshape(n, sub)
        o = p[:-1:sub][:n]
        df = pd.DataFrame({"open": o, "high": np.maximum(blk.max(1), o),
                           "low": np.minimum(blk.min(1), o), "close": blk[:, -1]},
                          index=pd.date_range("2026-01-01", periods=n, freq="1min"))
        frames.append(df)
    return frames


# ------------------------------------------------------------------ reporting

def max_drawdown(eq):
    eq = np.asarray(eq)
    if len(eq) == 0:
        return 0.0
    peak = np.maximum.accumulate(eq)
    return float(np.max((peak - eq) / peak))


def summarize(name, df, res, cfg, claimed):
    t = pd.DataFrame(res.trades)
    if t.empty:
        print(f"\n{name}: no trades")
        return {}
    R = t["R"]
    wins = R[R > 0].sum()
    losses = -R[R < 0].sum()
    exits = t["exit"].value_counts()
    tp = t["tp_hits"]
    final = res.equity[-1] if res.equity else cfg.start
    days = max((df.index[-1] - df.index[0]).days, 1) if isinstance(df.index, pd.DatetimeIndex) else None
    print(f"\n=== {name} ===")
    if days:
        print(f"period                 : {df.index[0].date()} -> {df.index[-1].date()} ({days} days, {len(res.equity):,} bars)")
    print(f"trades                 : {len(t):,}   (BUY {sum(t.dir == 'BUY')}, SELL {sum(t.dir == 'SELL')})")
    print(f"reached TP1 / TP2 / TP3: {(tp >= 1).mean():.1%} / {(tp >= 2).mean():.1%} / {(tp >= 3).mean():.1%}")
    print("exits                  : " + ", ".join(f"{k} {v}" for k, v in exits.items()))
    print(f"avg result per trade   : {R.mean():+.3f} R  (after costs)")
    print(f"profit factor          : {wins / losses:.2f}" if losses else "profit factor          : inf")
    print(f"--- indicator dashboard would show: +{claimed[0]:,.0f} win pips / -{claimed[1]:,.0f} loss pips"
          f"  (net {claimed[0] - claimed[1]:+,.0f}; ignores {res.dropped_reversals} reversed trades and all costs)")
    print(f"--- real account: ${cfg.start:,.0f} -> ${final:,.2f}  ({final / cfg.start - 1:+.1%}), "
          f"max drawdown {max_drawdown(res.equity):.1%}, avg actual risk/trade {t.risk_pct.mean():.1f}%")
    return dict(name=name, trades=len(t), tp1=(tp >= 1).mean(), tp3=(tp >= 3).mean(), avgR=R.mean(),
                pf=wins / losses if losses else np.inf, final=final, dd=max_drawdown(res.equity),
                claimed=claimed[0] - claimed[1])


def plot_equity(curves, path, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(11, 5))
    for label, eq in curves:
        ax.plot(eq, label=label, lw=1.2)
    ax.axhline(curves[0][1][0] if len(curves[0][1]) else 100, color="black", ls=":", lw=1)
    ax.set_title(title)
    ax.set_xlabel("bars")
    ax.set_ylabel("account $")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    print(f"\nchart saved to {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", nargs="+", help="one or more files; several files are run in order, "
                    "carrying the account balance forward (e.g. consecutive futures contracts)")
    ap.add_argument("--resample", help="e.g. 5min, 15min")
    ap.add_argument("--contract", type=float, help="$ per 1.0 price move per lot (NQ 20, MNQ 2)")
    ap.add_argument("--min-lot", type=float, help="smallest tradable size (futures 1)")
    ap.add_argument("--sim-gold", type=int, default=0, help="simulate N months of 1-minute gold")
    ap.add_argument("--gold", action="store_true", help="CSV is XAUUSD: 100 oz lots, 0.01 min lot, 0.1 pip")
    ap.add_argument("--mode", choices=["zow", "ema_stack", "both"], default="both")
    ap.add_argument("--start", type=float, default=100.0)
    ap.add_argument("--risk", type=float, default=0.01, help="fraction of equity risked per trade")
    ap.add_argument("--cost", type=float, help="round-trip cost in price units (gold default 0.20)")
    ap.add_argument("--breakeven", action="store_true", help="move SL to entry after TP1")
    ap.add_argument("--chart", default="backtest/zow_result.png")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()

    if a.sim_gold:
        datasets = [(f"sim gold month {i + 1}", d) for i, d in enumerate(sim_gold(a.sim_gold, a.seed))]
        gold = True
    elif a.file:
        datasets = [(f.split("/")[-1], load_csv(f, a.resample)) for f in a.file]
        gold = a.gold
    else:
        ap.error("give --file or --sim-gold")

    if gold:
        cfg = Config(start=a.start, risk=a.risk, cost=0.20 if a.cost is None else a.cost,
                     contract=100, min_lot=0.01, pip=0.1, breakeven=a.breakeven)
    else:  # index data: fractional CFD-style sizing so we measure the signal's edge, not lot limits
        cfg = Config(start=a.start, risk=a.risk, cost=0.0 if a.cost is None else a.cost,
                     contract=1, min_lot=0, max_lots=1e9, pip=1.0, breakeven=a.breakeven)
    if a.contract:
        cfg.contract = a.contract
    if a.min_lot is not None:
        cfg.min_lot = a.min_lot
        cfg.max_lots = 1e9 if a.min_lot == 0 else 100

    modes = ["zow", "ema_stack"] if a.mode == "both" else [a.mode]
    rows, curves = [], []
    for mode in modes:
        if a.file and len(datasets) > 1:
            eq0, all_eq, all_tr, cw, cl, drops = cfg.start, [], [], 0.0, 0.0, 0
            for name, df in datasets:
                c2 = Config(**{**cfg.__dict__, "start": eq0})
                ind = indicators(df)
                b, s = signals(df, ind, mode)
                res = run(df, b, s, ind["atr"], c2)
                w, lo = claimed_pips(df, b, s, ind["atr"], c2)
                cw, cl, drops = cw + w, cl + lo, drops + res.dropped_reversals
                end = res.equity[-1] if res.equity else eq0
                print(f"  {mode:9s} {name:28s} {df.index[0].date()} -> {df.index[-1].date()}  "
                      f"trades {len(res.trades):5d}  ${eq0:,.2f} -> ${end:,.2f}")
                all_eq += res.equity
                all_tr += res.trades
                eq0 = end
            combo = Result(trades=all_tr, equity=all_eq, dropped_reversals=drops)
            span = pd.DatetimeIndex([datasets[0][1].index[0], datasets[-1][1].index[-1]])
            rows.append(summarize(f"{mode} | {len(datasets)} files chained", pd.DataFrame(index=span),
                                  combo, cfg, (cw, cl)))
            curves.append((mode, all_eq))
        elif len(datasets) == 1:
            name, df = datasets[0]
            ind = indicators(df)
            b, s = signals(df, ind, mode)
            res = run(df, b, s, ind["atr"], cfg)
            rows.append(summarize(f"{mode} | {name}", df, res, cfg, claimed_pips(df, b, s, ind["atr"], cfg)))
            curves.append((mode, res.equity))
        else:
            finals, all_r, claimed_net, tp1s = [], [], [], []
            for name, df in datasets:
                ind = indicators(df)
                b, s = signals(df, ind, mode)
                res = run(df, b, s, ind["atr"], cfg)
                t = pd.DataFrame(res.trades)
                finals.append(res.equity[-1])
                all_r += list(t["R"])
                tp1s += list(t["tp_hits"] >= 1)
                w, lo = claimed_pips(df, b, s, ind["atr"], cfg)
                claimed_net.append(w - lo)
                if not curves or len(curves) < len(modes):
                    curves.append((f"{mode} ({name})", res.equity))
            R = np.array(all_r)
            print(f"\n=== {mode} | {len(datasets)} simulated months of 1m gold, ${cfg.start:.0f} start each ===")
            print(f"trades total           : {len(R):,}")
            print(f"reached TP1            : {np.mean(tp1s):.1%}")
            print(f"avg result per trade   : {R.mean():+.3f} R (after ${cfg.cost:.2f} spread)")
            print(f"indicator 'net pips'   : median {np.median(claimed_net):+,.0f} per month")
            print(f"final $ per month      : median ${np.median(finals):,.2f}, best ${max(finals):,.2f}, "
                  f"worst ${min(finals):,.2f}")
            print(f"months that made money : {sum(f > cfg.start for f in finals)} of {len(finals)}")
    if curves:
        plot_equity(curves, a.chart, f"Zow ScalPro backtest, ${cfg.start:.0f} start, risk {cfg.risk:.0%}/trade")


if __name__ == "__main__":
    main()
