"""页面 4：市场表现 —— 收益、波动、回撤、滚动波动率与沪深300 对比。"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from src.analysis import market_metrics as mm
from src.ui import charts
from src.ui import data as uidata
from src.ui.filters import sidebar_filters

st.set_page_config(page_title="市场表现", layout="wide")
uidata.require_local_data()
sel = sidebar_filters()
symbol, name = sel["symbol"], sel["name"]

st.title(f"{name}（{symbol}）市场表现与风险")
st.caption(
    "口径：前复权（qfq）简单收益率；年化因子=样本交易日÷年数；最大回撤基于净值。"
    "基准=沪深300 价格指数（不含分红，对比略偏向个股）。不构成投资建议。"
)

try:
    mkt = uidata.load_market_summary(symbol, start=sel["start"], end=sel["end"])
    close_df = uidata.load_prices(symbol, adjust="qfq", start=sel["start"], end=sel["end"])
    idx = uidata.load_index_close()
    bench = uidata.load_bench_summary(idx, start=sel["start"], end=sel["end"])
except Exception as exc:
    st.error(f"数据加载失败：{exc}")
    st.stop()

if close_df.empty:
    st.warning("所选日期区间内没有行情数据，请调整侧边栏日期区间。")
    st.stop()

dates = close_df["trade_date"].astype(str)
c1, c2, c3, c4 = st.columns(4)
c1.metric("累计收益", f"{mkt['total_return'] * 100:.2f}%")
c2.metric("年化波动率", f"{mkt['annualized_volatility'] * 100:.2f}%" if mkt["annualized_volatility"] is not None else "—")
c3.metric("最大回撤", f"{mkt['max_drawdown'] * 100:.2f}%" if mkt["max_drawdown"] is not None else "—")
c4.metric(
    "回撤峰→谷",
    "—" if mkt["max_drawdown_peak"] is None else f"{mkt['max_drawdown_peak']} → {mkt['max_drawdown_trough']}",
)
st.caption(
    f"样本 {mkt['start']} ~ {mkt['end']}（{mkt['n_obs']} 个交易日）｜年化因子 {mkt['annualization_factor']:.1f}｜"
    f"收复日：{mkt['max_drawdown_recovery'] or '未收复'}｜数据来源：新浪财经（AkShare）"
)

tab1, tab2, tab3, tab4 = st.tabs(["累计收益 vs 基准", "回撤", "滚动波动率", "月度/年度收益"])

with tab1:
    cum = mkt["cumulative_returns"]
    bench_aligned = idx.reindex(dates.to_numpy())
    if len(bench_aligned) > 1 and bench_aligned.notna().all():
        bench_cum = bench_aligned / bench_aligned.iloc[0] - 1.0
        fig = charts.cumulative_return_line(dates, cum, bench=bench_cum)
    else:
        fig = charts.cumulative_return_line(dates, cum)
    st.plotly_chart(fig, use_container_width=True)
    st.markdown(
        f"**计算**：区间个股累计 {cum.iloc[-1] * 100:.2f}%，沪深300 同期累计 {bench['total_return'] * 100:.2f}%（"
        f"基准区间 {bench['start']} ~ {bench['end']}）。"
    )

with tab2:
    wealth_s = pd.Series(mkt["wealth"].to_numpy(), index=dates.to_numpy())
    running = wealth_s.cummax()
    dd = wealth_s / running - 1.0
    fig = charts.drawdown_area(pd.Series(dates.to_numpy()), pd.Series(dd.to_numpy()))
    st.plotly_chart(fig, use_container_width=True)
    st.caption("回撤 = 净值/历史最高净值 − 1；净值 = close/close₀（区间起点=1）。")

with tab3:
    rv = mkt["rolling_volatility"]
    fig = charts.rolling_vol_line(dates, {str(w): rv[w] for w in (20, 60)})
    st.plotly_chart(fig, use_container_width=True)
    st.caption("窗口未满的点为空（不是 0）；20/60 交易日约为 1 个月 / 1 个季度。")

with tab4:
    monthly = mkt["monthly_returns"]
    yearly = mkt["yearly_returns"]
    fig = charts.returns_bar(pd.Series(monthly.index), monthly, title="月度收益率（%）")
    st.plotly_chart(fig, use_container_width=True)
    fig2 = charts.returns_bar(pd.Series(yearly.index), yearly, title="年度收益率（%，末期为 YTD）")
    st.plotly_chart(fig2, use_container_width=True)
    st.caption("月/年收益 = 期末最后交易日收盘 / 上期末收盘 − 1；涨红跌绿（A 股惯例）。")
