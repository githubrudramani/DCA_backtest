"""Price loading: fresh from Yahoo Finance (yfinance), or from local CSV files."""
from __future__ import annotations

import os

import pandas as pd


def _clean(s: pd.Series) -> pd.Series:
    s = s.dropna().astype(float)
    idx = pd.DatetimeIndex(s.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    s.index = idx.normalize()
    s = s[~s.index.duplicated(keep="last")].sort_index()
    return s[s > 0]


def download(tickers: list[str], start="2000-01-01", end=None) -> tuple[dict[str, pd.Series], list[str]]:
    """Daily closes adjusted for dividends and splits, up to the latest available bar.
    Returns ({ticker: Series}, [tickers that failed])."""
    import time

    import yfinance as yf

    prices: dict[str, pd.Series] = {}
    # 1) one batched request for everything (gentler on Yahoo's rate limits)
    for attempt in range(2):
        try:
            df = yf.download(tickers, start=start, end=end, interval="1d", auto_adjust=True,
                             group_by="ticker", progress=False, threads=False)
            if df is not None and not df.empty:
                for t in tickers:
                    try:
                        col = df[t]["Close"] if isinstance(df.columns, pd.MultiIndex) else df["Close"]
                        s = _clean(col)
                        if len(s):
                            prices[t] = s
                    except KeyError:
                        pass
            break
        except Exception:
            time.sleep(2 * (attempt + 1))
    # 2) per-ticker retry for anything missing
    failed = []
    for t in [t for t in tickers if t not in prices]:
        for attempt in range(3):
            try:
                df = yf.Ticker(t).history(start=start, end=end, interval="1d", auto_adjust=True)
                if df is not None and not df.empty and "Close" in df:
                    prices[t] = _clean(df["Close"])
                break
            except Exception:  # network error / rate limit
                time.sleep(2 * (attempt + 1))
        if t not in prices:
            failed.append(t)
    return {t: prices[t] for t in tickers if t in prices}, failed


def load_csv_dir(folder: str, tickers: list[str] | None = None, start=None, end=None) -> tuple[dict[str, pd.Series], list[str]]:
    """Read <folder>/<TICKER>.csv files with columns Date, Close."""
    prices, failed = {}, []
    names = tickers or sorted(f[:-4] for f in os.listdir(folder) if f.lower().endswith(".csv"))
    for t in names:
        p = os.path.join(folder, f"{t}.csv")
        if not os.path.exists(p):
            failed.append(t)
            continue
        df = pd.read_csv(p, parse_dates=["Date"])
        s = _clean(df.set_index("Date")["Close"])
        if start is not None:
            s = s[s.index >= pd.Timestamp(start)]
        if end is not None:
            s = s[s.index <= pd.Timestamp(end)]
        prices[t] = s
    return prices, failed


def save_csv_dir(prices: dict[str, pd.Series], folder: str) -> None:
    os.makedirs(folder, exist_ok=True)
    for t, s in prices.items():
        s.rename("Close").to_csv(os.path.join(folder, f"{t}.csv"), index_label="Date")


def parse_tickers(text: str) -> list[str]:
    seen, out = set(), []
    for tok in text.replace(";", ",").replace("\n", ",").replace(" ", ",").split(","):
        t = tok.strip().upper()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def parse_days(text: str) -> list[int]:
    """'1-31' or '3,23' or '1-5, 20-25' -> sorted list of days 1..31."""
    days = set()
    for part in str(text).replace(" ", "").split(","):
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            days.update(range(int(a), int(b) + 1))
        else:
            days.add(int(part))
    return sorted(d for d in days if 1 <= d <= 31)


def parse_multi(text: str) -> list[tuple[int, ...]]:
    """'3+23; 1+15' -> [(3, 23), (1, 15)]"""
    out = []
    for grp in str(text).replace(",", ";").split(";"):
        grp = grp.strip()
        if not grp:
            continue
        days = tuple(sorted({int(x) for x in grp.split("+") if x.strip()}))
        if len(days) >= 2 and all(1 <= d <= 31 for d in days):
            out.append(days)
    return out
