import numpy as np
import pandas as pd
import pytest

from dca.data import parse_days, parse_multi, parse_tickers
from dca.engine import (ScheduleSpec, build_schedules, classic_report, evaluate, irr_terminal,
                        monthly_day_positions, rolling_study, summarize_rolling, trailing_study)


def synthetic(n_years=12, seed=0, drift=0.0004, vol=0.012, start="2010-01-04"):
    rng = np.random.default_rng(seed)
    d = pd.bdate_range(start, periods=int(261 * n_years))
    d = d[np.arange(len(d)) % 29 != 28]  # drop ~9 days a year, like market holidays (~252 trading days)
    return pd.Series(100 * np.exp(np.cumsum(rng.normal(drift, vol, len(d)))), index=d)


def test_irr_known_values():
    assert irr_terminal([[100.0]], [[1.0]], [200.0])[0] == pytest.approx(100.0)
    # 100 two years before the end and 100 one year before, at 10%: 121 + 110 = 231
    assert irr_terminal([[100.0, 100.0]], [[2.0, 1.0]], [231.0])[0] == pytest.approx(10.0)
    # zero padding is ignored
    assert irr_terminal([[100.0, 100.0, 0.0]], [[2.0, 1.0, 0.0]], [231.0])[0] == pytest.approx(10.0)


def test_monthly_day_rule_stays_in_month():
    idx = pd.bdate_range("2024-01-01", "2024-12-31")
    for day in (1, 3, 23, 29, 30, 31):
        pos = monthly_day_positions(idx, day)
        dates = idx[pos]
        assert len(dates) == 12
        assert list(dates.month) == list(range(1, 13))
        for dt in dates:
            if dt.day < day:  # only allowed when it's the last trading day of the month
                assert dt == idx[idx.to_period("M") == dt.to_period("M")][-1]
    # 31st of Feb 2024 -> last trading day of Feb (Thu 29th)
    assert idx[monthly_day_positions(idx, 31)][1] == pd.Timestamp("2024-02-29")


def test_same_yearly_budget_across_frequencies():
    s = synthetic(5)
    scheds = {x.name: x for x in build_schedules(s.index, ScheduleSpec())}
    years = (s.index[-1] - s.index[0]).days / 365.25
    yearly = {n: len(x.positions) * x.amount / years for n, x in scheds.items()}
    for n in ["Monthly day 03", "Monthly 1+15", "Weekly Mon", "Biweekly Mon A", "Daily"]:
        assert yearly[n] == pytest.approx(1200, rel=0.03), n


def test_vectorised_matches_bruteforce():
    s = synthetic(8, seed=3)
    sc = next(x for x in build_schedules(s.index, ScheduleSpec()) if x.name == "Monthly day 23")
    i0, i1 = 100, 1500
    r = evaluate(s, sc, np.array([i0]), np.array([i1])).iloc[0]
    p = sc.positions[(sc.positions >= i0) & (sc.positions <= i1)]
    value = (sc.amount / s.values[p]).sum() * s.values[i1]
    assert r.buys == len(p)
    assert r.value == pytest.approx(value)
    assert r.roi == pytest.approx((value / (len(p) * sc.amount) - 1) * 100)


def test_random_walk_has_no_timing_edge():
    prices = {f"T{i}": synthetic(15, seed=i) for i in range(4)}
    ro = rolling_study(prices, ScheduleSpec(), [3], step_days=30)
    days = summarize_rolling(ro)["days"]
    assert days.irr_edge.abs().max() < 1.0  # pure noise stays small


def test_trailing_and_report_agree():
    prices = {"A": synthetic(10, seed=7)}
    spec = ScheduleSpec(monthly_days=[3], multi_days=[], weekly=[], biweekly=[], daily=False, monthly_last=False)
    tr = trailing_study(prices, spec, [("Full", None)])
    sm, hist, ann = classic_report(prices, "Monthly day 03", spec, "2000-01-01")
    assert tr.roi.iloc[0] == pytest.approx(sm["ROI %"].iloc[0])
    assert "COMBINED" in ann


def test_parsers():
    assert parse_tickers("spy, qqq  voo,SPY") == ["SPY", "QQQ", "VOO"]
    assert parse_days("1-3, 23, 40") == [1, 2, 3, 23]
    assert parse_multi("3+23; 1+15; 5") == [(3, 23), (1, 15)]


def test_download_parses_batched_yfinance_frame(monkeypatch):
    import yfinance as yf

    from dca.data import download
    idx = pd.date_range("2024-01-02", periods=5, freq="B", tz="America/New_York")
    cols = pd.MultiIndex.from_product([["AAA", "BAD"], ["Open", "Close"]])
    df = pd.DataFrame(np.c_[np.ones((5, 2)), np.full((5, 2), np.nan)], index=idx, columns=cols)

    class FakeTicker:
        def __init__(self, t):
            pass

        def history(self, **kw):
            return pd.DataFrame()

    monkeypatch.setattr(yf, "download", lambda *a, **k: df)
    monkeypatch.setattr(yf, "Ticker", FakeTicker)
    prices, failed = download(["AAA", "BAD"], "2024-01-01")
    assert list(prices) == ["AAA"] and len(prices["AAA"]) == 5 and prices["AAA"].index.tz is None
    assert failed == ["BAD"]
