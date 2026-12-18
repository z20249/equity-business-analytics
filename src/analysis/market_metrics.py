"""第 4 周：市场表现与风险指标（纯函数 + 表级计算）。

口径总则（与 docs/market_metric_definitions.md 一致）：
- 价格序列一律用**前复权收盘价**（``adjust='qfq'``）；基准指数为价格指数（不含分红，对比有偏，见口径文档）；
- 收益率一律**简单收益率**（``close_t / close_{t-1} - 1``），不用对数收益；
- 月/年收益取该期**最后一个交易日**收盘价相对上期末收盘价的变化（2026 年即 YTD）；
- 年化因子 = 样本内交易日数 ÷ 年数（年数 = (末日 − 首日).days / 365.25），
  波动率年化 = 日收益标准差(ddof=1) × √年化因子；不用美股 252；
- 最大回撤基于净值 ``close / close[0]``：min(净值 / 历史最高净值 − 1)，输出幅度 + 峰/谷日期；
- 边界规则：空序列 / 非正价格 / 重复日期 → ``ValueError``（绝不静默修补）；
  观测数不足的统计量 → ``None``；**不填补缺失、不填 0**。
"""

from __future__ import annotations

import math
from typing import Any, Literal

import pandas as pd

# 表级输出的汇总指标键（顺序固定）
SUMMARY_METRIC_KEYS: tuple[str, ...] = (
    "n_obs",
    "start",
    "end",
    "annualization_factor",
    "total_return",
    "annualized_volatility",
    "max_drawdown",
    "max_drawdown_peak",
    "max_drawdown_trough",
    "max_drawdown_recovery",
    "max_drawdown_duration_days",
)

ROLLING_WINDOWS: tuple[int, ...] = (20, 60)


# ---------------------------------------------------------------- 输入校验


def _check_close(close: Any) -> pd.Series:
    """校验收盘价序列：转 float64、日期可解析、升序唯一、无缺失、全部 > 0。"""
    if not isinstance(close, pd.Series):
        raise ValueError(f"close 必须是 pandas.Series，收到 {type(close).__name__}")
    if close.empty:
        raise ValueError("close 为空，无法计算市场指标")
    values = pd.to_numeric(close, errors="coerce")
    if values.isna().any():
        raise ValueError(f"close 含 {int(values.isna().sum())} 个缺失/非数字值（不填补）")
    if (values <= 0).any():
        raise ValueError(f"close 含 {int((values <= 0).sum())} 个非正价格")
    parsed = pd.to_datetime(pd.Index(close.index), errors="coerce")
    if parsed.isna().any():
        raise ValueError("close 的索引（日期）无法解析")
    if parsed.has_duplicates:
        raise ValueError("close 的日期索引存在重复")
    order = parsed.argsort()
    if list(order) != list(range(len(parsed))):
        raise ValueError("close 必须按日期升序排列")
    out = pd.Series(
        values.to_numpy(dtype="float64"),
        index=pd.Index(parsed.strftime("%Y-%m-%d")),
        name="close",
    )
    return out


def _check_returns(returns: Any, name: str = "returns") -> pd.Series:
    """校验收益率序列：转 float64；允许 NaN（如首日收益），但不允许 inf。"""
    if not isinstance(returns, pd.Series):
        raise ValueError(f"{name} 必须是 pandas.Series，收到 {type(returns).__name__}")
    values = pd.to_numeric(returns, errors="coerce").astype("float64")
    finite = values.dropna()
    if not finite.apply(math.isfinite).all():
        raise ValueError(f"{name} 含 inf/NaN 以外的非法值")
    return values


# ---------------------------------------------------------------- 收益率


def daily_returns(close: pd.Series) -> pd.Series:
    """日简单收益 = close_t / close_{t-1} − 1；首个交易日为 NaN。"""
    c = _check_close(close)
    out = c / c.shift(1) - 1.0
    out.name = "daily_return"
    return out


def wealth_index(close: pd.Series) -> pd.Series:
    """净值 = close / close[0]（首日 = 1.0）。"""
    c = _check_close(close)
    out = c / float(c.iloc[0])
    out.name = "wealth"
    return out


def cumulative_returns(close: pd.Series) -> pd.Series:
    """累计收益 = close / close[0] − 1（首日 = 0.0）。"""
    out = wealth_index(close) - 1.0
    out.name = "cumulative_return"
    return out


