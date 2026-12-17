"""
DCA Backtester — Streamlit app.

Run locally:   streamlit run app.py
Prices are downloaded fresh from Yahoo Finance each time the app is opened (and on "Refresh prices").
Set DCA_PRICES_DIR=/path/to/csvs to use local <TICKER>.csv files (Date, Close) instead.
"""
from __future__ import annotations

import datetime as dt
import os

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from dca.data import download, load_csv_dir, parse_days, parse_multi, parse_tickers
from dca.engine import (WEEKDAYS, ScheduleSpec, build_schedules, classic_report, rolling_study, summarize_rolling,
                        trailing_study, window_sort_key)

st.set_page_config(page_title="DCA Backtester", page_icon="📈", layout="wide")

DEFAULT_TICKERS = "SPMO, XLK, TQQQ, TECL, USD, QLD, ROM, SPXL, SPY"
PRICES_DIR = os.environ.get("DCA_PRICES_DIR")
GOOD, BAD, MUTED, YOURS = "#2a9d8f", "#c44e52", "#b8b8b8", "#e9a23b"


def ordinal(n: int) -> str:
    n = int(n)
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


# ─── data ────────────────────────────────────────────────────────────────────
@st.cache_data(show_spinner=False, max_entries=20)
def get_prices(tickers: tuple[str, ...], start: str, end: str | None, session_token: str):
    """session_token changes every time the app is opened (or on Refresh), forcing a fresh download."""
    if PRICES_DIR:
        p, f = load_csv_dir(PRICES_DIR, list(tickers), start, end)
    else:
        p, f = download(list(tickers), start, end)
    return p, f, dt.datetime.now().strftime("%Y-%m-%d %H:%M")


@st.cache_data(show_spinner=False, max_entries=10)
def run_trailing(_prices, key, _spec: ScheduleSpec, spec_key: str, windows: tuple, end):
    return trailing_study(_prices, _spec, list(windows), end=end)


@st.cache_data(show_spinner=False, max_entries=10)
def run_rolling(_prices, key, _spec: ScheduleSpec, spec_key: str, years: tuple, step: int, end):
    return rolling_study(_prices, _spec, list(years), step, end=end)


@st.cache_data(show_spinner=False, max_entries=10)
def run_report(_prices, key, sched: str, _spec: ScheduleSpec, spec_key: str, start, end):
    return classic_report(_prices, sched, _spec, start, end)


# ─── session: fresh prices every time the app is opened ─────────────────────
if "session_token" not in st.session_state:
    st.session_state.session_token = dt.datetime.now().isoformat()

DEFAULTS = dict(tickers=DEFAULT_TICKERS, start=dt.date(2000, 1, 1), latest=True, end=dt.date.today(),
                monthly=100.0, your_day=3, days="1-31", last_day=True, multi="3+23; 1+15",
                weekly=list(WEEKDAYS), biweekly=list(WEEKDAYS), daily=True,
                trailing=["2y", "3y", "5y", "10y", "Full"], since_on=False, since=dt.date(2012, 3, 3),
                rolling=[2, 3, 5, 10], step=14)
if "cfg" not in st.session_state:
    st.session_state.cfg = dict(DEFAULTS)
cfg = st.session_state.cfg

