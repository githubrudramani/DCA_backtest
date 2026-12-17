# DCA Backtester

Find the best **day of the month**, **weekday** and **frequency** for dollar-cost averaging, and rank any set of
tickers by ROI, over any time windows.

The web app downloads **fresh prices from Yahoo Finance every time you open it**, up to the latest close.

## What it tests

| | |
|---|---|
| **Tickers** | Any Yahoo Finance symbols (`SPY, QQQ, TQQQ, BTC-USD, VTI` …) |
| **Monthly days** | Any of days 1–31. A day missing from a month (e.g. the 31st) uses that month's last trading day |
| **Split-month** | e.g. `3+23` or `1+15`: the monthly amount split across several days |
| **Weekly / every 2 weeks** | Each weekday, Mon–Fri. Every-2-weeks is tested on both alternating weeks |
| **Daily** | Every trading day |
| **Trailing periods** | Last 1, 2, 3, 5, 7, 10, 15, 20 years, the full history, or from any date |
| **Rolling windows** | e.g. every 2, 3, 5 and 10-year window, a new one starting every 14 days |

Every schedule invests the **same amount per year** (e.g. $100/month = $1,200/year), so frequencies compare fairly.

### Outputs
- Best and worst day of the month, where your day ranks, and the best schedule overall
- A day-of-month chart and a per-ticker heatmap
- Every schedule ranked, plus frequency and weekday comparisons
- Ticker ranking by ROI for any schedule and period, plus median and worst outcomes across all start dates
- A classic report (buys, invested, value, profit, ROI, IRR, average cost, annual ROI table) for any schedule and dates
- A "one window: ROI vs IRR" view showing why a single backtest can crown the wrong day
- CSV downloads of everything

## Why rolling windows and IRR

- **ROI ignores how long each dollar was invested.** A buy on the 3rd sits in the market about 3 weeks longer each
  month than a buy on the 23rd, so in a rising market early-month days win on ROI even with no timing skill.
  **Annual return (IRR)** accounts for when each buy happened, so it is the fair way to compare days and frequencies.
- **One window depends on its start and end date.** A single lucky buy near a crash bottom (e.g. March 2009) can
  decide the result. Rolling windows start every N days across the whole history, so that luck averages out.
- **Edge vs average** = a schedule's annual return minus the average of all schedules tested on the same ticker and
  window. This removes the market's own ups and downs from the comparison.

## Run the web app

```bash
pip install -r requirements.txt
streamlit run app.py
```

Then open the URL it prints (usually http://localhost:8501). Change settings in the sidebar and press **Run backtest**.
**Refresh prices** downloads the latest data again without reopening.

To use local CSV files (`<TICKER>.csv` with columns `Date, Close`) instead of Yahoo:

```bash
DCA_PRICES_DIR=/path/to/prices streamlit run app.py
```

## Put it online (free, Streamlit Community Cloud)

1. Go to <https://share.streamlit.io> and sign in with GitHub.
2. Create a new app from a GitHub repo: repository `githubrudramani/DCA_backtest`, branch `main`, main file `app.py`.
3. Deploy. You get a link to open from any device. Each time it's opened, it downloads the latest prices.

Free apps go to sleep when unused for a while. Opening the link wakes it up, which takes a moment.

## Command line

```bash
python cli.py                                        # default 9 tickers, all schedules, latest prices
python cli.py --tickers SPY,QQQ,VOO --start 2010-01-01
python cli.py --days 1-31 --multi "3+23; 1+15" --weekly Mon,Fri --no-daily
python cli.py --trailing 2,3,5,10,full --rolling 2,3,5,10 --step 14 --your-day 3
python cli.py --report "Monthly day 23" --report-start 2000-03-03   # classic table + annual ROI
python cli.py --save-prices prices/          # download once and keep a copy
python cli.py --prices-dir prices/           # run offline from saved CSVs
```

Results are written as CSVs to `results/`. Run `python cli.py --help` for all options.

## Project layout

```
app.py            Streamlit web app
cli.py            command-line version
dca/engine.py     schedules, vectorised backtest, IRR, rolling/trailing studies, reports
dca/data.py       Yahoo Finance download, CSV load/save, input parsing
tests/            pytest unit tests (python -m pytest)
```

## Caveats

Uses closing prices adjusted for dividends and splits. No taxes, fees or slippage. Leveraged ETFs can lose most of
their value in long bear markets, and their history is mostly one strong bull market. Calendar patterns such as the
turn-of-the-month effect are historical tendencies and may not continue. This is a research tool, not financial advice.
