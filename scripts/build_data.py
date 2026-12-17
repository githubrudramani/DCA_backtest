"""
Download prices once and write the website's data files.

    python scripts/build_data.py                 # tickers from tickers.txt
    python scripts/build_data.py --offline DIR   # use <DIR>/<TICKER>.csv instead of downloading

Writes site/data/<TICKER>.json and site/data/manifest.json.
The last good download of each ticker is kept in prices_cache/ (restored by the GitHub workflow), so a
temporary Yahoo failure keeps yesterday's prices instead of dropping the ticker.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from dca.data import download, load_csv_dir, save_csv_dir  # noqa: E402

START = "1990-01-01"


def read_tickers(path: str) -> list[str]:
    out = []
    for line in open(path):
        line = line.split("#", 1)[0].strip().upper()
        for t in line.replace(",", " ").split():
            if t and t not in out:
                out.append(t)
    return out


def encode(ticker: str, s: pd.Series) -> dict:
    days = (s.index.values.astype("datetime64[D]").astype(np.int64)).tolist()
    deltas = [days[0]] + [b - a for a, b in zip(days[:-1], days[1:])]
    closes = [float(f"{v:.6g}") for v in s.values]
    return {"ticker": ticker, "d": deltas, "c": closes}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tickers", default=os.path.join(ROOT, "tickers.txt"))
    ap.add_argument("--out", default=os.path.join(ROOT, "site", "data"))
    ap.add_argument("--cache", default=os.path.join(ROOT, "prices_cache"))
    ap.add_argument("--offline", default=None, help="folder of <TICKER>.csv to use instead of downloading")
    a = ap.parse_args(argv)

    tickers = read_tickers(a.tickers)
    if not tickers:
        sys.exit("tickers.txt is empty")
    if a.offline:
        prices, failed = load_csv_dir(a.offline, tickers)
    else:
        print(f"Downloading {len(tickers)} tickers (one batched request) ...")
        prices, failed = download(tickers, START)
        if prices:
            save_csv_dir(prices, a.cache)
    stale = []
    if failed and os.path.isdir(a.cache):  # fall back to the last good copy
        old, still = load_csv_dir(a.cache, failed)
        prices.update(old)
        stale = list(old)
        failed = still
    prices = {t: prices[t] for t in tickers if t in prices and len(prices[t]) > 30}

    os.makedirs(a.out, exist_ok=True)
    for f in os.listdir(a.out):
        if f.endswith(".json"):
            os.remove(os.path.join(a.out, f))
    info = []
    for t, s in prices.items():
        with open(os.path.join(a.out, f"{t}.json"), "w") as fh:
            json.dump(encode(t, s), fh, separators=(",", ":"))
        info.append({"ticker": t, "first": s.index[0].date().isoformat(), "last": s.index[-1].date().isoformat(),
                     "days": len(s), "stale": t in stale})
        print(f"  {t:<8} {info[-1]['first']} → {info[-1]['last']}  {len(s)} days{'  (cached copy)' if t in stale else ''}")
    manifest = {"updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
                "tickers": info, "failed": [t for t in tickers if t not in prices]}
    with open(os.path.join(a.out, "manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=1)
    if manifest["failed"]:
        print("No data for:", ", ".join(manifest["failed"]))
    if not prices:
        sys.exit("No price data at all")


if __name__ == "__main__":
    main()
