from __future__ import annotations

import time
import requests
import pandas as pd

BATCH_SIZE = 50

_YF_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Accept-Language": "en-US,en;q=0.9",
}


def _fetch_one(ticker_ns: str, start: str) -> pd.DataFrame | None:
    """Fetch OHLCV for one .NS ticker directly from Yahoo Finance chart API."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker_ns}"
    params = {"period1": _to_epoch(start), "period2": _to_epoch(None), "interval": "1d", "includeAdjustedClose": "true"}
    for attempt in range(3):
        try:
            resp = requests.get(url, headers=_YF_HEADERS, params=params, timeout=15)
            if resp.status_code == 429:
                time.sleep(5 * (attempt + 1))
                continue
            if resp.status_code != 200:
                return None
            data = resp.json()
            result = data["chart"]["result"]
            if not result:
                return None
            r        = result[0]
            ts       = r["timestamp"]
            q        = r["indicators"]["quote"][0]
            adjclose = r["indicators"].get("adjclose", [{}])[0].get("adjclose", q["close"])
            df = pd.DataFrame({
                "Open":   q["open"],
                "High":   q["high"],
                "Low":    q["low"],
                "Close":  adjclose,
                "Volume": q["volume"],
            }, index=pd.to_datetime(ts, unit="s", utc=True).tz_convert("Asia/Kolkata"))
            df.index.name = "Date"
            df = df.dropna(subset=["Close"])
            return df if not df.empty else None
        except Exception:
            time.sleep(2)
    return None


def _to_epoch(date_str: str | None) -> int:
    """Convert YYYY-MM-DD string (or None for today) to Unix epoch int."""
    import datetime
    if date_str is None:
        d = datetime.date.today()
    else:
        d = datetime.date.fromisoformat(date_str)
    return int(time.mktime(d.timetuple()))


def getHistDatanow(ticker: str, hist_date: str) -> pd.DataFrame | bool:
    """Fetch OHLCV history for a single NSE ticker."""
    df = _fetch_one(f"{ticker}.NS", hist_date)
    return df if df is not None else False


def getHistDataBatch(tickers: list[str], hist_date: str) -> dict[str, pd.DataFrame]:
    """Fetch OHLCV history for a batch of NSE tickers.

    Returns a dict mapping bare ticker symbol → DataFrame.
    """
    result: dict[str, pd.DataFrame] = {}
    for ticker in tickers:
        df = _fetch_one(f"{ticker}.NS", hist_date)
        if df is not None:
            result[ticker] = df
        time.sleep(0.15)
    return result
