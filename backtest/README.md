# Gold "robot" backtester

This tests the strategy from the "Power of robot" reels, which claim $13 turned into $107,151 in about an hour.

## What the bot in the video does (read from the screenshots)

| Time  | Balance  | Lots open    |
|-------|----------|--------------|
| 9:51  | $13      | –            |
| 10:20 | $474     | 7 × 0.07     |
| 10:38 | $1,107   | 7 × 1.00     |
| 10:44 | $16,800  | 6 × 5.00 (−$2,666 open, margin level 157%) |
| 10:56 | $70,346  | 6 × 25.00    |
| 10:57 | $107,151 | –            |

- It always **sells** gold.
- It holds about **2 lots per $1,000 of equity**, so a $1 move in gold changes the account by about 20%.
- It has **no stop-loss**, uses "unlimited" leverage, takes a small profit and re-enters right away.
- A move of about **$5 against it wipes out the whole account**. Gold often moves that much in a few minutes.

## Results (simulated gold, about 20% annual volatility, one 23-hour day per account)

| Scenario | Accounts | Reached $100k | Blown up |
|---|---|---|---|
| Video settings, $0.20 spread | 200,000 | **0** | 100% |
| Video settings, **zero spread** (no broker offers this) | 200,000 | 2 (1 in 100,000) | 100% |
| Half the lot size | 200,000 | 0 | 100% |
| Calm gold (12% vol), small take-profit | 200,000 | 0 | 100% |
| Random buy/sell direction | 200,000 | 0 | 100% |
| "Safe": 1% risk + stop-loss, $1,000 start, 10 days | 3,000 | 0 | 0%, but **lost about 10% on average** to spread |

Conclusion: the reel shows one lucky survivor, a demo account, or both. The strategy has no edge. Big
lot sizes make you go broke fast, small ones make you go broke slowly through the spread.

## Step by step: run it yourself

1. Install Python 3.10+ from python.org (tick "Add to PATH").
2. Open a terminal in this repo folder and run:
   ```
   pip install numpy pandas matplotlib
   python backtest/gold_bot_backtest.py monte-carlo
   ```
   It prints the stats and saves `backtest/result.png`.
3. Try other settings:
   ```
   python backtest/gold_bot_backtest.py monte-carlo --lots-per-1k 0.5 --tp 2
   python backtest/gold_bot_backtest.py monte-carlo --preset safe --accounts 3000 --bars 2760
   ```
   Options: `--lots-per-1k`, `--tp`, `--sl`, `--spread`, `--direction sell|buy|random`,
   `--start`, `--accounts`, `--bars`, `--vol`.

## Step by step: test on real gold prices (free, no deposit needed)

1. Install **MetaTrader 5** on a PC and open a **demo** account with any broker. It's free and uses fake money.
2. In MT5, press `Ctrl+U` (Symbols), find `XAUUSD`, open the **Bars** tab and choose the M5 timeframe
   and a date range (for example the last 6 months). Click **Request**, then **Export Bars**, and save as `XAUUSD_M5.csv`.
3. Run:
   ```
   python backtest/gold_bot_backtest.py csv --file XAUUSD_M5.csv
   ```
   Each trading day in the file is treated as a fresh $13 account. You'll see how many days survive.

## Before putting real money anywhere

- Only use money you can afford to lose completely.
- Run any bot on a **demo** account for at least 2–3 months first.
- Don't send money to anyone who says they will "manage" your account or sells a "guaranteed" bot.
- In India, RBI says trading forex or gold CFDs on offshore platforms isn't permitted under FEMA.
  Check RBI's Alert List before using any broker.

---

# Zow ScalPro AI V1.3 backtest (`zow_backtest.py`)

This is a line-by-line Python port of the TradingView indicator: same EMA 10/20/50, RSI/ADX/ATR(8),
filtered cross plus continuation signals, SL = 1.91×ATR, TP1/TP2/TP3 = 1.0R/1.8R/2.8R, and SL checked first
when a bar touches both SL and a TP. It also tests the "all EMAs stacked in one direction" entry (`ema_stack`).

Real accounting: $100 start, 1% risk per trade, the position split into thirds (one closed at each TP),
spread charged on every trade, and an open trade closed when the opposite signal arrives.

## Results

| Data | Signals | Dashboard would show | Real $100 account | Max drawdown |
|---|---|---|---|---|
| Nifty 5m, 3 yrs (real), 1 pt cost | zow | **+53,404 pips** | **$153** | 43% |
| Nifty 5m, 3 yrs (real), 1 pt cost | ema_stack | +26,903 pips | **$95** | 35% |
| BankNifty 5m, 3 yrs (real), 3 pt cost | zow | **+136,659 pips** | **$43** | 61% |
| BankNifty 5m, 3 yrs (real), 3 pt cost | ema_stack | +81,723 pips | $113 | 40% |
| Gold 1m, simulated random, 12 months | zow | **+20,088 pips/month** | **≈$1** each month | ~99% |

