"""市场指标单元测试：小样本手工核对（不访问网络、不读取真实数据）。

每个核心指标都用手算数字断言，口径见 docs/market_metric_definitions.md。
"""

from __future__ import annotations

import math

import pandas as pd
import pytest

from src.analysis import market_metrics as mm


def series(values: list[float], dates: list[str]) -> pd.Series:
    return pd.Series(values, index=dates, dtype="float64")


D6 = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08", "2024-01-09"]


# ---------------------------------------------------------------- 收益率


def test_daily_returns_hand_example():
    s = series([100.0, 110.0, 99.0], ["2024-01-02", "2024-01-03", "2024-01-04"])
    r = mm.daily_returns(s)
    assert pd.isna(r.iloc[0])
    assert r.iloc[1] == pytest.approx(0.10)   # 110/100 - 1
    assert r.iloc[2] == pytest.approx(-0.10)  # 99/110 - 1


def test_wealth_and_cumulative_returns_hand_example():
    s = series([100.0, 150.0, 75.0], ["2024-01-02", "2024-01-03", "2024-01-04"])
    w = mm.wealth_index(s)
    c = mm.cumulative_returns(s)
    assert list(w) == pytest.approx([1.0, 1.5, 0.75])
    assert list(c) == pytest.approx([0.0, 0.5, -0.25])


def test_period_end_returns_month_and_year_hand_example():
    # 期末收盘：2024-12=100, 2025-01=110, 2025-02=99, 2025-12=120, 2026-01=132
    s = series(
        [100.0, 110.0, 99.0, 120.0, 132.0],
        ["2024-12-31", "2025-01-31", "2025-02-28", "2025-12-31", "2026-01-30"],
    )
    mr = mm.period_end_returns(s, "month")
    assert pd.isna(mr["2024-12"])
    assert mr["2025-01"] == pytest.approx(0.10)                    # 110/100 - 1
    assert mr["2025-02"] == pytest.approx(-0.10)                   # 99/110 - 1
    assert mr["2025-12"] == pytest.approx(120 / 99 - 1)            # 上个有数据的期末
    assert mr["2026-01"] == pytest.approx(132 / 120 - 1)

    yr = mm.period_end_returns(s, "year")
    assert pd.isna(yr["2024"])
    assert yr["2025"] == pytest.approx(0.20)   # 120/100 - 1（上年末 → 年末）
    assert yr["2026"] == pytest.approx(0.10)   # 132/120 - 1（YTD）


def test_interval_return_matches_sql_window_semantics():
    # SQL 窗口语义：窗口内首日收盘 → 末日收盘（不是上年末 → 年末）
    s = series([100.0, 105.0, 110.0, 104.5], ["2024-12-31", "2025-01-02", "2025-06-30", "2025-12-31"])
    res = mm.interval_return(s, "2025-01-02", "2025-12-31")
    assert res["start"] == "2025-01-02" and res["end"] == "2025-12-31"
    assert res["n_trading_days"] == 3
    assert res["return"] == pytest.approx(104.5 / 105.0 - 1)
    # 与年收益（上年末 → 年末）不同：104.5/100-1 vs 104.5/105-1
    assert mm.interval_return(s, "2024-12-31", "2025-12-31")["return"] == pytest.approx(0.045)


# ---------------------------------------------------------------- 风险指标


def test_annualized_volatility_hand_example():
    # r = [0, 0.1]：std(ddof=1) = 0.1/√2；×√250 = 0.1×√125
    r = series([0.0, 0.1], ["2024-01-02", "2024-01-03"])
    expected = 0.1 * math.sqrt(125.0)
    assert mm.annualized_volatility(r, 250.0) == pytest.approx(expected)
    assert mm.annualized_volatility(series([0.1], ["2024-01-02"]), 250.0) is None
    assert mm.annualized_volatility(series([float("nan"), float("nan")], D6[:2]), 250.0) is None


def test_rolling_volatility_hand_example():
    r = series([0.1, -0.1, 0.1], ["2024-01-02", "2024-01-03", "2024-01-04"])
    rv = mm.rolling_volatility(r, window=2, periods_per_year=250.0)
    assert pd.isna(rv.iloc[0])
    # 窗口 [0.1, -0.1]：std(ddof=1) = 0.1×√2；×√250
    assert rv.iloc[1] == pytest.approx(0.1 * math.sqrt(2.0) * math.sqrt(250.0))
    assert rv.iloc[2] == pytest.approx(0.1 * math.sqrt(2.0) * math.sqrt(250.0))


