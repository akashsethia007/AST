from __future__ import annotations

import time
import requests
from pathlib import Path
from datetime import datetime

import pandas as pd
from nselib import capital_market

DT = datetime.today().strftime('%Y%m%d')
DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "nifty500list"

_BATCH_SIZE = 100

_YF_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Accept-Language": "en-US,en;q=0.9",
}


def _fetch_mcap(symbol_ns: str) -> int | None:
    """Fetch market cap for one symbol directly from Yahoo Finance quoteSummary API."""
    url = f"https://query1.finance.yahoo.com/v10/finance/quoteSummary/{symbol_ns}"
    params = {"modules": "summaryDetail"}
    for attempt in range(3):
        try:
            resp = requests.get(url, headers=_YF_HEADERS, params=params, timeout=10)
            if resp.status_code == 429:
                time.sleep(5 * (attempt + 1))
                continue
            if resp.status_code != 200:
                return None
            data = resp.json()
            mcap = (data.get("quoteSummary", {})
                        .get("result", [{}])[0]
                        .get("summaryDetail", {})
                        .get("marketCap", {})
                        .get("raw"))
            return mcap
        except Exception:
            time.sleep(2)
    return None


def _fetch_mcaps_batch(symbols: list[str]) -> list[dict]:
    """Fetch market caps for a batch of .NS symbols."""
    results = []
    for sym in symbols:
        mcap = _fetch_mcap(sym)
        results.append({"Symbol": sym, "Market_Cap": mcap})
        time.sleep(0.15)
    return results


def update500tickers() -> list[str]:
    print("INFO  :: Started updating the list of TOP 500 MCAP companies on NSE")

    eq = capital_market.equity_list()
    eq_symbols = list(eq['SYMBOL'] + '.NS')
    print(f"INFO  :: Total NSE stocks fetched: {len(eq_symbols)}")

    market_caps = []
    total_batches = (len(eq_symbols) + _BATCH_SIZE - 1) // _BATCH_SIZE
    for batch_num, start in enumerate(range(0, len(eq_symbols), _BATCH_SIZE), start=1):
        batch = eq_symbols[start: start + _BATCH_SIZE]
        market_caps.extend(_fetch_mcaps_batch(batch))
        if batch_num % 5 == 0 or batch_num == total_batches:
            pct = round(batch_num * 100 / total_batches, 1)
            print(f"INFO  :: {pct}% of market-cap batches done ({batch_num}/{total_batches})")

    print("INFO  :: 100% done — sorting by market cap, keeping top 600")

    mcap_df = pd.DataFrame(market_caps)
    mcap_df.sort_values('Market_Cap', ascending=False, inplace=True)
    mcap_df = mcap_df.reset_index(drop=True)
    mcap_df['Rank'] = mcap_df.index + 1

    top_df = mcap_df.head(600).copy()
    top_df['Stock_Symbols'] = top_df['Symbol'].str.split('.').str[0]
    top_symbols = top_df['Stock_Symbols'].tolist()

    out_path = DATA_DIR / f"{DT}_stockList.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    top_df[['Stock_Symbols', 'Rank']].to_csv(out_path, index=False)
    print(f"INFO  :: Stock list saved to {out_path}")

    return top_symbols