def period_end_returns(close: pd.Series, period: Literal["month", "year"]) -> pd.Series:
    """期间收益：该期**最后一个交易日**收盘价 / 上期最后一个交易日收盘价 − 1。

    ``period='month'`` 返回 ``YYYY-MM`` 索引（当月相对上月末）；
    ``period='year'`` 返回 ``YYYY`` 索引（当年相对上年末，最后一期即 YTD）。
    窗口内首个期间无上期基期 → NaN（不填补）。
    """
    c = _check_close(close)
    if period not in ("month", "year"):
        raise ValueError(f"period 只能是 'month'/'year'，收到 {period!r}")
    ts = pd.to_datetime(pd.Index(c.index))
    if period == "year":
        keys = [f"{y}" for y in ts.year]
    else:
        keys = [f"{y}-{m:02d}" for y, m in zip(ts.year, ts.month)]
    ends = pd.Series(c.to_numpy(), index=keys).groupby(level=0).last().sort_index()
    out = ends / ends.shift(1) - 1.0
    out.name = f"{period}_return"
    return out


def interval_return(close: pd.Series, start: str, end: str) -> dict[str, Any]:
    """区间收益 = 窗口内**首个交易日**收盘 → **最后一个交易日**收盘（闭区间）。

    与 ``period_end_returns`` 的「上年末→上年末」年收益口径不同（窗口起点差一天），
    对应第 2 周 ``two_company_period_return`` SQL 的窗口语义，用于交叉核对。
    窗口内交易日 < 2 → 报错；窗口内无数据 → 报错。
    """
    c = _check_close(close)
    start_s, end_s = str(start), str(end)
    if start_s > end_s:
        raise ValueError(f"区间非法：{start_s} ~ {end_s}")
    window = c.loc[(c.index >= start_s) & (c.index <= end_s)]
    if len(window) < 2:
        raise ValueError(f"区间 {start_s} ~ {end_s} 内交易日不足 2 天（实际 {len(window)}）")
    first_date, first_close = str(window.index[0]), float(window.iloc[0])
    last_date, last_close = str(window.index[-1]), float(window.iloc[-1])
    return {
        "start": first_date,
        "end": last_date,
        "start_close": first_close,
        "end_close": last_close,
        "n_trading_days": int(len(window)),
        "return": last_close / first_close - 1.0,
    }


# ---------------------------------------------------------------- 风险指标


def annualization_factor(n_obs: int, start: str, end: str) -> float:
    """年化因子 = 样本内交易日数 ÷ 年数；年数 = (end − start).days / 365.25。"""
    if n_obs < 2:
        raise ValueError(f"n_obs 至少为 2，收到 {n_obs}")
    start_ts = pd.Timestamp(str(start))
    end_ts = pd.Timestamp(str(end))
    days = (end_ts - start_ts).days
    if days <= 0:
        raise ValueError(f"样本区间非法：{start} ~ {end}")
    return n_obs / (days / 365.25)


def annualized_volatility(returns: pd.Series, periods_per_year: float) -> float | None:
    """年化波动率 = 日收益标准差(ddof=1) × √年化因子；有效观测 < 2 → None。"""
    r = _check_returns(returns)
    finite = r.dropna()
    if len(finite) < 2:
        return None
    if periods_per_year <= 0:
        raise ValueError(f"periods_per_year 必须为正，收到 {periods_per_year}")
    return float(finite.std(ddof=1) * math.sqrt(periods_per_year))


def rolling_volatility(returns: pd.Series, window: int, periods_per_year: float) -> pd.Series:
    """滚动年化波动率：窗口内日收益标准差(ddof=1) × √年化因子；前 window−1 个点为 NaN。"""
    r = _check_returns(returns)
    if window < 2:
        raise ValueError(f"window 至少为 2，收到 {window}")
    if periods_per_year <= 0:
        raise ValueError(f"periods_per_year 必须为正，收到 {periods_per_year}")
    out = r.rolling(window=window, min_periods=window).std(ddof=1) * math.sqrt(periods_per_year)
    out.name = f"rolling_vol_{window}"
    return out