- **The dashboard always shows big positive pips, even on pure random data.** It gives credit for every
  TP level as if the full position were still open. It counts nothing when a trade is reversed (about 1 in 4
  trades). It ignores spread. Those "Day Win" numbers aren't money.
- Real edge: TP1 is reached about 47% of the time, and profit factor is 0.94–1.05. That's a coin flip.
- **The EMA-stack entry didn't help.** It scored better than zow on BankNifty and worse on Nifty, and both
  were near zero overall.
- **Gold with $100:** the smallest lot (0.01) already risks 2–3% per trade, and 0.01 can't be split into three,
  so everything closes at TP1. The $0.20 spread costs about 0.08R per trade, roughly 20 times a day on the 1-minute chart.

## Run it

```
python backtest/zow_backtest.py --file nifty50_5m.csv --cost 1.0
python backtest/zow_backtest.py --file nifty50_5m.csv --cost 1.0 --breakeven --risk 0.02
python backtest/zow_backtest.py --file XAUUSD_M1.csv --gold          # real gold export
python backtest/zow_backtest.py --sim-gold 12
```

To get real gold data: in TradingView, open the chart, then use the menu next to the layout name and choose
**Export chart data**. Or in MT5 press Ctrl+U, then Bars, XAUUSD, M1, and click Export. Then run it with `--gold`.

## NQ (Nasdaq futures) results, real 1-minute data

Five NinjaTrader contract files: Mar/Jun/Sep 2025 and Sep/Dec 2026. Each contract runs in order, carrying the
balance forward. $100 start, 1% risk, 0.5 pt round-trip cost unless noted.

| Timeframe | Signals | Dashboard would show | Real $100 account | Max drawdown | Profit factor |
|---|---|---|---|---|---|
| 1m (indicator default) | zow | **+170,389 pips** | **$0.06** | 99.9% | 0.91 |
| 1m | ema_stack | +85,203 pips | **$1.68** | 98.5% | 0.93 |
| 1m, **zero cost** | zow | | $10.71 | 96.7% | 0.98 |
| 5m | zow | | $85.52 | 38% | 1.00 |
| 5m | ema_stack | | **$164.56** | 24% | 1.07 |
| 15m | zow / ema_stack | | $70 / $66 | 41% / 47% | 0.94 / 0.88 |
| 5m + breakeven after TP1 | zow / ema_stack | | $70 / $97 | 46% / 37% | 0.99 / 1.01 |
| 5m, **real MNQ contracts** (min 1 lot, $2/pt) | zow | | **$100 → $8** (trade 1 risks ~66%) | 92% | |
| 5m, real MNQ contracts, $2,000 start | zow | | **$2,000 → $0.57** | 100% | 0.65 |

- On the 1-minute chart, which is the timeframe the indicator was shown on, the signals lose **even with zero cost**.
- The only positive result, ema_stack on 5m, isn't statistically meaningful: t-stat 1.26 over 1,649 trades
  (you'd want 2+), and it's the best of about 10 variants tried. Most of the gain came from 2 of the 5 contracts.
- With $100 you can't trade NQ or MNQ safely at all. One MNQ contract with a 1.91×ATR stop risks $50–120.

Run it (files in contract order):
```
python backtest/zow_backtest.py --file NQ_03-25.Last.txt NQ_06-25.Last.txt NQ_09-25.Last.txt NQ_09-26.Last.txt NQ_12-26.Last.txt --cost 0.5
# add: --resample 5min | --breakeven | --contract 2 --min-lot 1 --cost 0.9 (real MNQ)
```

### Same NQ test with $1,000

| Setup | Result | Actual risk per trade |
|---|---|---|
| 5m, ema_stack, fractional size (like a NAS100 CFD with small lots) | **$1,000 → $1,646** (+64.6%, worst drop 24%) | 1% |
| 5m, zow, fractional size | $1,000 → $855 (−14.5%) | 1% |
| 5m, real MNQ (1 contract minimum), zow / ema_stack | **$1,000 → $0.91 / $14.77**, wiped out in the first contract (about 65 trades) | 11–16% |
| 1m, real MNQ, zow / ema_stack | **$1,000 → $5.48 / $1.61** | 4–6% |

With fractional sizing, the percentages are identical to the $100 test. With real MNQ, $1,000 is still too small:
one contract with a 1.91×ATR stop risks $40–160, and a single contract can't be split for TP2/TP3.
