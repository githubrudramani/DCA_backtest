"""
DCA backtest engine.

Schedules
---------
Every schedule invests the same budget per year, so frequencies compare fairly.
- Monthly day D (1-31): first trading day on/after D in that month; if there is none
  (or the month is shorter than D) the month's last trading day. Never spills into the next month.
- Monthly last day: last trading day of each month.
- Multi-day, e.g. 3+23: the monthly budget is split evenly across those days, each using the rule above.
- Weekly <weekday>: that weekday each week, or the next trading day if the market is closed.
- Biweekly <weekday> A/B: every other week; A and B are the two alternating phases.
- Daily: every trading day.

Metrics
-------
- ROI %          (value - invested) / invested
- IRR %          annualised money-weighted return. Accounts for WHEN each buy happened, so it
                 is the fair way to compare days and frequencies (ROI rewards money that simply
                 went in earlier).
- Worst underwater %  lowest point of (account value / money invested so far - 1),
                 ignoring the first 6 buys so a tiny starting balance doesn't dominate.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri"]
_ANCHOR_MONDAY = pd.Timestamp("2000-01-03")


# ─── schedule specification ──────────────────────────────────────────────────
@dataclass
class ScheduleSpec:
    annual_budget: float = 1200.0
    monthly_days: list[int] = field(default_factory=lambda: list(range(1, 32)))
    monthly_last: bool = True
    multi_days: list[tuple[int, ...]] = field(default_factory=lambda: [(1, 15)])
    weekly: list[str] = field(default_factory=lambda: list(WEEKDAYS))
    biweekly: list[str] = field(default_factory=lambda: list(WEEKDAYS))
    daily: bool = True


@dataclass
class Schedule:
    name: str
    group: str          # Monthly, Monthly-multi, Weekly, Biweekly, Daily
    positions: np.ndarray  # sorted trading-day indices (duplicates allowed for multi-day)
    amount: float       # $ per buy


def monthly_day_name(d: int) -> str:
    return f"Monthly day {d:02d}"


def multi_name(days: tuple[int, ...]) -> str:
    return "Monthly " + "+".join(str(d) for d in days)


def _month_bounds(tdays: pd.DatetimeIndex) -> np.ndarray:
    ym = tdays.year.values * 12 + tdays.month.values
    return np.flatnonzero(np.r_[True, ym[1:] != ym[:-1], True])


def monthly_day_positions(tdays: pd.DatetimeIndex, day: int) -> np.ndarray:
    dom = tdays.day.values
    b = _month_bounds(tdays)
    pos = np.empty(len(b) - 1, dtype=np.int64)
    for k, (lo, hi) in enumerate(zip(b[:-1], b[1:])):
        j = np.searchsorted(dom[lo:hi], day)
        pos[k] = lo + j if j < hi - lo else hi - 1
    return pos


def last_day_positions(tdays: pd.DatetimeIndex) -> np.ndarray:
    return _month_bounds(tdays)[1:] - 1


def weekday_positions(tdays: pd.DatetimeIndex, weekday: str, every: int = 1, phase: int = 0) -> np.ndarray:
    wd = WEEKDAYS.index(weekday)
    first = tdays[0] - pd.Timedelta(days=7)
    start_mon = _ANCHOR_MONDAY + pd.Timedelta(weeks=int((first - _ANCHOR_MONDAY).days // 7))
    mondays = pd.date_range(start_mon, tdays[-1] + pd.Timedelta(days=7), freq="7D")
    week_no = ((mondays - _ANCHOR_MONDAY).days // 7).values
    targets = (mondays + pd.Timedelta(days=wd))[week_no % every == phase]
    pos = tdays.searchsorted(targets, side="left")
    pos = pos[(pos < len(tdays)) & (targets >= tdays[0])]
    return np.unique(pos)


def build_schedules(tdays: pd.DatetimeIndex, spec: ScheduleSpec) -> list[Schedule]:
    month_amt = spec.annual_budget / 12
    out: list[Schedule] = []
    cache: dict[int, np.ndarray] = {}

    def mpos(d):
        if d not in cache:
            cache[d] = monthly_day_positions(tdays, d)
        return cache[d]

    for d in sorted(set(spec.monthly_days)):
        out.append(Schedule(monthly_day_name(d), "Monthly", mpos(d), month_amt))
    if spec.monthly_last:
        out.append(Schedule("Monthly last day", "Monthly", last_day_positions(tdays), month_amt))
    for days in spec.multi_days:
        days = tuple(sorted(set(int(x) for x in days)))
        if len(days) < 2:
            continue
        pos = np.sort(np.concatenate([mpos(d) for d in days]))
        out.append(Schedule(multi_name(days), "Monthly-multi", pos, month_amt / len(days)))
    for w in spec.weekly:
        out.append(Schedule(f"Weekly {w}", "Weekly", weekday_positions(tdays, w), spec.annual_budget / 52))
    for w in spec.biweekly:
        for ph, lab in ((0, "A"), (1, "B")):
            out.append(Schedule(f"Biweekly {w} {lab}", "Biweekly",
                                weekday_positions(tdays, w, every=2, phase=ph), spec.annual_budget / 26))
    if spec.daily:
        out.append(Schedule("Daily", "Daily", np.arange(len(tdays)), spec.annual_budget / 252))
    return out


# ─── maths ───────────────────────────────────────────────────────────────────
def irr_terminal(amounts: np.ndarray, years_to_end: np.ndarray, value: np.ndarray, iters: int = 60) -> np.ndarray:
    """Solve sum(a_i * (1+r)^t_i) = value for r, row by row. Zero-padded 2-D inputs. Returns %."""
    A = np.atleast_2d(np.asarray(amounts, float))
    T = np.atleast_2d(np.asarray(years_to_end, float))
    V = np.atleast_1d(np.asarray(value, float))
    spent = A.sum(1)
    avg_t = np.where(spent > 0, (A * T).sum(1) / np.maximum(spent, 1e-12), 1.0)
    x = np.log(np.maximum(V, 1e-9) / np.maximum(spent, 1e-9)) / np.maximum(avg_t, 1e-6)  # ln(1+r)
    x = np.clip(x, -5, 5)
    for _ in range(iters):
        E = A * np.exp(x[:, None] * T)
        f = E.sum(1) - V
        fp = (E * T).sum(1)
        step = np.where(fp > 0, f / np.maximum(fp, 1e-12), 0.0)
        x = np.clip(x - step, -5, 5)
        if np.all(np.abs(step) < 1e-10):
            break
    out = np.expm1(x) * 100
    out[spent <= 0] = np.nan
    return out


def evaluate(prices: pd.Series, sched: Schedule, i0: np.ndarray, i1: np.ndarray) -> pd.DataFrame:
    """Evaluate one schedule over many windows [i0[k], i1[k]] (trading-day positions), vectorised."""
    px = prices.values.astype(float)
    days = prices.index.values.astype("datetime64[D]").astype(np.int64)
    p = sched.positions
    i0 = np.asarray(i0)
    i1 = np.asarray(i1)
    a = np.searchsorted(p, i0, side="left")
    b = np.searchsorted(p, i1, side="right")
    n = b - a
    maxlen = int(n.max()) if len(n) else 0
    res = pd.DataFrame({"buys": n, "spent": n * sched.amount})
    if maxlen == 0:
        res[["value", "roi", "irr"]] = np.nan
        return res
    idx = a[:, None] + np.arange(maxlen)[None, :]
    mask = idx < b[:, None]
    idx = np.where(mask, idx, 0)
    pos = p[np.minimum(idx, len(p) - 1)]
    shares = np.where(mask, sched.amount / px[pos], 0.0).sum(1)
    value = shares * px[i1]
    A = np.where(mask, sched.amount, 0.0)
    T = np.where(mask, (days[i1][:, None] - days[pos]) / 365.25, 0.0)
    res["value"] = value
    with np.errstate(divide="ignore", invalid="ignore"):
        res["roi"] = np.where(res.spent > 0, (value - res.spent) / res.spent * 100, np.nan)
    res["irr"] = irr_terminal(A, T, value)
    return res


def worst_underwater(prices: pd.Series, sched: Schedule, i0: int, i1: int) -> float:
    px = prices.values[i0:i1 + 1].astype(float)
    p = sched.positions
    p = p[(p >= i0) & (p <= i1)] - i0
    if len(p) == 0:
        return np.nan
    buy_amt = np.zeros(len(px))
    np.add.at(buy_amt, p, sched.amount)
    shares = np.cumsum(buy_amt / px)
    spent = np.cumsum(buy_amt)
    nb = np.cumsum(np.bincount(p, minlength=len(px)))
    ok = (nb >= min(6, nb[-1])) & (spent > 0)
    uw = np.where(ok, shares * px / np.where(spent > 0, spent, 1) - 1, 0)
    return float(min(uw.min(), 0) * 100)


# ─── studies ─────────────────────────────────────────────────────────────────
def _common_end(prices: dict[str, pd.Series], end=None) -> pd.Timestamp:
    e = min(s.index[-1] for s in prices.values())
    return min(e, pd.Timestamp(end)) if end is not None else e


def trailing_study(prices: dict[str, pd.Series], spec: ScheduleSpec, windows: list[tuple[str, str | None]],
                   end=None, with_underwater: bool = True) -> pd.DataFrame:
    """windows: list of (label, start) where start is a date string, or None for each ticker's full history.
    A label like '5y' with start None is resolved as end - 5 years."""
    E = _common_end(prices, end)
    rows = []
    for t, s in prices.items():
        s = s[s.index <= E]
        if len(s) < 30:
            continue
        scheds = build_schedules(s.index, spec)
        i_end = len(s) - 1
        for label, start in windows:
            if start is None and label.endswith("y") and label[:-1].replace(".", "").isdigit():
                st = E - pd.DateOffset(months=int(round(float(label[:-1]) * 12)))
                if s.index[0] > st + pd.Timedelta(days=7):
                    continue  # ticker too young for this window
            elif start is None:
                st = s.index[0]
            else:
                st = max(pd.Timestamp(start), s.index[0])
            i0 = int(s.index.searchsorted(st))
            if i0 >= i_end:
                continue
            for sc in scheds:
                r = evaluate(s, sc, np.array([i0]), np.array([i_end])).iloc[0].to_dict()
                r.update(ticker=t, window=label, schedule=sc.name, group=sc.group,
                         start=s.index[i0].date().isoformat(), end=s.index[i_end].date().isoformat())
                if with_underwater:
                    r["worst_underwater"] = worst_underwater(s, sc, i0, i_end)
                rows.append(r)
    return pd.DataFrame(rows)


def rolling_study(prices: dict[str, pd.Series], spec: ScheduleSpec, years: list[float], step_days: int = 14,
                  end=None, progress=None) -> pd.DataFrame:
    """A new window of each length starts every `step_days` calendar days across each ticker's history."""
    E = _common_end(prices, end)
    out = []
    jobs = len(prices) * len(years)
    done = 0
    for t, s in prices.items():
        s = s[s.index <= E]
        scheds = build_schedules(s.index, spec)
        for y in years:
            months = int(round(y * 12))
            starts = pd.date_range(s.index[0] + pd.Timedelta(days=1), E - pd.DateOffset(months=months),
                                   freq=f"{step_days}D")
            done += 1
            if progress:
                progress(done / jobs, f"{t} · {y:g}-year windows")
            if len(starts) == 0:
                continue
            i0 = s.index.searchsorted(starts)
            ends = starts + pd.DateOffset(months=months)
            i1 = s.index.searchsorted(ends, side="right") - 1
            ok = i1 > i0
            i0, i1, starts = i0[ok], i1[ok], starts[ok]
            for sc in scheds:
                r = evaluate(s, sc, i0, i1)
                r["ticker"] = t
                r["window"] = f"{y:g}y"
                r["start"] = s.index[i0].strftime("%Y-%m-%d")
                r["schedule"] = sc.name
                r["group"] = sc.group
                out.append(r)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


