"""第 7 周：双均线历史回测（教育用途，纯函数）。

规则与防未来函数约定（与 reports/backtest/backtest.md 一致）：
- **信号**：T 日收盘后计算 SMA(fast) > SMA(slow) → 目标仓位 1（持有），否则 0（空仓）；
  SMA 只用截至 T 日的收盘价，不含未来数据。
- **成交**：信号在 **T+1 日开盘价**（qfq）成交；T+1 无数据则不成交（末日信号作废）。
  隔一夜才成交，杜绝"用同一根 K 线的信号与价格"的未来函数。
- **成本**：单边 佣金 `commission` + 滑点 `slippage`（占成交额比例），买卖都收；
  买成交价 ≈ 开盘×(1+滑点)，卖 ≈ 开盘×(1−滑点)，在当日收益中按 |Δ仓位|×(佣金+滑点) 扣减。
- **收益分解**（按收盘价逐日记账，**乘法**分解，可手算核对）：
  ``1+r_t = [1 + s_{t-2}×(open_t/close_{t-1} − 1)] × [1 + s_{t-1}×(close_t/open_t − 1)] − |s_{t-1}−s_{t-2}|×(佣金+滑点)``
  隔夜段（前收→今开）归属"已持有的旧仓位"，日内段（今开→今收）归属"开盘调仓后的新仓位"；
  同仓位零成本时精确望远镜为 ``close_t/close_{t-1} − 1``。
- 信号历史不足（SMA 未形成）的日期按**空仓**处理，不填补、不前值填充。
- 红线：不挑选历史最优参数宣称有效；历史表现不外推为未来收益；不构成投资建议。
"""

from __future__ import annotations

import math
from typing import Any

import pandas as pd

from src.analysis import market_metrics as mm

DEFAULT_FAST = 5
DEFAULT_SLOW = 20
DEFAULT_COMMISSION = 0.0003  # 万 3
DEFAULT_SLIPPAGE = 0.001    # 0.1%


class BacktestError(ValueError):
    """回测输入不合法。"""


def sma(close: pd.Series, window: int) -> pd.Series:
    """简单移动平均（窗口含当日；前 window−1 个点为 NaN）。"""
    c = mm._check_close(close)
    if window < 1:
        raise BacktestError(f"window 至少为 1，收到 {window}")
    out = c.rolling(window=window, min_periods=window).mean()
    out.name = f"sma_{window}"
    return out


def ma_cross_signal(close: pd.Series, fast: int, slow: int) -> pd.Series:
    """双均线信号：SMA(fast) > SMA(slow) → 1（持有），否则 0；SMA 未形成 → 0（空仓）。

    信号值 s_t 在 T 日收盘后确定，**只能用于 T+1 开盘成交**（见模块 docstring）。
    """
    if fast < 1 or slow < 1:
        raise BacktestError(f"fast/slow 至少为 1，收到 {fast}/{slow}")
    if fast >= slow:
        raise BacktestError(f"fast 必须小于 slow，收到 {fast}/{slow}")
    c = mm._check_close(close)
    f = c.rolling(fast, min_periods=fast).mean()
    s = c.rolling(slow, min_periods=slow).mean()
    sig = (f > s).astype("float64")
    sig[f.isna() | s.isna()] = 0.0
    sig.name = "signal"
    return sig


def strategy_returns(
    open_: pd.Series,
    close: pd.Series,
    signal: pd.Series,
    *,
    commission: float = DEFAULT_COMMISSION,
    slippage: float = DEFAULT_SLIPPAGE,
) -> pd.Series:
    """按收益分解公式计算逐日净收益（首日为 0）。

    ``open_``/``close`` 必须与 ``signal`` 同索引（日期升序）。
    """
    o = mm._check_close(open_)
    c = mm._check_close(close)
    sig = pd.to_numeric(signal, errors="coerce").astype("float64")
    if not (o.index.equals(c.index) and c.index.equals(sig.index)):
        raise BacktestError("open/close/signal 索引必须一致")
    if sig.isna().any():
        raise BacktestError("signal 含缺失值（历史不足应记 0 空仓，不填补）")
    if commission < 0 or slippage < 0:
        raise BacktestError("commission/slippage 不能为负")

    cost_rate = commission + slippage
    s = sig.to_numpy()
    ov, cv = o.to_numpy(), c.to_numpy()
    n = len(cv)
    r = [0.0]  # 首日：基准日，无收益
    for t in range(1, n):
        s_prev2 = s[t - 2] if t >= 2 else 0.0  # 开盘调仓前的旧仓位
        s_prev1 = s[t - 1]                    # 今日开盘调仓后的仓位
        grow_overnight = 1.0 + s_prev2 * (ov[t] / cv[t - 1] - 1.0)
        grow_intraday = 1.0 + s_prev1 * (cv[t] / ov[t] - 1.0)
        cost = abs(s_prev1 - s_prev2) * cost_rate
        r.append(grow_overnight * grow_intraday - 1.0 - cost)
    out = pd.Series(r, index=c.index, dtype="float64", name="strategy_return")
    return out


