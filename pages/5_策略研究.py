"""页面 5：策略研究 —— 双均线回测结果（第 7 周，教育用途）。

红线：不挑选历史最优参数宣称有效；历史表现不外推为未来收益；不构成投资建议。
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from src.analysis import backtest as bt
from src.analysis import market_metrics as mm
from src.ui import data as uidata
from src.ui.filters import sidebar_filters

st.set_page_config(page_title="策略研究", layout="wide")
uidata.require_local_data()
sel = sidebar_filters()
symbol, name = sel["symbol"], sel["name"]

st.title(f"{name}（{symbol}）策略研究：双均线回测")
st.warning(
    "**红线声明**：本页为教学示例。主参数 (5,20) **预先声明、不做挑选**；敏感性结果全表披露、**不选优**。"
    "历史表现不外推为未来收益，不构成任何投资建议。"
)

st.markdown(
    """
**规则**：T 日收盘计算 SMA(5) > SMA(20) → 持有，否则空仓；**T+1 日开盘价**（qfq）成交（防未来函数）；
单边成本 = 佣金 0.03% + 滑点 0.1%。完整口径与敏感性分析见 `reports/backtest/backtest.md`。
"""
)

try:
    price = uidata.load_prices(symbol, adjust="qfq", start=sel["start"], end=sel["end"])
    if price.empty:
        st.warning("所选日期区间内没有行情数据。")
        st.stop()
    o = pd.Series(price["open"].to_numpy(dtype="float64"), index=price["trade_date"].astype(str))
    c = pd.Series(price["close"].to_numpy(dtype="float64"), index=price["trade_date"].astype(str))
    res = bt.run_ma_cross_backtest(o, c, fast=bt.DEFAULT_FAST, slow=bt.DEFAULT_SLOW)
    bh = bt.performance_summary(bt.buy_and_hold_returns(mm._check_close(c)), periods_per_year=res["periods_per_year"])
except Exception as exc:
    st.error(f"回测算失败：{exc}")
    st.stop()


def pct(x):
    return "—" if x is None or pd.isna(x) else f"{x * 100:.2f}%"


st.subheader("主参数 (5,20) vs 买入持有")
t1, t2, t3 = st.columns(3)
t1.metric("策略累计收益", pct(res["total_return"]))
t2.metric("买入持有累计", pct(bh["total_return"]))
t3.metric("交易次数", f"{res['n_trades']}")

show = pd.DataFrame(
    [
        {"指标": "累计收益", "双均线 (5,20)": pct(res["total_return"]), "买入持有": pct(bh["total_return"])},
        {"指标": "年化收益", "双均线 (5,20)": pct(res["annualized_return"]), "买入持有": pct(bh["annualized_return"])},
        {"指标": "年化波动率", "双均线 (5,20)": pct(res["annualized_volatility"]), "买入持有": pct(bh["annualized_volatility"])},
        {"指标": "最大回撤", "双均线 (5,20)": pct(res["max_drawdown"]), "买入持有": pct(bh["max_drawdown"])},
        {"指标": "夏普（rf=0）", "双均线 (5,20)": f"{res['sharpe']:.2f}" if res["sharpe"] is not None else "—", "买入持有": f"{bh['sharpe']:.2f}" if bh["sharpe"] is not None else "—"},
        {"指标": "年化换手率", "双均线 (5,20)": pct(res["turnover_annual"]), "买入持有": "—"},
        {"指标": "持仓占比", "双均线 (5,20)": pct(res["exposure"]), "买入持有": "100%"},
    ]
)
st.dataframe(show, use_container_width=True, hide_index=True)

st.subheader("参数敏感性（全表披露，不选优）")
rows = []
for fast, slow in [(5, 20), (10, 30), (10, 60), (20, 60)]:
    r = bt.run_ma_cross_backtest(o, c, fast=fast, slow=slow)
    rows.append(
        {"(fast, slow)": f"({fast}, {slow})", "累计收益": pct(r["total_return"]),
         "最大回撤": pct(r["max_drawdown"]), "夏普": f"{r['sharpe']:.2f}" if r["sharpe"] is not None else "—",
         "交易次数": r["n_trades"]}
    )
st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

st.caption(
    f"样本 {res['start']} ~ {res['end']}（{res['n_obs']} 个交易日）｜年化因子 {res['periods_per_year']:.1f}｜"
    "信号 T 收盘、T+1 开盘成交｜成本=万3 佣金+0.1% 滑点｜数据来源：新浪财经（AkShare）qfq"
)
st.info("样本内/外切分、成本敏感性、5 家对照见 `reports/backtest/backtest.md`。")
