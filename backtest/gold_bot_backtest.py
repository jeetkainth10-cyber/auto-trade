"""
Gold (XAUUSD) "robot" backtester.

Recreates the strategy seen in the "Power of robot" Facebook reels
($13 -> $107,151 in ~1 hour) and tests it honestly:

  * always SELL gold (configurable)
  * size grows with equity: ~2 lots per $1,000 equity (read off the screenshots:
    $474 -> 0.49 lots, $1,107 -> 7 lots, $16,800 -> 30 lots, $70,346 -> 150 lots)
  * take a small profit, NO stop-loss, re-enter immediately
  * very high ("unlimited") leverage, account is wiped at stop-out

Two modes:

  monte-carlo  Simulate thousands of $13 accounts on realistic gold-like price
               paths and count how many reach $100k vs. how many go to $0.
  csv          Run the same strategy on real XAUUSD bars (e.g. M1/M5 exported
               from MetaTrader 5). Every trading day is treated as a fresh $13
               account, so you see the result for every day in the file.

Also has a "safe" preset (1% risk per trade with a stop-loss) for comparison.

Examples:
  python backtest/gold_bot_backtest.py monte-carlo
  python backtest/gold_bot_backtest.py monte-carlo --preset safe
  python backtest/gold_bot_backtest.py csv --file XAUUSD_M5.csv
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass

import numpy as np

OZ_PER_LOT = 100.0  # 1 standard lot of XAUUSD = 100 troy ounces


@dataclass
class Strategy:
    direction: str = "sell"        # sell | buy | random
    sizing: str = "lots_per_1k"    # lots_per_1k | risk_pct
    lots_per_1k: float = 2.0       # lots held per $1,000 equity (video ~2)
    risk_pct: float = 0.01         # used when sizing == risk_pct
    tp_move: float = 1.0           # take profit, in $ of gold price
    sl_move: float = 0.0           # stop loss in $ of gold price (0 = none, like the video)
    spread: float = 0.20           # broker spread in $ (round-trip cost per oz)
    min_lot: float = 0.01
    max_lots: float = 200.0
    stopout_level: float = 0.0     # margin level % at which broker force-closes (0% on "unlimited" brokers)
    start_balance: float = 13.0
    target: float = 100_000.0      # "1 lakh dollars" - stop trading once reached


def leverage_for(equity: np.ndarray) -> np.ndarray:
    """Typical 'unlimited leverage' broker tiers: leverage shrinks as equity grows."""
    lev = np.full_like(equity, 1e9)          # effectively unlimited for small accounts
    lev = np.where(equity >= 5_000, 2_000.0, lev)
    lev = np.where(equity >= 30_000, 1_000.0, lev)
    return lev


def run_strategy(o, h, l, s: Strategy, rng: np.random.Generator):
    """
    Vectorised over accounts. o/h/l are arrays shaped (n_accounts, n_bars); NaN = no bar.
    Returns final equity, peak equity, number of closed trades, and an equity history.
    Intrabar order is pessimistic: if both TP and the adverse level are touched in
    the same bar, the adverse one is assumed to happen first.
    """
    n, T = o.shape
    eq = np.full(n, s.start_balance)
    peak = eq.copy()
    in_pos = np.zeros(n, bool)
    entry = np.zeros(n)
    lots = np.zeros(n)
    dirn = np.zeros(n)          # +1 buy, -1 sell
    done = np.zeros(n, bool)    # busted or reached target
    trades = np.zeros(n, int)
    hist = np.empty((n, T + 1))
    hist[:, 0] = eq

    for t in range(T):
        ot, ht, lt = o[:, t], h[:, t], l[:, t]
        valid = ~np.isnan(ot) & ~done

        # ---- open new positions at bar open ----
        opening = valid & ~in_pos
        if opening.any():
            if s.sizing == "lots_per_1k":
                want = eq / 1000.0 * s.lots_per_1k
            else:
                risk_dist = (s.sl_move if s.sl_move > 0 else 5.0) + s.spread
                want = eq * s.risk_pct / (risk_dist * OZ_PER_LOT)
            # margin cap
            max_by_margin = eq * leverage_for(eq) / (ot * OZ_PER_LOT)
            want = np.minimum(np.minimum(want, max_by_margin), s.max_lots)
            want = np.floor(np.nan_to_num(want) / s.min_lot) * s.min_lot
            cant = opening & (want < s.min_lot)
            done |= cant                       # too small to trade = effectively bust
            go = opening & ~cant
            if s.direction == "sell":
                d = np.full(n, -1.0)
            elif s.direction == "buy":
                d = np.full(n, 1.0)
            else:
                d = rng.choice([-1.0, 1.0], size=n)
            dirn = np.where(go, d, dirn)
            # buys fill at ask (open + spread), sells at bid (open)
            entry = np.where(go, np.where(d > 0, ot + s.spread, ot), entry)
            lots = np.where(go, want, lots)
            in_pos |= go

        act = valid & in_pos
        if not act.any():
            hist[:, t + 1] = eq
            continue

        # exit prices: a sell is closed by buying at ask (bid + spread); a buy is closed at bid
        adverse_px = np.where(dirn < 0, ht + s.spread, lt)
        favour_px = np.where(dirn < 0, lt + s.spread, ht)

        pnl_adv = (adverse_px - entry) * dirn * lots * OZ_PER_LOT
        margin = lots * OZ_PER_LOT * entry / leverage_for(eq)
        stop_eq = margin * s.stopout_level / 100.0

        # 1) stop-loss (if any)
        sl_hit = np.zeros(n, bool)
        if s.sl_move > 0:
            sl_hit = act & ((adverse_px - entry) * dirn <= -s.sl_move)
            sl_eq = eq - s.sl_move * lots * OZ_PER_LOT
        # 2) broker stop-out / wipe-out
        so_hit = act & ~sl_hit & (eq + pnl_adv <= stop_eq)
        # 3) take profit
        tp_hit = act & ~sl_hit & ~so_hit & ((favour_px - entry) * dirn >= s.tp_move)

        if s.sl_move > 0:
            eq = np.where(sl_hit, sl_eq, eq)
        eq = np.where(so_hit, np.maximum(stop_eq, 0.0), eq)   # negative-balance protection
        eq = np.where(tp_hit, eq + s.tp_move * lots * OZ_PER_LOT, eq)

        closed = sl_hit | so_hit | tp_hit
        trades += closed
        in_pos &= ~closed
        done |= so_hit & (eq < 1.0)
        peak = np.maximum(peak, eq)
        done |= eq >= s.target

        # mark open positions to market at bar close for the history
        float_eq = eq.copy()
        still = act & ~closed
        mid = (ht + lt) / 2
        c = np.where(dirn < 0, mid + s.spread, mid)
        float_eq[still] += ((c - entry) * dirn * lots * OZ_PER_LOT)[still]
        hist[:, t + 1] = float_eq

    # positions still open at the end are valued at their last mark
    final = np.where(in_pos & ~done, np.maximum(hist[:, -1], 0.0), eq)
    return final, peak, trades, hist


# --------------------------------------------------------------------------- data

def simulate_gold_bars(n_paths, n_bars, start=3600.0, annual_vol=0.20, sub=5, seed=0):
    """
    Gold-like 5-minute OHLC bars: zero drift, fat-tailed (Student-t, df=4) moves,
    ~20% annual volatility (gold's 2025-26 range). Built from `sub` sub-steps per bar
    so highs/lows are realistic.
    """
    rng = np.random.default_rng(seed)
    bars_per_year = 23 * 12 * 252
    sig = annual_vol / np.sqrt(bars_per_year * sub)
    df = 4
    z = rng.standard_t(df, size=(n_paths, n_bars * sub)) / np.sqrt(df / (df - 2))
    logp = np.log(start) + np.cumsum(sig * z, axis=1)
    p = np.exp(np.concatenate([np.full((n_paths, 1), np.log(start)), logp], axis=1))
    o = p[:, :-1:sub][:, :n_bars]
    blk = p[:, 1:].reshape(n_paths, n_bars, sub)
    h = np.maximum(blk.max(2), o)
    l = np.minimum(blk.min(2), o)
    return o, h, l, rng


def load_csv_days(path):
    import pandas as pd
    df = pd.read_csv(path, sep=None, engine="python")
    df.columns = [c.strip().lower().strip("<>") for c in df.columns]
    if "datetime" not in df.columns:
        if {"date", "time"} <= set(df.columns):
            df["datetime"] = df["date"].astype(str) + " " + df["time"].astype(str)
        else:
            df["datetime"] = df.iloc[:, 0]
    df["datetime"] = pd.to_datetime(df["datetime"])
    df = df.sort_values("datetime")
    days = [g for _, g in df.groupby(df["datetime"].dt.date) if len(g) > 10]
    T = max(len(g) for g in days)
    o = np.full((len(days), T), np.nan)
    h, l = o.copy(), o.copy()
    for i, g in enumerate(days):
        k = len(g)
        o[i, :k], h[i, :k], l[i, :k] = g["open"], g["high"], g["low"]
    labels = [str(g["datetime"].dt.date.iloc[0]) for g in days]
    return o, h, l, labels


# --------------------------------------------------------------------------- report

def report(final, peak, trades, s: Strategy, title):
    n = len(final)
    hit = final >= s.target
    bust = final < 1.0
    print(f"\n=== {title} ===")
    print(f"accounts simulated     : {n:,}  (each starts with ${s.start_balance:,.2f})")
    print(f"reached ${s.target:,.0f}      : {hit.sum():,}  ({hit.mean():.3%})")
    print(f"blown up (< $1)        : {bust.sum():,}  ({bust.mean():.1%})")
    print(f"median final balance   : ${np.median(final):,.2f}")
    print(f"average final balance  : ${final.mean():,.2f}")
    print(f"total money in         : ${s.start_balance * n:,.0f}")
    print(f"total money out        : ${final.sum():,.0f}")
    print(f"best account peak      : ${peak.max():,.2f}")
    print(f"median trades per acct : {int(np.median(trades))}")
    if hit.any():
        print(f"\n-> 1 in every {n / hit.sum():,.0f} accounts makes the 'video'.")
        print("   The other accounts never get filmed.")
    else:
        print(f"\n-> Not a single one of {n:,} accounts reached the target.")


def plot(hist, final, s, path, title):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    fig, ax = plt.subplots(1, 2, figsize=(13, 5))
    idx_win = np.where(final >= s.target)[0][:5]
    idx_rest = np.arange(min(200, len(final)))
    for i in idx_rest:
        ax[0].plot(np.maximum(hist[i], 0.5), color="#c0392b", alpha=0.15, lw=0.8)
    for i in idx_win:
        ax[0].plot(np.maximum(hist[i], 0.5), color="#2471a3", lw=1.8)
    ax[0].set_yscale("log")
    ax[0].axhline(s.target, color="gray", ls="--", lw=1)
    ax[0].axhline(s.start_balance, color="black", ls=":", lw=1)
    ax[0].set_title("Equity paths (red = 200 random accounts, blue = 'winners')")
    ax[0].set_xlabel("5-minute bars")
    ax[0].set_ylabel("equity $ (log)")
    ax[1].hist(np.log10(np.maximum(final, 0.5)), bins=60, color="#7f8c8d")
    ax[1].set_title("Final balance (log10 $); far left = blown up")
    ax[1].set_xlabel("log10(final balance $)")
    fig.suptitle(title)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    print(f"chart saved to {path}")


PRESETS = {
    # what the reel does
    "video": dict(direction="sell", sizing="lots_per_1k", lots_per_1k=2.0, tp_move=1.0, sl_move=0.0),
    # sane comparison: 1% risk per trade, stop-loss 2x take-profit... still no edge, just slow
    "safe": dict(direction="sell", sizing="risk_pct", risk_pct=0.01, tp_move=5.0, sl_move=5.0,
                 start_balance=1000.0, target=100_000.0),
}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["monte-carlo", "csv"])
    ap.add_argument("--preset", choices=PRESETS, default="video")
    ap.add_argument("--file", help="CSV of XAUUSD bars (csv mode)")
    ap.add_argument("--accounts", type=int, default=20_000)
    ap.add_argument("--bars", type=int, default=276, help="5-min bars per session (276 = one 23h day)")
    ap.add_argument("--vol", type=float, default=0.20, help="annual gold volatility for simulation")
    ap.add_argument("--lots-per-1k", type=float)
    ap.add_argument("--tp", type=float)
    ap.add_argument("--sl", type=float)
    ap.add_argument("--spread", type=float)
    ap.add_argument("--direction", choices=["sell", "buy", "random"])
    ap.add_argument("--start", type=float)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--chart", default="backtest/result.png")
    a = ap.parse_args()

    s = Strategy(**PRESETS[a.preset])
    for k, v in dict(lots_per_1k=a.lots_per_1k, tp_move=a.tp, sl_move=a.sl, spread=a.spread,
                     direction=a.direction, start_balance=a.start).items():
        if v is not None:
            setattr(s, k, v)

    if a.mode == "monte-carlo":
        o, h, l, rng = simulate_gold_bars(a.accounts, a.bars, annual_vol=a.vol, seed=a.seed)
        title = f"Monte Carlo, preset={a.preset}, {a.bars} bars of simulated gold"
    else:
        if not a.file:
            ap.error("--file is required in csv mode")
        o, h, l, labels = load_csv_days(a.file)
        rng = np.random.default_rng(a.seed)
        title = f"Real data {a.file}, preset={a.preset}, every day = fresh account"

    final, peak, trades, hist = run_strategy(o, h, l, s, rng)
    print(f"strategy: {s}")
    report(final, peak, trades, s, title)
    if a.mode == "csv":
        order = np.argsort(-final)
        print("\nbest days:", ", ".join(f"{labels[i]} ${final[i]:,.0f}" for i in order[:5]))
    plot(hist, final, s, a.chart, title)


if __name__ == "__main__":
    main()
