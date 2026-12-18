"""双均线回测单元测试：小样本手工核对 + 防未来函数断言。"""

from __future__ import annotations

import pandas as pd
import pytest

from src.analysis import backtest as bt


def series(values: list[float], dates: list[str] | None = None) -> pd.Series:
    if dates is None:
        dates = [f"2024-01-{d:02d}" for d in range(2, 2 + len(values))]
    return pd.Series(values, index=dates, dtype="float64")


# ---------------------------------------------------------------- 基础构件


def test_sma_hand_example():
    s = series([1.0, 2.0, 3.0, 4.0])
    out = bt.sma(s, 3)
    assert pd.isna(out.iloc[0]) and pd.isna(out.iloc[1])
    assert out.iloc[2] == pytest.approx(2.0)  # (1+2+3)/3
    assert out.iloc[3] == pytest.approx(3.0)


def test_ma_cross_signal_timing_no_lookahead():
    # 慢线 3、快线 2：上升段金叉只会在交叉日**收盘后**才给出信号
    close = series([10.0, 10.0, 10.0, 12.0, 14.0, 16.0])
    sig = bt.ma_cross_signal(close, fast=2, slow=3)
    # d0-d2 平盘：快线=慢线 → 0；d3 收盘后：SMA2(11) > SMA3(10.67) → 1
    assert list(sig) == [0.0, 0.0, 0.0, 1.0, 1.0, 1.0]


def test_ma_cross_signal_rejects_bad_windows():
    s = series([1.0, 2.0, 3.0])
    with pytest.raises(bt.BacktestError, match="fast"):
        bt.ma_cross_signal(s, fast=3, slow=3)
    with pytest.raises(bt.BacktestError):
        bt.ma_cross_signal(s, fast=0, slow=3)


# ---------------------------------------------------------------- 收益分解（手工核对）


def test_strategy_returns_hand_example():
    # 日期 d0..d3；signal: [0, 1, 1, 1] → 在 d2 开盘（open2=105）买入
    days = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
    open_ = series([99.0, 101.0, 105.0, 110.0], days)
    close = series([100.0, 100.0, 110.0, 121.0], days)
    sig = series([0.0, 1.0, 1.0, 1.0], days)
    r = bt.strategy_returns(open_, close, sig, commission=0.0003, slippage=0.001)

    cost = 0.0013  # 买一次：|1-0|×(0.0003+0.001)
    assert r.iloc[0] == 0.0
    assert r.iloc[1] == 0.0                      # s_{-1}=0, s_0=0：空仓
    # d2：隔夜 0×… + 日内 1×(110/105−1) − 成本
    assert r.iloc[2] == pytest.approx(110 / 105 - 1 - cost)
    # d3：隔夜 1×(110/110−1) + 日内 1×(121/110−1) − 0
    assert r.iloc[3] == pytest.approx(0.0 + (121 / 110 - 1))


def test_zero_cost_constant_position_telescopes_to_buy_and_hold():
    """满仓零成本时：除首日（策略 open₁ 入场 vs 买入持有 close₀ 基准，差一个隔夜跳空）外，
    隔夜段+日内段逐日望远镜式抵消，等价于买入持有。"""
    close = series([100.0, 110.0, 99.0, 120.0, 80.0])
    open_ = series([99.0, 105.0, 100.0, 101.0, 95.0])
    sig = series([1.0, 1.0, 1.0, 1.0, 1.0])
    r = bt.strategy_returns(open_, close, sig, commission=0.0, slippage=0.0)
    bh = bt.buy_and_hold_returns(close)
    # 首日：1×(close1/open1 − 1)
    assert r.iloc[1] == pytest.approx(close.iloc[1] / open_.iloc[1] - 1)
    # 其后逐日 == 买入持有（(open_t/close_{t-1}) + (close_t/open_t) 抵消为 close_t/close_{t-1}）
    assert list(r.iloc[2:]) == pytest.approx(list(bh.iloc[2:]))


def test_no_lookahead_truncated_series_gives_identical_prefix():
    """防未来函数硬断言：把 T+1 之后的价格全部改掉，T 日及以前的收益必须逐日不变。"""
    open_ = series([100.0, 101.0, 102.0, 103.0, 104.0])
    close = series([101.0, 102.0, 103.0, 104.0, 105.0])
    sig = series([0.0, 1.0, 1.0, 0.0, 1.0])

    open2 = open_.copy()
    close2 = close.copy()
    open2.iloc[3:] = 999.0     # 未来价格全改
    close2.iloc[3:] = 1.0

    r1 = bt.strategy_returns(open_, close, sig)
    r2 = bt.strategy_returns(open2, close2, sig)
    assert list(r1.iloc[:3]) == pytest.approx(list(r2.iloc[:3]))  # 截断点之前完全一致


# ---------------------------------------------------------------- 绩效与一键回测


def test_trades_and_performance_summary_hand_example():
    days = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
    sig = series([0.0, 1.0, 1.0, 0.0], days)
    tr = bt.trades(sig)
    assert len(tr) == 2
    assert tr.iloc[0]["side"] == "buy" and tr.iloc[0]["date"] == days[1]
    assert tr.iloc[1]["side"] == "sell" and tr.iloc[1]["date"] == days[3]

    ret = series([0.0, 0.1, -0.05], days[:3])
    s = bt.performance_summary(ret, periods_per_year=250.0, n_trades=2)
    assert s["total_return"] == pytest.approx(1.1 * 0.95 - 1)  # 4.5%
    assert s["n_trades"] == 2
    # 净值 [1.0, 1.1, 1.045]：回撤 = 1.045/1.1 − 1 = −5%
    assert s["max_drawdown"] == pytest.approx(1.045 / 1.1 - 1)


def test_run_ma_cross_backtest_smoke_and_edges():
    dates = [f"2024-01-{d:02d}" for d in range(2, 2 + 12)]
    close = series([10, 10, 10, 12, 14, 16, 15, 13, 11, 9, 8, 8], dates)
    open_ = close - 0.5
    out = bt.run_ma_cross_backtest(open_, close, fast=2, slow=3, periods_per_year=250.0)
    assert out["fast"] == 2 and out["n_obs"] == 12
    assert "total_return" in out and "sharpe" in out
    assert len(out["returns"]) == 12 and out["returns"].iloc[0] == 0.0

    with pytest.raises(bt.BacktestError):
        bt.run_ma_cross_backtest(open_, close, fast=5, slow=2)
