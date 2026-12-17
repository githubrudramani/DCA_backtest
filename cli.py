"""
Command-line DCA backtester.

Examples
  python cli.py                                   # tickers.txt, all schedules, fresh prices
  python cli.py --tickers SPY,QQQ,VOO --start 2010-01-01
  python cli.py --days 1-31 --multi "3+23; 1+15" --weekly Mon,Fri --no-biweekly --no-daily
  python cli.py --report "Monthly day 23" --report-start 2000-03-03
  python cli.py --prices-dir prices/ --save-prices prices/  # offline / cached
"""
from __future__ import annotations

import argparse
import os

import pandas as pd

from dca.data import download, load_csv_dir, parse_days, parse_multi, parse_tickers, save_csv_dir
from dca.engine import WEEKDAYS, ScheduleSpec, classic_report, rolling_study, summarize_rolling, trailing_study

DEFAULT_TICKERS = "SPMO,XLK,TQQQ,TECL,USD,QLD,ROM,SPXL,SPY"


def _weekdays(text: str) -> list[str]:
    if text.lower() in ("all", "*"):
        return list(WEEKDAYS)
    out = [w.strip().capitalize()[:3] for w in text.split(",") if w.strip()]
    return [w for w in out if w in WEEKDAYS]


def main(argv=None):
    ap = argparse.ArgumentParser(description="DCA timing backtest: best day, frequency and ticker ranking.")
    ap.add_argument("--tickers", default=None, help="comma-separated Yahoo tickers (default: tickers.txt)")
    ap.add_argument("--start", default="2000-01-01", help="first date of price history")
    ap.add_argument("--end", default=None, help="last date (default: latest close)")
    ap.add_argument("--monthly", type=float, default=100.0, help="$ per month (all schedules get the same yearly total)")
    ap.add_argument("--days", default="1-31", help="monthly days to test, e.g. 1-31 or 3,23 or 1-5,20-25")
    ap.add_argument("--no-last-day", action="store_true", help="skip the last-trading-day-of-month schedule")
    ap.add_argument("--multi", default="1+15; 3+23", help='split-month schedules, e.g. "3+23; 1+15"')
    ap.add_argument("--weekly", default="all", help="weekdays for weekly buys, e.g. Mon,Fri or all or none")
    ap.add_argument("--biweekly", default="all", help="weekdays for every-2-weeks buys")
    ap.add_argument("--no-biweekly", action="store_true")
    ap.add_argument("--no-daily", action="store_true")
    ap.add_argument("--trailing", default="2,3,5,10,full", help="trailing windows in years, plus 'full'")
    ap.add_argument("--rolling", default="2,3,5,10", help="rolling window lengths in years ('' to skip)")
    ap.add_argument("--step", type=int, default=14, help="days between rolling window starts")
    ap.add_argument("--your-day", type=int, default=3, help="your current monthly day, for the ticker ranking")
    ap.add_argument("--report", default=None, help='print a classic table for one schedule, e.g. "Monthly day 03"')
    ap.add_argument("--report-start", default=None, help="start date for --report (default --start)")
    ap.add_argument("--prices-dir", default=None, help="read <dir>/<TICKER>.csv instead of downloading")
    ap.add_argument("--save-prices", default=None, help="save downloaded prices to this folder")
    ap.add_argument("--out", default="results", help="folder for result CSVs")
    a = ap.parse_args(argv)

    if a.tickers is None:
        tf = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tickers.txt")
        a.tickers = (",".join(l.split("#", 1)[0] for l in open(tf)) if os.path.exists(tf) else DEFAULT_TICKERS)
    tickers = parse_tickers(a.tickers)
    if a.prices_dir:
        prices, failed = load_csv_dir(a.prices_dir, tickers, a.start, a.end)
    else:
        print(f"Downloading {len(tickers)} tickers from Yahoo Finance ...")
        prices, failed = download(tickers, a.start, a.end)
        if a.save_prices:
            save_csv_dir(prices, a.save_prices)
    if failed:
        print("  no data for:", ", ".join(failed))
    if not prices:
        raise SystemExit("No price data.")
    for t, s in prices.items():
        print(f"  {t:<6} {s.index[0].date()} → {s.index[-1].date()}  ({len(s)} days)")

    spec = ScheduleSpec(
        annual_budget=a.monthly * 12,
        monthly_days=parse_days(a.days),
        monthly_last=not a.no_last_day,
        multi_days=parse_multi(a.multi),
        weekly=[] if a.weekly.lower() == "none" else _weekdays(a.weekly),
        biweekly=[] if (a.no_biweekly or a.biweekly.lower() == "none") else _weekdays(a.biweekly),
        daily=not a.no_daily,
    )
    your = f"Monthly day {a.your_day:02d}"
    if a.your_day not in spec.monthly_days:
        spec.monthly_days = sorted(spec.monthly_days + [a.your_day])
    os.makedirs(a.out, exist_ok=True)
    pd.set_option("display.width", 200)

    # trailing windows
    wins = []
    for w in a.trailing.split(","):
        w = w.strip().lower()
        if w == "full":
            wins.append(("Full", None))
        elif w:
            wins.append((f"{float(w):g}y", None))
    tr = trailing_study(prices, spec, wins, end=a.end)
    tr.to_csv(os.path.join(a.out, "trailing_all.csv"), index=False)
    yr = tr[tr.schedule == your].copy()
    best = tr.loc[tr.groupby(["ticker", "window"])["irr"].idxmax(), ["ticker", "window", "schedule"]]
    yr = yr.merge(best.rename(columns={"schedule": "best_schedule_irr"}), on=["ticker", "window"])
    print(f"\n=== Ticker ranking by ROI — {your}, ${a.monthly:g}/month ===")
    for w, _ in wins:
        sub = yr[yr.window == w].sort_values("roi", ascending=False)
        if sub.empty:
            continue
        sub.insert(0, "rank", range(1, len(sub) + 1))
        print(f"\n-- {w}: {sub.start.min()} → {sub.end.max()}")
        print(sub[["rank", "ticker", "buys", "spent", "value", "roi", "irr", "worst_underwater", "best_schedule_irr"]]
              .round(1).to_string(index=False))

    # rolling windows
    years = [float(x) for x in a.rolling.split(",") if x.strip()]
    if years:
        print(f"\nRolling windows {a.rolling} years, a new start every {a.step} days ...")
        ro = rolling_study(prices, spec, years, a.step, end=a.end)
        summ = summarize_rolling(ro, your)
        for k, v in summ.items():
            v.to_csv(os.path.join(a.out, f"rolling_{k}.csv"), index=False)
        if "days" in summ:
            d = summ["days"].pivot(index="day", columns="window", values="irr_edge")
            d = d[sorted(d.columns, key=lambda c: float(c[:-1]))]
            print("\n=== Monthly day: extra annual return vs the average schedule (pp/yr) ===")
            print(d.round(3).to_string())
            print("\nBest day per window:", {w: int(d[w].idxmax()) for w in d.columns},
                  " worst:", {w: int(d[w].idxmin()) for w in d.columns})
        f = summ["frequency"].pivot(index="group", columns="window", values="irr_edge")
        print("\n=== Frequency: extra annual return vs the average schedule (pp/yr) ===")
        print(f.round(3).to_string())
        if "tickers" in summ:
            print(f"\n=== Ticker ranking across all start dates ({your}) ===")
            for w in sorted(summ["tickers"].window.unique(), key=lambda c: float(c[:-1])):
                print(f"\n-- {w}")
                print(summ["tickers"][summ["tickers"].window == w]
                      [["rank", "ticker", "median_roi", "median_irr", "worst_roi", "pct_windows_losing", "windows"]]
                      .round(1).to_string(index=False))

    if a.report:
        sm, hist, ann = classic_report(prices, a.report, spec, a.report_start or a.start, a.end)
        print(f"\n=== {a.report} | ${a.monthly:g}/month | {a.report_start or a.start} → {a.end or 'latest'} ===")
        print(sm.round(1).to_string())
        print(f"\n  Total invested ${sm['Invested'].sum():,.0f}   value ${sm['Value now'].sum():,.0f}")
        print("\nAnnual ROI % (end-of-year value vs money invested so far)")
        print(ann.round(1).to_string())
        sm.to_csv(os.path.join(a.out, "report.csv"))
        ann.to_csv(os.path.join(a.out, "report_annual_roi.csv"))
    print(f"\nCSV files written to {os.path.abspath(a.out)}")


if __name__ == "__main__":
    main()