# ─── sidebar ─────────────────────────────────────────────────────────────────
with st.sidebar:
    st.header("Settings")
    with st.form("settings"):
        tickers_txt = st.text_area("Tickers (Yahoo symbols)", cfg["tickers"], height=80,
                                   help="Comma or space separated, e.g. SPY, QQQ, VOO, BTC-USD")
        c1, c2 = st.columns(2)
        start = c1.date_input("History from", cfg["start"], min_value=dt.date(1980, 1, 1))
        latest = c2.checkbox("Up to latest close", cfg["latest"])
        end = st.date_input("End date (if not latest)", cfg["end"], disabled=False)
        c1, c2 = st.columns(2)
        monthly = c1.number_input("$ per month", 1.0, 1e7, float(cfg["monthly"]), step=50.0,
                                  help="Every schedule invests the same yearly total, so frequencies compare fairly.")
        your_day = c2.number_input("Your day of month", 1, 31, int(cfg["your_day"]))

        st.subheader("Schedules to test")
        days_txt = st.text_input("Monthly days", cfg["days"], help="e.g. 1-31, or 3,23, or 1-5,20-25")
        last_day = st.checkbox("Last trading day of the month", cfg["last_day"])
        multi_txt = st.text_input("Split-month schedules", cfg["multi"],
                                  help='Budget split across several days each month, e.g. "3+23; 1+15"')
        weekly = st.multiselect("Weekly on", WEEKDAYS, cfg["weekly"])
        biweekly = st.multiselect("Every 2 weeks on", WEEKDAYS, cfg["biweekly"])
        daily = st.checkbox("Daily", cfg["daily"])

        st.subheader("Windows")
        trailing = st.multiselect("Trailing periods (ending at the end date)",
                                  ["1y", "2y", "3y", "5y", "7y", "10y", "15y", "20y", "Full"], cfg["trailing"])
        c1, c2 = st.columns([1, 1.3])
        since_on = c1.checkbox("Also from date", cfg["since_on"])
        since = c2.date_input("From", cfg["since"], label_visibility="collapsed")
        rolling = st.multiselect("Rolling window lengths (years)", [1, 2, 3, 5, 7, 10, 15], cfg["rolling"],
                                 help="A new window starts every N days across the whole history. "
                                      "This is the robust test: it doesn't depend on one start or end date.")
        step = st.slider("Days between rolling starts", 7, 60, int(cfg["step"]))
        submitted = st.form_submit_button("Run backtest", type="primary", width="stretch")
    if submitted:
        st.session_state.cfg = cfg = dict(tickers=tickers_txt, start=start, latest=latest, end=end, monthly=monthly,
                                          your_day=your_day, days=days_txt, last_day=last_day, multi=multi_txt,
                                          weekly=weekly, biweekly=biweekly, daily=daily, trailing=trailing,
                                          since_on=since_on, since=since, rolling=rolling, step=step)
    if st.button("🔄 Refresh prices", width="stretch", help="Download the latest prices again"):
        st.session_state.session_token = dt.datetime.now().isoformat()
    if st.button("Reset settings", width="stretch"):
        st.session_state.cfg = cfg = dict(DEFAULTS)

# ─── load + compute ──────────────────────────────────────────────────────────
tickers = parse_tickers(cfg["tickers"])
end_arg = None if cfg["latest"] else cfg["end"].isoformat()
st.title("📈 DCA Backtester")
if not tickers:
    st.warning("Enter at least one ticker in the sidebar.")
    st.stop()

with st.spinner(f"Downloading latest prices for {len(tickers)} tickers …"):
    prices, failed, fetched_at = get_prices(tuple(tickers), cfg["start"].isoformat(), end_arg,
                                            st.session_state.session_token)
if failed:
    st.warning("No data for: " + ", ".join(failed) + ". Check the symbols (Yahoo Finance format).")
if not prices:
    st.error("No price data could be loaded.")
    st.stop()

last_close = min(s.index[-1] for s in prices.values()).date()
src = f"local files in `{PRICES_DIR}`" if PRICES_DIR else "Yahoo Finance (dividend- and split-adjusted)"
st.caption(f"Prices from {src}, fetched {fetched_at}. Latest common close: **{last_close}**. "
           f"${cfg['monthly']:,.0f}/month (${cfg['monthly'] * 12:,.0f}/year in every schedule).")
with st.expander("Price history loaded"):
    st.dataframe(pd.DataFrame([{"Ticker": t, "From": s.index[0].date(), "To": s.index[-1].date(),
                                "Trading days": len(s), "Last close": s.iloc[-1]} for t, s in prices.items()]),
                 hide_index=True, width="stretch")

your_day = int(cfg["your_day"])
YOUR = f"Monthly day {your_day:02d}"
spec = ScheduleSpec(annual_budget=cfg["monthly"] * 12,
                    monthly_days=sorted(set(parse_days(cfg["days"])) | {your_day}),
                    monthly_last=cfg["last_day"], multi_days=parse_multi(cfg["multi"]),
                    weekly=list(cfg["weekly"]), biweekly=list(cfg["biweekly"]), daily=cfg["daily"])
key = (st.session_state.session_token, tuple(tickers), cfg["start"].isoformat(), end_arg)

windows = [(w, None) for w in cfg["trailing"]]
if cfg["since_on"]:
    windows.append((f"Since {cfg['since']}", cfg["since"].isoformat()))
with st.spinner("Running trailing windows …"):
    tr = run_trailing(prices, key, spec, repr(spec), tuple(windows), end_arg) if windows else pd.DataFrame()