# ─── summaries ───────────────────────────────────────────────────────────────
def short_name(name: str) -> str:
    """Biweekly A/B phases share one label."""
    return name[:-2] if name.startswith("Biweekly ") else name


def summarize_rolling(ro: pd.DataFrame, reference: str | None = None) -> dict[str, pd.DataFrame]:
    """Edges are measured against the average of all schedules in the same ticker+window+start,
    which removes the market's own ups and downs from the comparison."""
    ro = ro.copy()
    key = ["ticker", "window", "start"]
    ro["irr_edge"] = ro["irr"] - ro.groupby(key)["irr"].transform("mean")
    ro["roi_edge"] = ro["roi"] - ro.groupby(key)["roi"].transform("mean")
    ro["label"] = ro["schedule"].map(short_name)
    out = {}
    sched = (ro.groupby(["window", "label", "group"])
             .agg(avg_irr=("irr", "mean"), avg_roi=("roi", "mean"),
                  irr_edge=("irr_edge", "mean"), roi_edge=("roi_edge", "mean"), windows=("irr", "size"))
             .reset_index().rename(columns={"label": "schedule"}))
    out["schedules"] = sched
    mon = ro[ro.schedule.str.startswith("Monthly day")].copy()
    if not mon.empty:
        mon["day"] = mon.schedule.str[-2:].astype(int)
        mon["rank"] = mon.groupby(key)["irr"].rank(ascending=False)
        mon["beat_median"] = mon["irr"] > mon.groupby(key)["irr"].transform("median")
        out["days"] = (mon.groupby(["window", "day"])
                       .agg(irr_edge=("irr_edge", "mean"), roi_edge=("roi_edge", "mean"),
                            avg_rank=("rank", "mean"), beat_median_pct=("beat_median", "mean"),
                            windows=("rank", "size"))
                       .reset_index())
        out["days"]["beat_median_pct"] *= 100
        out["days_by_ticker"] = (mon.groupby(["window", "ticker", "day"])["irr_edge"].mean().reset_index())
    out["frequency"] = (ro.groupby(["window", "group"])
                        .agg(avg_irr=("irr", "mean"), avg_roi=("roi", "mean"), irr_edge=("irr_edge", "mean"))
                        .reset_index())
    if reference and reference in set(ro.schedule):
        r = ro[ro.schedule == reference]
        tk = (r.groupby(["window", "ticker"])
              .agg(median_roi=("roi", "median"), median_irr=("irr", "median"), worst_roi=("roi", "min"),
                   best_roi=("roi", "max"), pct_windows_losing=("roi", lambda x: (x < 0).mean() * 100),
                   windows=("roi", "size"))
              .reset_index())
        tk["rank"] = tk.groupby("window")["median_roi"].rank(ascending=False, method="min").astype(int)
        out["tickers"] = tk.sort_values(["window", "rank"])
    return out