def max_drawdown(close: pd.Series) -> dict[str, Any]:
    """最大回撤 = min(净值 / 历史最高净值 − 1)（≤ 0）。

    返回 ``{"max_drawdown", "peak_date", "trough_date", "recovery_date", "duration_days"}``：
    - ``peak_date``：谷底之前净值创出该高的最近日期；
    - ``recovery_date``：谷底之后净值收复该高的首个日期（未收复 → None）；
    - ``duration_days``：峰值 → 收复日（或样本末日）的日历天数。
    """
    c = _check_close(close)
    if len(c) < 2:
        return {
            "max_drawdown": None,
            "peak_date": None,
            "trough_date": None,
            "recovery_date": None,
            "duration_days": None,
        }
    wealth = wealth_index(c)
    running = wealth.cummax()
    dd = wealth / running - 1.0
    trough_date = dd.idxmin()
    max_dd = float(dd.loc[trough_date])
    if max_dd == 0.0:
        # 从未回撤（净值单调不减）：峰值=谷底=样本末日，无收复概念
        return {
            "max_drawdown": 0.0,
            "peak_date": str(c.index[-1]),
            "trough_date": str(c.index[-1]),
            "recovery_date": None,
            "duration_days": 0,
        }
    peak_value = float(running.loc[trough_date])
    before = wealth.loc[:trough_date]
    peak_date = before[before >= peak_value - 1e-12].index[-1]
    after = wealth.loc[trough_date:]
    recovered = after[(after.index > trough_date) & (after >= peak_value - 1e-12)]
    recovery_date = recovered.index[0] if len(recovered) > 0 else None
    end_date = recovery_date if recovery_date is not None else c.index[-1]
    duration = (pd.Timestamp(end_date) - pd.Timestamp(peak_date)).days
    return {
        "max_drawdown": max_dd,
        "peak_date": str(peak_date),
        "trough_date": str(trough_date),
        "recovery_date": str(recovery_date) if recovery_date is not None else None,
        "duration_days": int(duration),
    }


# ---------------------------------------------------------------- 与基准对比


def aligned_returns(stock_close: pd.Series, bench_close: pd.Series) -> tuple[pd.Series, pd.Series]:
    """按共同交易日对齐两段收盘价（inner join，日期升序）。"""
    s = _check_close(stock_close)
    b = _check_close(bench_close)
    common = s.index.intersection(b.index)
    if len(common) < 2:
        raise ValueError("个股与基准的共同交易日不足 2 天，无法对比")
    common = common.sort_values()
    return s.loc[common], b.loc[common]


def excess_daily_returns(stock_returns: pd.Series, bench_returns: pd.Series) -> pd.Series:
    """日超额收益 = 个股日收益 − 基准日收益（按共同日期对齐，首日 NaN 对齐后剔除再减）。"""
    s = _check_returns(stock_returns, "stock_returns")
    b = _check_returns(bench_returns, "bench_returns")
    frame = pd.DataFrame({"s": s, "b": b}).dropna()
    if frame.empty:
        raise ValueError("对齐后没有共同的有效收益观测")
    out = frame["s"] - frame["b"]
    out.name = "excess_daily_return"
    return out


def cumulative_excess_returns(stock_returns: pd.Series, bench_returns: pd.Series) -> pd.Series:
    """累计超额收益 = (1+个股累计) / (1+基准累计) − 1（几何超额，起点 0）。"""
    ex = excess_daily_returns(stock_returns, bench_returns)
    out = (1.0 + ex).cumprod() - 1.0
    out.name = "cumulative_excess_return"
    return out


# ---------------------------------------------------------------- 表级计算


def compute_market_metrics(close: pd.Series, *, periods_per_year: float) -> dict[str, Any]:
    """对单段收盘价序列计算全套市场指标（收益/累计/波动/回撤/滚动）。"""
    c = _check_close(close)
    ret = daily_returns(c)
    mdd = max_drawdown(c)
    factor = periods_per_year
    return {
        "close": c,
        "daily_returns": ret,
        "monthly_returns": period_end_returns(c, "month"),
        "yearly_returns": period_end_returns(c, "year"),
        "wealth": wealth_index(c),
        "cumulative_returns": cumulative_returns(c),
        "rolling_volatility": {w: rolling_volatility(ret, w, factor) for w in ROLLING_WINDOWS},
        "n_obs": int(len(c)),
        "start": str(c.index[0]),
        "end": str(c.index[-1]),
        "annualization_factor": float(factor),
        "total_return": float(c.iloc[-1] / c.iloc[0] - 1.0),
        "annualized_volatility": annualized_volatility(ret, factor),
        "max_drawdown": mdd["max_drawdown"],
        "max_drawdown_peak": mdd["peak_date"],
        "max_drawdown_trough": mdd["trough_date"],
        "max_drawdown_recovery": mdd["recovery_date"],
        "max_drawdown_duration_days": mdd["duration_days"],
    }