def test_annualization_factor_hand_example():
    # 365 个观测、2024-01-01~2025-01-01（366 天，2024 闰年）→ 365 / (366/365.25)
    f = mm.annualization_factor(365, "2024-01-01", "2025-01-01")
    assert f == pytest.approx(365 * 365.25 / 366.0)
    with pytest.raises(ValueError):
        mm.annualization_factor(1, "2024-01-01", "2025-01-01")
    with pytest.raises(ValueError):
        mm.annualization_factor(10, "2025-01-01", "2024-01-01")


def test_max_drawdown_hand_example():
    # 净值 100→120→90→110→80→100：最大回撤 = 80/120 - 1 = -33.33%
    s = series([100.0, 120.0, 90.0, 110.0, 80.0, 100.0], D6)
    m = mm.max_drawdown(s)
    assert m["max_drawdown"] == pytest.approx(-1 / 3)
    assert m["peak_date"] == "2024-01-03"      # 120
    assert m["trough_date"] == "2024-01-08"    # 80
    assert m["recovery_date"] is None          # 100 < 120，未收复
    assert m["duration_days"] == 6             # 01-03 → 01-09（样本末日）


def test_max_drawdown_recovered():
    # 100→120→90→130：回撤 = 90/120-1 = -25%，第 4 天收复
    s = series([100.0, 120.0, 90.0, 130.0], ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])
    m = mm.max_drawdown(s)
    assert m["max_drawdown"] == pytest.approx(-0.25)
    assert m["peak_date"] == "2024-01-03"
    assert m["trough_date"] == "2024-01-04"
    assert m["recovery_date"] == "2024-01-05"
    assert m["duration_days"] == 2             # 01-03 → 01-05


def test_max_drawdown_no_drawdown():
    s = series([100.0, 110.0], ["2024-01-02", "2024-01-03"])
    m = mm.max_drawdown(s)
    assert m["max_drawdown"] == 0.0
    assert m["peak_date"] == m["trough_date"] == "2024-01-03"
    assert m["recovery_date"] is None
    assert m["duration_days"] == 0


# ---------------------------------------------------------------- 超额收益


def test_excess_and_cumulative_excess_hand_example():
    s = series([float("nan"), 0.10, 0.00], ["2024-01-02", "2024-01-03", "2024-01-04"])
    b = series([float("nan"), 0.05, 0.05], ["2024-01-02", "2024-01-03", "2024-01-04"])
    ex = mm.excess_daily_returns(s, b)
    assert list(ex) == pytest.approx([0.05, -0.05])
    cum = mm.cumulative_excess_returns(s, b)
    assert list(cum) == pytest.approx([0.05, 1.05 * 0.95 - 1])  # 0.05, -0.0025


# ---------------------------------------------------------------- 表级与边界


def test_compute_market_metrics_bundle():
    s = series([100.0, 120.0, 90.0, 110.0, 80.0, 100.0], D6)
    out = mm.compute_market_metrics(s, periods_per_year=242.0)
    assert out["n_obs"] == 6 and out["start"] == "2024-01-02" and out["end"] == "2024-01-09"
    assert out["total_return"] == pytest.approx(0.0)
    assert out["max_drawdown"] == pytest.approx(-1 / 3)
    assert set(out["rolling_volatility"]) == {20, 60}
    assert out["annualization_factor"] == 242.0


def test_empty_non_positive_unsorted_duplicate_raise():
    with pytest.raises(ValueError, match="为空"):
        mm.daily_returns(pd.Series([], dtype="float64"))
    with pytest.raises(ValueError, match="非正"):
        mm.daily_returns(series([100.0, -1.0], D6[:2]))
    with pytest.raises(ValueError, match="升序"):
        mm.daily_returns(series([100.0, 90.0, 95.0], ["2024-01-04", "2024-01-02", "2024-01-03"]))
    with pytest.raises(ValueError, match="重复"):
        mm.daily_returns(series([100.0, 90.0], ["2024-01-02", "2024-01-02"]))
    with pytest.raises(ValueError, match="缺失"):
        mm.daily_returns(series([100.0, float("nan")], D6[:2]))


def test_single_observation_max_drawdown_is_none():
    m = mm.max_drawdown(series([100.0], ["2024-01-02"]))
    assert m["max_drawdown"] is None and m["duration_days"] is None


def test_check_close_normalizes_datetime_index():
    s = pd.Series([100.0, 101.0], index=pd.to_datetime(["2024-01-02", "2024-01-03"]))
    out = mm.daily_returns(s)
    assert list(out.index) == ["2024-01-02", "2024-01-03"]