ro = pd.DataFrame()
summ = {}
if cfg["rolling"]:
    with st.spinner("Running rolling windows (every start date) …"):
        ro = run_rolling(prices, key, spec, repr(spec), tuple(float(y) for y in cfg["rolling"]), int(cfg["step"]), end_arg)
    if not ro.empty:
        summ = summarize_rolling(ro, YOUR)

roll_windows = sorted(ro.window.unique(), key=window_sort_key) if not ro.empty else []
trail_windows = list(dict.fromkeys(tr.window)) if not tr.empty else []

# ─── headline ────────────────────────────────────────────────────────────────
hw = roll_windows[0] if roll_windows else None
if roll_windows and "days" in summ:
    hw = st.radio("Rolling window length for the summary", roll_windows,
                  index=min(roll_windows.index("5y") if "5y" in roll_windows else 0, len(roll_windows) - 1),
                  horizontal=True)
    d = summ["days"][summ["days"].window == hw].sort_values("irr_edge", ascending=False).reset_index(drop=True)
    best, worst = d.iloc[0], d.iloc[-1]
    yrow = d[d.day == your_day]
    yrank = int(yrow.index[0]) + 1 if len(yrow) else None
    sc = summ["schedules"][summ["schedules"].window == hw]
    groups = summ["frequency"][(summ["frequency"].window == hw) & (summ["frequency"].group != "Monthly-multi")]
    gap = groups.avg_irr.max() - groups.avg_irr.min() if len(groups) > 1 else np.nan
    top = sc.sort_values("irr_edge", ascending=False).iloc[0]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Best day of month", ordinal(best.day), f"{best.irr_edge:+.2f} pp/yr vs average",
              help=f"Beat the median day in {best.beat_median_pct:.0f}% of {int(best.windows):,} windows")
    m2.metric("Worst day of month", ordinal(worst.day), f"{worst.irr_edge:+.2f} pp/yr vs average")
    if yrank:
        m3.metric(f"Your day ({ordinal(your_day)})", f"#{yrank} of {len(d)}", f"{yrow.iloc[0].irr_edge:+.2f} pp/yr")
    m4.metric("Best schedule overall", top.schedule, f"{top.irr_edge:+.2f} pp/yr",
              help="Out of every schedule tested, including split-month, weekly, biweekly and daily")
    st.markdown(
        f"Across **{hw}** rolling windows, buying on the **{ordinal(best.day)}** earned "
        f"**{best.irr_edge:+.2f} percentage points a year** more than the average schedule, the "
        f"**{ordinal(worst.day)}** did worst, and your {ordinal(your_day)} ranked **#{yrank}** of {len(d)}. "
        + (f"Buying monthly, every 2 weeks, weekly or daily differed by at most **{gap:.2f} pp a year**. " if gap == gap else "")
        + "Timing edges are small next to the choice of ticker.")

tabs = st.tabs(["Best day", "Frequency & weekday", "Ticker ranking", "Schedule report",
                "One window: ROI vs IRR", "Method", "Download"])

# ─── tab: best day ───────────────────────────────────────────────────────────
with tabs[0]:
    if "days" not in summ:
        st.info("Add monthly days and at least one rolling window length to see this.")
    else:
        w = st.selectbox("Rolling window length", roll_windows, index=roll_windows.index(hw), key="w_day")
        d = summ["days"][summ["days"].window == w].sort_values("day")
        colors = [YOURS if x == your_day else (GOOD if v >= 0 else MUTED) for x, v in zip(d.day, d.irr_edge)]
        fig = go.Figure(go.Bar(x=d.day, y=d.irr_edge, marker_color=colors,
                               customdata=np.c_[d.beat_median_pct, d.avg_rank, d.roi_edge],
                               hovertemplate="Day %{x}<br>%{y:+.3f} pp/yr vs average<br>"
                                             "beat median day in %{customdata[0]:.0f}% of windows<br>"
                                             "avg rank %{customdata[1]:.1f}<br>ROI edge %{customdata[2]:+.2f} pp<extra></extra>"))
        fig.update_layout(height=360, margin=dict(l=10, r=10, t=30, b=10), xaxis=dict(dtick=1, title="Day of month"),
                          yaxis=dict(title="Extra annual return (pp/yr)", zeroline=True),
                          title=f"Monthly buy day: annual return vs the average schedule ({w} windows, all tickers)")
        st.plotly_chart(fig, width="stretch")
        st.caption(f"Orange = your day ({ordinal(your_day)}). A day that doesn't exist in a month (e.g. the 31st) "
                   "uses that month's last trading day. Each bar averages every rolling window and every ticker.")
        bt = summ["days_by_ticker"][summ["days_by_ticker"].window == w].pivot(index="ticker", columns="day",
                                                                               values="irr_edge")
        fig2 = px.imshow(bt, color_continuous_scale="RdYlGn", color_continuous_midpoint=0, aspect="auto",
                         labels=dict(color="pp/yr", x="Day of month", y=""))
        fig2.update_layout(height=120 + 28 * len(bt), margin=dict(l=10, r=10, t=30, b=10),
                           title="Same, per ticker")
        st.plotly_chart(fig2, width="stretch")
        st.dataframe(d.sort_values("irr_edge", ascending=False), hide_index=True, width="stretch",
                     column_config={"irr_edge": st.column_config.NumberColumn("Annual return vs avg (pp)", format="%+.3f"),
                                    "roi_edge": st.column_config.NumberColumn("ROI vs avg (pp)", format="%+.2f"),
                                    "avg_rank": st.column_config.NumberColumn("Avg rank", format="%.1f"),
                                    "beat_median_pct": st.column_config.NumberColumn("Beat median day", format="%.0f%%"),
                                    "windows": st.column_config.NumberColumn("Windows", format="%d")})

