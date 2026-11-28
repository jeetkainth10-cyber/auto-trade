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