def window_sort_key(w: str) -> float:
    return float(w[:-1]) if w.endswith("y") and w[:-1].replace(".", "").isdigit() else 1e9


# ─── classic single-window report (like the original script) ────────────────
def classic_report(prices: dict[str, pd.Series], sched_name: str, spec: ScheduleSpec, start, end=None):
    """Returns (summary table, daily value history, annual ROI table) for one schedule over [start, end]."""
    rows, hist, annual = [], {}, {}
    for t, s in prices.items():
        s = s[(s.index >= pd.Timestamp(start)) & ((s.index <= pd.Timestamp(end)) if end else True)]
        if len(s) < 2:
            continue
        sc = next((x for x in build_schedules(s.index, spec) if x.name == sched_name), None)
        if sc is None:
            continue
        p = sc.positions
        px = s.values.astype(float)
        buy_amt = np.zeros(len(s))
        np.add.at(buy_amt, p, sc.amount)
        shares = np.cumsum(buy_amt / px)
        spent = np.cumsum(buy_amt)
        value = shares * px
        hist[t] = pd.DataFrame({"value": value, "invested": spent}, index=s.index)
        ev = evaluate(s, sc, np.array([0]), np.array([len(s) - 1])).iloc[0]
        rows.append({"Ticker": t, "Buys": int(ev.buys), "Invested": ev.spent, "Value now": ev.value,
                     "Profit": ev.value - ev.spent, "ROI %": ev.roi, "IRR %": ev.irr,
                     "Avg cost": ev.spent / shares[-1] if shares[-1] else np.nan, "Last price": px[-1],
                     "Worst underwater %": worst_underwater(s, sc, 0, len(s) - 1),
                     "From": s.index[0].date().isoformat(), "To": s.index[-1].date().isoformat()})
        ye = hist[t].groupby(hist[t].index.year).last()
        annual[t] = (ye.value - ye.invested) / ye.invested.replace(0, np.nan) * 100
    summary = pd.DataFrame(rows)
    if not summary.empty:
        summary = summary.sort_values("ROI %", ascending=False).reset_index(drop=True)
        summary.index = summary.index + 1
    ann = pd.DataFrame(annual)
    if hist:
        # combined portfolio: align every ticker on all dates; before a ticker exists it holds $0
        union = hist[next(iter(hist))].index
        for h in hist.values():
            union = union.union(h.index)
        tot = sum(h.reindex(union).ffill().fillna(0) for h in hist.values())
        ye = tot.groupby(tot.index.year).last()
        ann["COMBINED"] = (ye.value - ye.invested) / ye.invested.replace(0, np.nan) * 100
    return summary, hist, ann