# ─── tab: frequency & weekday ────────────────────────────────────────────────
with tabs[1]:
    if not summ:
        st.info("Add at least one rolling window length to see this.")
    else:
        w = st.selectbox("Rolling window length", roll_windows, index=roll_windows.index(hw), key="w_freq")
        sc = summ["schedules"][summ["schedules"].window == w].sort_values("irr_edge", ascending=False)
        st.markdown("**Every schedule, ranked** (same yearly budget; averages over all tickers and windows)")
        st.dataframe(sc[["schedule", "group", "avg_irr", "irr_edge", "avg_roi"]], hide_index=True,
                     width="stretch", height=380,
                     column_config={"avg_irr": st.column_config.NumberColumn("Avg annual return", format="%.2f%%"),
                                    "irr_edge": st.column_config.NumberColumn("vs average (pp/yr)", format="%+.3f"),
                                    "avg_roi": st.column_config.NumberColumn("Avg ROI", format="%.1f%%")})
        c1, c2 = st.columns(2)
        fr = summ["frequency"][summ["frequency"].window == w].sort_values("irr_edge", ascending=False)
        c1.markdown("**By frequency**")
        c1.dataframe(fr[["group", "avg_irr", "irr_edge"]], hide_index=True, width="stretch",
                     column_config={"group": "Frequency",
                                    "avg_irr": st.column_config.NumberColumn("Avg annual return", format="%.2f%%"),
                                    "irr_edge": st.column_config.NumberColumn("vs average (pp/yr)", format="%+.3f")})
        wk = sc[sc.group.isin(["Weekly", "Biweekly"])].copy()
        if not wk.empty:
            wk["weekday"] = wk.schedule.str.split().str[1]
            fig = px.bar(wk, x="weekday", y="irr_edge", color="group", barmode="group",
                         category_orders={"weekday": WEEKDAYS}, labels={"irr_edge": "pp/yr vs average", "weekday": ""},
                         color_discrete_sequence=[GOOD, "#457b9d"])
            fig.update_layout(height=300, margin=dict(l=10, r=10, t=30, b=10), title="Which weekday",
                              legend=dict(orientation="h", y=-0.2))
            c2.plotly_chart(fig, width="stretch")

