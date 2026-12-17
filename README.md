# DCA Backtester

**Website: https://githubrudramani.github.io/DCA_backtest/**

Find the best **day of the month**, **weekday** and **frequency** for dollar-cost averaging, and rank tickers by ROI,
over any time windows. Everything runs in your browser; change any option and press **Run backtest**.

## How it updates

A GitHub Actions workflow ([`.github/workflows/deploy.yml`](.github/workflows/deploy.yml)) runs **once a day on
weekdays after the US market close**. It downloads the latest daily prices from Yahoo Finance in a single request,
runs the tests and republishes the site. One download a day keeps well clear of Yahoo's rate limits. If Yahoo fails
for a ticker, the site keeps that ticker's last good prices and shows a ⚠ next to it.

It also rebuilds whenever you push a change, and you can run it any time from the **Actions** tab → **Update prices
and deploy site** → **Run workflow**.

## Add or remove tickers

Edit [`tickers.txt`](tickers.txt) on GitHub (pencil icon), one Yahoo symbol per line (`QQQ`, `VOO`, `BTC-USD` …), and
commit. The site rebuilds with the new list in a few minutes.

## One-time setup

1. **Settings → Pages**: under "Build and deployment", set **Source** to **GitHub Actions**.
2. **Actions** tab: open **Update prices and deploy site** and click **Run workflow** (or re-run the first run, which
   fails if it started before Pages was turned on).

## What you can choose on the site

| | |
|---|---|
| **Tickers** | Any of the tickers in `tickers.txt` |
| **Amount** | $ per month, and your current day of the month |
| **Monthly days** | Any of days 1–31 (`1-31`, `3,23`, `1-5,20-25`). A day missing from a month uses its last trading day |
| **Split-month** | e.g. `3+23; 1+15`: the monthly amount split across several days |
| **Weekly / every 2 weeks** | Any weekdays. Every-2-weeks is tested on both alternating weeks |
| **Daily** | Every trading day |
| **Trailing periods** | Last 1, 2, 3, 5, 7, 10, 15, 20 years, the full history, or from any date |
| **Rolling windows** | e.g. every 2, 3, 5 and 10-year window, a new one starting every N days |

Every schedule invests the **same amount per year**, so frequencies compare fairly.

**Results:** best and worst day, where your day ranks, and the best schedule overall; a day-of-month chart and
per-ticker heatmap; every schedule ranked; frequency and weekday comparisons; ticker ranking by ROI for any schedule
and period, with median and worst outcomes across all start dates; a classic report (buys, invested, value, profit,
ROI, annual return, average cost, worst underwater, annual ROI table, portfolio chart); the "ROI vs IRR" view; and
CSV downloads. Settings are remembered in your browser.

## Why rolling windows and IRR

- **ROI ignores how long each dollar was invested.** A buy on the 3rd sits in the market about 3 weeks longer each
  month than a buy on the 23rd, so in a rising market early-month days win on ROI even with no timing skill.
  **Annual return (IRR)** accounts for when each buy happened, so it is the fair way to compare days and frequencies.
- **One window depends on its start and end date.** A single lucky buy near a crash bottom (e.g. March 2009) can
  decide the result. Rolling windows start every N days across the whole history, so that luck averages out.
- **Edge vs average** = a schedule's annual return minus the average of all schedules tested on the same ticker and
  window. This removes the market's own ups and downs from the comparison.

## Command line (optional)

The same engine in Python, for your own computer:

```bash
pip install -r requirements.txt
python cli.py                                        # tickers.txt defaults, all schedules, latest prices
python cli.py --tickers SPY,QQQ,VOO --start 2010-01-01
python cli.py --days 1-31 --multi "3+23; 1+15" --weekly Mon,Fri --no-daily
python cli.py --report "Monthly day 23" --report-start 2000-03-03   # classic table + annual ROI
python cli.py --save-prices prices/  ;  python cli.py --prices-dir prices/   # download once, then offline
```

To preview the website locally: `python scripts/build_data.py`, then `cd site && python -m http.server` and open
http://localhost:8000.

## Project layout

```
site/                  the website (index.html, app.js, engine.js, worker.js, style.css, vendor/chart.umd.js)
scripts/build_data.py  downloads prices once and writes site/data/*.json
tickers.txt            the tickers the website offers
dca/                   Python engine (same maths as site/engine.js) and data loading
cli.py                 command-line version
tests/                 unit tests, including a check that the website and Python engines agree
```

## Caveats

Closing prices adjusted for dividends and splits. No taxes, fees or slippage. Leveraged ETFs can lose most of their
value in long bear markets, and their history is mostly one strong bull market. Calendar patterns such as the
turn-of-the-month effect are historical tendencies and may not continue. This is a research tool, not financial advice.
Chart.js is bundled under its MIT licence (`site/vendor/CHART_JS_LICENSE.md`).