def buy_and_hold_returns(close: pd.Series) -> pd.Series:
    """买入持有日收益 = close_t/close_{t-1} − 1（首日 0）。"""
    c = mm._check_close(close)
    out = c / c.shift(1) - 1.0
    out.iloc[0] = 0.0
    out.name = "bh_return"
    return out


def trades(signal: pd.Series) -> pd.DataFrame:
    """成交明细：每次仓位变化记一行（date, side, position），发生在该日**开盘**。"""
    sig = pd.to_numeric(signal, errors="coerce").astype("float64")
    if sig.isna().any():
        raise BacktestError("signal 含缺失值")
    rows = []
    prev = 0.0
    for date, v in sig.items():
        v = float(v)
        if v != prev:
            rows.append({"date": str(date), "side": "buy" if v > prev else "sell", "position": v})
            prev = v
    return pd.DataFrame(rows, columns=["date", "side", "position"])


def performance_summary(
    returns: pd.Series,
    *,
    periods_per_year: float,
    n_trades: int = 0,
    turnover: float | None = None,
    exposure: float | None = None,
) -> dict[str, Any]:
    """绩效汇总：累计/年化收益、年化波动、最大回撤、夏普(rf=0)、交易次数、换手率、持仓占比。"""
    r = pd.to_numeric(returns, errors="coerce").astype("float64")
    if r.isna().any():
        raise BacktestError("returns 含缺失值")
    if len(r) < 2:
        raise BacktestError("returns 至少 2 个观测")
    if periods_per_year <= 0:
        raise BacktestError("periods_per_year 必须为正")

    equity = (1.0 + r).cumprod()
    total = float(equity.iloc[-1] - 1.0)
    n = len(r)
    years = n / periods_per_year
    ann_ret = float(equity.iloc[-1] ** (1.0 / years) - 1.0) if equity.iloc[-1] > 0 else None
    ann_vol = mm.annualized_volatility(r, periods_per_year)
    mdd = mm.max_drawdown(equity)
    std = float(r.std(ddof=1))
    sharpe = float(r.mean() / std * math.sqrt(periods_per_year)) if std > 0 else None

    return {
        "total_return": total,
        "annualized_return": ann_ret,
        "annualized_volatility": ann_vol,
        "max_drawdown": mdd["max_drawdown"],
        "sharpe": sharpe,
        "n_trades": int(n_trades),
        "turnover_annual": turnover,
        "exposure": exposure,
        "equity": equity,
    }


def run_ma_cross_backtest(
    open_: pd.Series,
    close: pd.Series,
    *,
    fast: int = DEFAULT_FAST,
    slow: int = DEFAULT_SLOW,
    commission: float = DEFAULT_COMMISSION,
    slippage: float = DEFAULT_SLIPPAGE,
    periods_per_year: float | None = None,
) -> dict[str, Any]:
    """一键双均线回测：信号 → T+1 开盘成交 → 收益 → 绩效。

    ``periods_per_year`` 缺省用样本内年化因子（交易日数 ÷ 年数）。
    """
    c = mm._check_close(close)
    o = mm._check_close(open_)
    if not o.index.equals(c.index):
        raise BacktestError("open/close 索引必须一致")
    ppy = periods_per_year or mm.annualization_factor(len(c), c.index[0], c.index[-1])

    sig = ma_cross_signal(c, fast, slow)
    ret = strategy_returns(o, c, sig, commission=commission, slippage=slippage)
    tr = trades(sig)
    n_trades = len(tr)
    years = (len(ret)) / ppy
    turnover = float(sig.diff().abs().sum() / years) if years > 0 else None
    exposure = float(sig.mean())

    summary = performance_summary(
        ret, periods_per_year=ppy, n_trades=n_trades, turnover=turnover, exposure=exposure
    )
    summary.update(
        {
            "fast": fast,
            "slow": slow,
            "commission": commission,
            "slippage": slippage,
            "periods_per_year": ppy,
            "returns": ret,
            "signal": sig,
            "trades": tr,
            "start": str(c.index[0]),
            "end": str(c.index[-1]),
            "n_obs": int(len(c)),
        }
    )
    return summary