# ─── tab: ticker ranking ─────────────────────────────────────────────────────
with tabs[2]:
    all_scheds = sorted(tr.schedule.unique()) if not tr.empty else []
    sched_pick = st.selectbox("Schedule", all_scheds, index=all_scheds.index(YOUR) if YOUR in all_scheds else 0)
    if not tr.empty:
        w = st.radio("Trailing period (ends at the latest close)", trail_windows, horizontal=True,
                     index=trail_windows.index("10y") if "10y" in trail_windows else 0)
        t = tr[(tr.schedule == sched_pick) & (tr.window == w)].sort_values("roi", ascending=False).copy()
        best = tr[tr.window == w].loc[lambda x: x.groupby("ticker")["irr"].idxmax()].set_index("ticker").schedule
        t["best_schedule"] = t.ticker.map(best)
        t.insert(0, "rank", range(1, len(t) + 1))
        st.markdown(f"**Ranked by ROI — {sched_pick}, {w}** ({t.start.min()} → {t.end.max()})")
        st.dataframe(t[["rank", "ticker", "start", "buys", "spent", "value", "roi", "irr", "worst_underwater",
                        "best_schedule"]], hide_index=True, width="stretch",
                     column_config={"spent": st.column_config.NumberColumn("Invested", format="$%.0f"),
                                    "value": st.column_config.NumberColumn("Value now", format="$%.0f"),
                                    "roi": st.column_config.NumberColumn("ROI", format="%.1f%%"),
                                    "irr": st.column_config.NumberColumn("Annual return", format="%.1f%%"),
                                    "worst_underwater": st.column_config.NumberColumn("Worst underwater", format="%.1f%%",
                                        help="Lowest the account fell below money invested so far (after 6 buys)"),
                                    "best_schedule": st.column_config.TextColumn("Best schedule here (by IRR)",
                                        help="Changes with the end date; treat as noise")})
        fig = px.bar(t, x="ticker", y="roi", text=t.roi.map(lambda v: f"{v:,.0f}%"),
                     labels={"roi": "ROI %", "ticker": ""}, color_discrete_sequence=[GOOD])
        fig.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10))
        st.plotly_chart(fig, width="stretch")
    if not ro.empty:
        st.markdown(f"**Across every start date — {sched_pick}** (median and worst outcomes)")
        w2 = st.radio("Rolling window length", roll_windows, horizontal=True,
                      index=roll_windows.index(hw) if hw in roll_windows else 0, key="w_rank")
        r = ro[(ro.schedule == sched_pick) & (ro.window == w2)]
        rk = (r.groupby("ticker").agg(median_roi=("roi", "median"), median_irr=("irr", "median"),
                                      worst_roi=("roi", "min"), best_roi=("roi", "max"),
                                      losing=("roi", lambda x: (x < 0).mean() * 100), windows=("roi", "size"))
              .sort_values("median_roi", ascending=False).reset_index())
        rk.insert(0, "rank", range(1, len(rk) + 1))
        st.dataframe(rk, hide_index=True, width="stretch",
                     column_config={"median_roi": st.column_config.NumberColumn("Median ROI", format="%.1f%%"),
                                    "median_irr": st.column_config.NumberColumn("Median annual return", format="%.1f%%"),
                                    "worst_roi": st.column_config.NumberColumn("Worst ROI", format="%.1f%%"),
                                    "best_roi": st.column_config.NumberColumn("Best ROI", format="%.1f%%"),
                                    "losing": st.column_config.NumberColumn("Windows at a loss", format="%.1f%%")})

# ─── tab: classic schedule report ────────────────────────────────────────────
with tabs[3]:
    names = [s.name for s in build_schedules(next(iter(prices.values())).index, spec)]
    names = list(dict.fromkeys(names))
    c1, c2, c3 = st.columns([2, 1, 1])
    rs = c1.selectbox("Schedule", names, index=names.index(YOUR) if YOUR in names else 0, key="rep_sched")
    r_start = c2.date_input("From", cfg["start"], key="rep_start")
    r_end = c3.date_input("To", last_close, key="rep_end")
    sm, hist, ann = run_report(prices, key, rs, spec, repr(spec), r_start.isoformat(), r_end.isoformat())
    if sm.empty:
        st.info("No buys in this period.")
    else:
        tot_in, tot_val = sm.Invested.sum(), sm["Value now"].sum()
        c1, c2, c3 = st.columns(3)
        c1.metric("Total invested", f"${tot_in:,.0f}")
        c2.metric("Total value", f"${tot_val:,.0f}")
        c3.metric("Total profit", f"${tot_val - tot_in:,.0f}", f"{(tot_val / tot_in - 1) * 100:,.1f}% ROI")
        st.dataframe(sm, width="stretch",
                     column_config={c: st.column_config.NumberColumn(c, format="$%.0f") for c in ["Invested", "Value now", "Profit"]}
                     | {c: st.column_config.NumberColumn(c, format="%.1f%%") for c in ["ROI %", "IRR %", "Worst underwater %"]}
                     | {c: st.column_config.NumberColumn(c, format="%.2f") for c in ["Avg cost", "Last price"]})
        union = sorted(set().union(*[h.index for h in hist.values()]))
        tot = sum(h.reindex(union).ffill().fillna(0) for h in hist.values())
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=tot.index, y=tot.value, name="Portfolio value", line=dict(color=GOOD)))
        fig.add_trace(go.Scatter(x=tot.index, y=tot.invested, name="Money invested", line=dict(color=MUTED, dash="dot")))
        log = st.checkbox("Log scale", True)
        fig.update_layout(height=380, margin=dict(l=10, r=10, t=30, b=10), yaxis_type="log" if log else "linear",
                          title="All tickers combined", legend=dict(orientation="h", y=-0.15))
        st.plotly_chart(fig, width="stretch")
        st.markdown("**Annual ROI %** (end-of-year value vs money invested so far)")
        st.dataframe(ann.round(1), width="stretch")

