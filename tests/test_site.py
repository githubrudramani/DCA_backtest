"""The website's JavaScript engine must give the same numbers as the Python engine."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_data import encode  # noqa: E402

from dca.engine import ScheduleSpec, classic_report, rolling_study, summarize_rolling, trailing_study  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def series(seed, years=12, start="2008-01-02"):
    rng = np.random.default_rng(seed)
    d = pd.bdate_range(start, periods=261 * years)
    d = d[np.arange(len(d)) % 29 != 28]
    s = pd.Series(50 * np.exp(np.cumsum(rng.normal(0.0005, 0.02, len(d)))), index=d)
    return s.map(lambda v: float(f"{v:.6g}"))  # same rounding as the site's data files


def test_js_engine_matches_python(tmp_path):
    prices = {"AAA": series(1), "BBB": series(2, years=9, start="2011-03-01")}
    for t, s in prices.items():
        (tmp_path / f"{t}.json").write_text(json.dumps(encode(t, s)))
    spec = ScheduleSpec(multi_days=[(3, 23)])
    job = {"tickers": list(prices),
           "spec": {"annualBudget": 1200, "monthlyDays": list(range(1, 32)), "monthlyLast": True, "multiDays": [[3, 23]],
                    "weekly": ["Mon", "Tue", "Wed", "Thu", "Fri"], "biweekly": ["Mon", "Tue", "Wed", "Thu", "Fri"], "daily": True},
           "trailing": [{"label": "Full", "full": True}, {"label": "5y", "years": 5}, {"label": "Since", "from": "2012-06-01"}],
           "rolling": {"years": [2, 5], "step": 21},
           "report": {"schedule": "Monthly day 23", "from": "2009-01-01", "to": "2018-12-31"}}
    (tmp_path / "job.json").write_text(json.dumps(job))
    out = json.loads(subprocess.run(["node", str(ROOT / "tests" / "js_run.cjs"), str(tmp_path), str(tmp_path / "job.json")],
                                    capture_output=True, text=True, check=True).stdout)

    py = trailing_study(prices, spec, [("Full", None), ("5y", None), ("Since", "2012-06-01")])
    m = py.merge(pd.DataFrame(out["trailing"]), on=["ticker", "window", "schedule"], suffixes=("_py", "_js"))
    assert len(m) == len(py) == len(out["trailing"])
    for c in ["buys", "value", "roi", "irr", "worst_underwater"]:
        assert np.allclose(m[c + "_py"], m[c + "_js"], rtol=1e-9, atol=1e-7, equal_nan=True), c

    summ = summarize_rolling(rolling_study(prices, spec, [2, 5], 21), "Monthly day 03")
    md = summ["days"].merge(pd.DataFrame(out["rolling"]["days"]), on=["window", "day"], suffixes=("_py", "_js"))
    assert len(md) == len(summ["days"])
    for c in ["irr_edge", "roi_edge", "avg_rank", "beat_median_pct"]:
        assert np.allclose(md[c + "_py"], md[c + "_js"], atol=1e-7), c
    ms = summ["schedules"].merge(pd.DataFrame(out["rolling"]["schedules"]), on=["window", "schedule"], suffixes=("_py", "_js"))
    assert len(ms) == len(summ["schedules"]) and np.allclose(ms.irr_edge_py, ms.irr_edge_js, atol=1e-7)

    sm, _, ann = classic_report(prices, "Monthly day 23", spec, "2009-01-01", "2018-12-31")
    js = pd.DataFrame(out["report"]["rows"]).set_index("Ticker")
    assert np.allclose(sm.set_index("Ticker")["Value now"], js["Value now"].reindex(sm.Ticker), rtol=1e-9)
