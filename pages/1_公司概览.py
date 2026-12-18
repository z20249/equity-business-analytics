"""页面 1：公司概览 —— 主数据、最新行情、核心指标快照。"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from src.ui import charts
from src.ui import data as uidata
from src.ui.filters import sidebar_filters

st.set_page_config(page_title="公司概览", layout="wide")
uidata.require_local_data()
sel = sidebar_filters()
symbol, name = sel["symbol"], sel["name"]

st.title(f"{name}（{symbol}）公司概览")

try:
    companies = uidata.load_companies()
    row = companies[companies["symbol"] == symbol].iloc[0]
    price_none = uidata.load_prices(symbol, adjust="none", start=sel["start"], end=sel["end"])
    price_qfq = uidata.load_prices(symbol, adjust="qfq", start=sel["start"], end=sel["end"])
except Exception as exc:  # 可读错误，不裸抛
    st.error(f"数据加载失败：{exc}")
    st.stop()

if price_none.empty or price_qfq.empty:
    st.warning("所选日期区间内没有行情数据，请调整侧边栏日期区间。")
    st.stop()

c1, c2, c3, c4 = st.columns(4)
last = price_none.iloc[-1]
prev = price_none.iloc[-2] if len(price_none) > 1 else None
chg = (float(last["close"]) / float(prev["close"]) - 1.0) if prev is not None else None
c1.metric("最新收盘（不复权，元）", f"{last['close']:.2f}", None if chg is None else f"{chg * 100:.2f}%")
c2.metric("区间最高（不复权，元）", f"{price_none['high'].max():.2f}")
c3.metric("区间最低（不复权，元）", f"{price_none['low'].min():.2f}")
c4.metric("区间成交额（亿元）", f"{price_none['amount'].sum() / 1e8:.1f}" if price_none['amount'].notna().any() else "—")

st.markdown(
    f"**事实**：{name}（{symbol}.{row['exchange']}），角色：{row['role']}（research=研究标的 / peer=可比公司）。"
    f"行情区间 {price_qfq['trade_date'].iloc[0]} ~ {price_qfq['trade_date'].iloc[-1]}，共 {len(price_qfq)} 个交易日。"
)

tab1, tab2 = st.tabs(["行情走势（前复权）", "核心指标快照"])

with tab1:
    fig = charts.price_line(price_qfq["trade_date"], price_qfq["close"], title="收盘价（元）")
    st.plotly_chart(fig, use_container_width=True)

with tab2:
    try:
        m = uidata.load_financial_metric_table(symbol)
    except Exception as exc:
        st.error(f"指标计算失败：{exc}")
        m = pd.DataFrame()
    if m.empty:
        st.warning("暂无财务指标数据。")
    else:
        annual = m[m["period_type"] == "annual"].sort_values("report_period")
        latest = annual.iloc[-1] if len(annual) else None
        mkt = uidata.load_market_summary(symbol, start=sel["start"], end=sel["end"])
        if latest is not None:
            g1, g2, g3, g4 = st.columns(4)

            def cell(col, label, value, fmt):
                col.metric(label, fmt(value) if value is not None and not pd.isna(value) else "—")

            cell(g1, f"毛利率（{latest['report_period'][:4]}）", latest["gross_margin"], lambda v: f"{v * 100:.2f}%")
            cell(g2, f"ROE（{latest['report_period'][:4]}）", latest["roe"], lambda v: f"{v * 100:.2f}%")
            cell(g3, f"资产负债率（{latest['report_period'][:4]}）", latest["debt_ratio"], lambda v: f"{v * 100:.2f}%")
            cell(g4, "累计收益（区间）", mkt["total_return"], lambda v: f"{v * 100:.2f}%")
            st.caption(
                "指标口径：合并报表；ROE=归母净利润/平均归母权益；空值原因见财务分析页 notes 列。"
                f"数据来源：新浪财经（AkShare）｜库构建 {uidata.load_meta().get('built_at', '未知')}。"
            )