# ─── tab: one window, ROI vs IRR ─────────────────────────────────────────────
with tabs[4]:
    st.markdown("A single backtest window often crowns a different 'best day' depending on its start and end date. "
                "**ROI ignores how long each dollar was invested**: a day early in the month keeps money in the market "
                "about 3 weeks longer each month, which ROI counts as if it were better timing. Annual return (IRR) "
                "corrects for that. Lower rank is better.")
    mon = tr[tr.schedule.str.startswith("Monthly day")].copy() if not tr.empty else pd.DataFrame()
    if mon.empty:
        st.info("Add monthly days and a trailing period to see this.")
    else:
        w = st.selectbox("Trailing period", trail_windows, key="w_one")
        m = mon[mon.window == w].copy()
        m["day"] = m.schedule.str[-2:].astype(int)
        m["roi_rank"] = m.groupby("ticker").roi.rank(ascending=False)
        m["irr_rank"] = m.groupby("ticker").irr.rank(ascending=False)
        g = m.groupby("day")[["roi_rank", "irr_rank"]].mean().reset_index()
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=g.day, y=g.roi_rank, mode="lines+markers", name="Rank by ROI", line=dict(color="#457b9d")))
        fig.add_trace(go.Scatter(x=g.day, y=g.irr_rank, mode="lines+markers", name="Rank by annual return", line=dict(color=YOURS)))
        fig.update_layout(height=360, margin=dict(l=10, r=10, t=30, b=10), yaxis=dict(autorange="reversed", title="Average rank"),
                          xaxis=dict(dtick=1, title="Day of month"), legend=dict(orientation="h", y=-0.2),
                          title=f"{w}: {m.start.min()} → {m.end.max()}")
        st.plotly_chart(fig, width="stretch")

# ─── tab: method ─────────────────────────────────────────────────────────────
with tabs[5]:
    st.markdown("""
**Prices** — daily closes adjusted for dividends and splits (Yahoo Finance via `yfinance`), downloaded fresh each
time the app opens.

**Schedules** — every schedule invests the same amount per year, so frequencies compare fairly:
- *Monthly day D*: first trading day on or after D in that month; if none (or the month is shorter), the month's last trading day.
- *Split-month* (e.g. 3+23): the monthly amount split evenly across those days.
- *Weekly / every 2 weeks*: that weekday, or the next trading day if the market is closed. Every-2-weeks is tested on both alternating weeks (A and B), averaged in the summaries.
- *Daily*: every trading day.

**Metrics**
- *ROI* = (value − invested) ÷ invested.
- *Annual return (IRR)* = money-weighted yearly rate that accounts for when each buy happened. Use this to compare days and frequencies.
- *Worst underwater* = the lowest the account fell below the money put in so far (after the first 6 buys).
- *Edge vs average* = a schedule's annual return minus the average of all schedules tested in the same ticker and window, averaged over windows. This removes the market's own ups and downs from the comparison.

**Rolling windows** — a new window of each length starts every N days across each ticker's history, so window end
dates fall on every part of the month. That removes the end-date bias that makes one-window results unreliable.

**Not included** — taxes, fees, slippage, intraday prices. Leveraged ETFs can lose most of their value in long bear
markets. Past patterns (like the turn-of-the-month effect) may not continue. This is a research tool, not financial advice.
""")

# ─── tab: downloads ──────────────────────────────────────────────────────────
with tabs[6]:
    def dl(label, df, name):
        st.download_button(label, df.to_csv(index=False).encode(), name, "text/csv", width="stretch")
    if not tr.empty:
        dl("Trailing windows — every ticker × schedule × period", tr, "trailing_all.csv")
    for k, v in summ.items():
        dl(f"Rolling summary — {k}", v, f"rolling_{k}.csv")
    if not ro.empty:
        dl("Rolling windows — every result (large)", ro, "rolling_all.csv")
    prices_df = pd.DataFrame(prices)
    st.download_button("Prices used", prices_df.to_csv(index_label="Date").encode(), "prices.csv", "text/csv",
                       width="stretch")
