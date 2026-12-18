from __future__ import annotations

import sys
from pathlib import Path

# Ensure the project root (parent of Code/) is on sys.path so `utils` is importable
# C:\Users\User\PycharmProjects\AST\.venv\Scripts\python.exe C:\Users\User\PycharmProjects\AST\Code\start_here.py
# regardless of which directory the script is launched from.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import logging
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import pandas as pd

from utils.genBuyOrders import gen_buy_orders
from utils.gen_st_signal import generate_st_signal
from utils.get500tickers import update500tickers
from utils.getHistData import getHistDataBatch, BATCH_SIZE
from utils.set_date import set_dates
from utils.st_calculator import st_value
from utils.updateHoldings import update_holdings
from utils.writeFiles import writeFiles
from utils.writeSTFiles import writeSTFiles

# ---------------------------------------------------------------------------
# Silence noisy third-party loggers
# ---------------------------------------------------------------------------
for _name in ('yfinance', 'peewee'):
    _l = logging.getLogger(_name)
    _l.disabled = True
    _l.propagate = False

# ---------------------------------------------------------------------------
# Paths — anchored to repo root, independent of working directory
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parents[1]
DT   = datetime.today().strftime('%Y%m%d')

PATH_500_LIST      = ROOT / "data" / "nifty500list" / f"{DT}_stockList.csv"
PATH_RUN_LOG       = ROOT / "data" / "start"        / f"{DT}_run_log.csv"
PATH_IND_SIGNALS   = ROOT / "data" / "indicator_signals" / f"{DT}_indicator_signals.csv"

# How many threads to use for batch processing.
# Each thread fetches a batch of BATCH_SIZE tickers in one HTTP call.
_WORKERS = 50


# ---------------------------------------------------------------------------
# Per-batch worker
# ---------------------------------------------------------------------------
def _process_batch(batch: list[str], hist_date: str) -> list[dict]:
    hist_map = getHistDataBatch(batch, hist_date)
    results = []

    for ticker in batch:
        df = hist_map.get(ticker)
        if df is None or len(df) < 200:
            continue
        try:
            close = df['Close']

            # Compute rolling series once — reuse for both last and second-to-last
            rolling_10  = close.rolling(10).mean()
            rolling_200 = close.rolling(200).mean()

            close_price      = round(float(close.iloc[-1]), 2)
            dma_10           = round(float(rolling_10.iloc[-1]), 2)
            dma_200          = round(float(rolling_200.iloc[-1]), 2)

            try:
                st73_signal, st73_val = generate_st_signal(
                    st_value(df, length=7, multiplier=3), ticker)
            except Exception:
                st73_signal, st73_val = -1, -1

            try:
                st72_signal, st72_val = generate_st_signal(
                    st_value(df, length=7, multiplier=2), ticker)
            except Exception:
                st72_signal, st72_val = -1, -1

            above_200 = int(close_price > dma_200)
            all_signals = int(
                st73_signal == 1 and
                st72_signal == 1 and
                above_200   == 1
            )
            results.append({
                "ticker":          ticker,
                "close_price":     close_price,
                "DMA_10":          dma_10,
                "DMA_200":         dma_200,
                "st73_signal":     st73_signal,
                "st73_value":      st73_val,
                "st73_above_200":  int(st73_signal == 1 and above_200),
                "st72_signal":     st72_signal,
                "st72_value":      st72_val,
                "st72_above_200":  int(st72_signal == 1 and above_200),
                "all_signals":     all_signals,
                "date":            DT,
            })
        except Exception as e:
            print(f"ERROR :: Indicator calculation failed for {ticker}: {e}")

    return results


# ---------------------------------------------------------------------------
# Run log helper — appends a row instead of overwriting
# ---------------------------------------------------------------------------
def _append_run_log(path: str, line: str):
    import os
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'a') as f:
        f.write(line + '\n')


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    print(f"INFO  :: Execution started at {datetime.now()}")
    writeFiles(str(PATH_RUN_LOG), f"start,{datetime.now()}")

    _today, hist_date = set_dates(400)

    # --- Load or build the stock universe ---
    if PATH_500_LIST.is_file():
        print(f"INFO  :: Stock list already compiled for {DT}")
        stock_df = pd.read_csv(PATH_500_LIST)
        ticker_list = stock_df['Stock_Symbols'].tolist()
    else:
        print(f"INFO  :: Building stock list for {DT}")
        update500tickers()
        stock_df = pd.read_csv(PATH_500_LIST)
        ticker_list = stock_df['Stock_Symbols'].tolist()

    # Build rank → cap_category lookup
    def _cap_category(rank) -> str:
        try:
            r = int(rank)
        except (TypeError, ValueError):
            return '0'
        if r <= 100:   return 'L'
        if r <= 250:   return 'M'
        if r <= 500:   return 'S'
        if r <= 600:   return 'Z'
        return '0'

    if 'Rank' in stock_df.columns:
        rank_map = dict(zip(stock_df['Stock_Symbols'], stock_df['Rank']))
    else:
        rank_map = {}

    print(f"INFO  :: {len(ticker_list)} tickers loaded at {datetime.now()}")

    # --- Split tickers into batches ---
    batches = [ticker_list[i: i + BATCH_SIZE]
               for i in range(0, len(ticker_list), BATCH_SIZE)]
    total_tickers = len(ticker_list)
    print(f"INFO  :: Starting indicator calculations — "
          f"{len(batches)} batches × {BATCH_SIZE} tickers, {_WORKERS} workers — "
          f"at {datetime.now()}")

    # --- Parallel batch processing ---
    indicator_signals: list[dict] = []
    completed_tickers = 0

    with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
        future_to_batch = {
            pool.submit(_process_batch, batch, hist_date): batch
            for batch in batches
        }
        for future in as_completed(future_to_batch):
            batch_results = future.result()
            indicator_signals.extend(batch_results)
            completed_tickers += len(future_to_batch[future])
            if completed_tickers % 150 == 0 or completed_tickers >= total_tickers:
                pct = round(completed_tickers * 100 / total_tickers, 1)
                print(f"INFO  :: {pct}% done ({completed_tickers}/{total_tickers})")

    print(f"INFO  :: Calculations done at {datetime.now()} "
          f"— {len(indicator_signals)}/{total_tickers} successful")

    # --- Stamp cap_category onto each result ---
    for s in indicator_signals:
        s['cap_category'] = _cap_category(rank_map.get(s['ticker']))

    # --- Summary log ---
    st73         = [s['ticker'] for s in indicator_signals if s['st73_signal']    == 1]
    st73_above   = [s['ticker'] for s in indicator_signals if s['st73_above_200'] == 1]
    st72         = [s['ticker'] for s in indicator_signals if s['st72_signal']    == 1]
    st72_above   = [s['ticker'] for s in indicator_signals if s['st72_above_200'] == 1]
    all_sigs     = [s['ticker'] for s in indicator_signals if s['all_signals']    == 1]

    print(f"INFO  :: ST73 stocks          : {st73}")
    print(f"INFO  :: ST73 + above 200 DMA : {st73_above}")
    print(f"INFO  :: ST72 stocks          : {st72}")
    print(f"INFO  :: ST72 + above 200 DMA : {st72_above}")
    print(f"INFO  :: ALL signals active   : {all_sigs}")

    # --- Persist only stocks with at least one signal active ---
    signals_to_write = [
        s for s in indicator_signals
        if s['st73_signal'] == 1 or s['st72_signal'] == 1
    ]
    try:
        writeSTFiles(str(PATH_IND_SIGNALS), signals_to_write)
        print(f"INFO  :: Wrote {len(signals_to_write)} rows (any flag=1) → {PATH_IND_SIGNALS}")
    except Exception as e:
        print(f"ERROR :: Could not write indicator signals: {e}")

    # --- Update master holdings sheet ---
    all_st_signals = [s for s in indicator_signals if s['st73_signal'] == 1 or s['st72_signal'] == 1]
    try:
        update_holdings(all_st_signals, DT)
    except Exception as e:
        print(f"ERROR :: Could not update holdings: {e}")

    # --- Buy orders for any ST signal ---
    st73_stocks = [s for s in indicator_signals if s['st73_signal'] == 1]
    st72_stocks = [s for s in indicator_signals if s['st72_signal'] == 1]

    if st73_stocks:
        print("INFO  :: Generating buy orders for ST73")
        gen_buy_orders(st73_stocks)
    else:
        print("INFO  :: No ST73 signals today")

    if st72_stocks:
        print("INFO  :: Generating buy orders for ST72")
        gen_buy_orders(st72_stocks)
    else:
        print("INFO  :: No ST72 signals today")

    _append_run_log(str(PATH_RUN_LOG), f"finish,{datetime.now()}")
    print(f"INFO  :: Execution finished at {datetime.now()}")


# ---------------------------------------------------------------------------
# Git helper
# ---------------------------------------------------------------------------
def git_activity():
    print("INFO  :: Pushing changes to git")
    subprocess.run(["git", "add", "."],                              cwd=str(ROOT), check=False)
    subprocess.run(["git", "commit", "-m", f"Data update {DT}"],     cwd=str(ROOT), check=False)
    subprocess.run(["git", "push"],                                  cwd=str(ROOT), check=False)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    if PATH_RUN_LOG.is_file() and "finish" in PATH_RUN_LOG.read_text():
        print(f"INFO  :: Already completed execution for {DT}")
    else:
        main()
        git_activity()
print("All Done")