"""页面 2：财务分析 —— 9 指标趋势（年度 / 单季 / TTM）+ notes 原因码。"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from src.ui import charts
from src.ui import data as uidata
from src.ui.filters import sidebar_filters

st.set_page_config(page_title="财务分析", layout="wide")
uidata.require_local_data()
sel = sidebar_filters()
symbol, name = sel["symbol"], sel["name"]

st.title(f"{name}（{symbol}）财务分析")

try:
    fin = uidata.load_financials(symbol)
    metrics = uidata.load_financial_metric_table(symbol)
except Exception as exc:
    st.error(f"数据加载失败：{exc}")
    st.stop()

if fin.empty or metrics.empty:
    st.warning("暂无财务数据，请先运行 scripts/build_database.py --reset。")
    st.stop()

ptype = st.radio(
    "期间口径",
    options=["annual", "quarter", "ttm"],
    format_func={"annual": "年度（年报累计）", "quarter": "单季（不年化）", "ttm": "TTM（滚动 4 季）"}.__getitem__,
    horizontal=True,
)
sub = metrics[metrics["period_type"] == ptype].sort_values("report_period")
fin_sub = fin[fin["period_type"] == ptype].sort_values("report_period")

st.caption(
    f"口径：{ {'annual': '年报累计值', 'quarter': '单季度（累计差分，不年化）', 'ttm': '滚动 4 季'}[ptype] }｜"
    "合并报表，金额单位元（图示亿元）；比率小数 ×100 显示。数据来源：新浪财经三大报表。"
)

t1, t2 = st.tabs(["收入与利润", "比率指标"])
with t1:
    c1, c2 = st.columns(2)
    with c1:
        fig = charts.metric_trend_bar(
            fin_sub["report_period"], fin_sub["revenue"] / 1e8, title="营业收入（亿元）", y_title="亿元"
        )
        st.plotly_chart(fig, use_container_width=True)
    with c2:
        fig = charts.metric_trend_bar(
            fin_sub["report_period"],
            fin_sub["net_profit_attributable"] / 1e8,
            title="归母净利润（亿元）",
            y_title="亿元",
        )
        st.plotly_chart(fig, use_container_width=True)
    c3, c4 = st.columns(2)
    with c3:
        fig = charts.metric_trend_bar(
            fin_sub["report_period"],
            fin_sub["operating_cash_flow"] / 1e8,
            title="经营现金流净额（亿元）",
            y_title="亿元",
        )
        st.plotly_chart(fig, use_container_width=True)
    with c4:
        rd_ratio = [
            uidata.r_and_d_ratio(rev, rd) for rev, rd in zip(fin_sub["revenue"], fin_sub["r_and_d_expense"])
        ]
        fig = charts.metric_trend_line(
            fin_sub["report_period"],
            pd.Series([None if v is None else v * 100 for v in rd_ratio], index=fin_sub.index, dtype="float64"),
            title="研发费用率（%）",
            y_title="%",
        )
        st.plotly_chart(fig, use_container_width=True)

with t2:
    c1, c2 = st.columns(2)
    with c1:
        fig = charts.metric_trend_line(sub["report_period"], sub["gross_margin"], title="毛利率（小数→%）", y_title="%")
        fig.data[0].y = [None if pd.isna(v) else v * 100 for v in sub["gross_margin"]]
        st.plotly_chart(fig, use_container_width=True)
        fig2 = charts.metric_trend_line(sub["report_period"], sub["net_margin"], title="净利率（小数→%）", y_title="%")
        fig2.data[0].y = [None if pd.isna(v) else v * 100 for v in sub["net_margin"]]
        st.plotly_chart(fig2, use_container_width=True)
    with c2:
        fig3 = charts.metric_trend_line(sub["report_period"], sub["roe"], title="ROE（小数→%）", y_title="%")
        fig3.data[0].y = [None if pd.isna(v) else v * 100 for v in sub["roe"]]
        st.plotly_chart(fig3, use_container_width=True)
        fig4 = charts.metric_trend_line(sub["report_period"], sub["debt_ratio"], title="资产负债率（小数→%）", y_title="%")
        fig4.data[0].y = [None if pd.isna(v) else v * 100 for v in sub["debt_ratio"]]
        st.plotly_chart(fig4, use_container_width=True)

st.subheader("指标明细与空值原因（notes）")
show = sub[
    ["report_period", "period_type", "gross_margin", "net_margin", "roe", "debt_ratio",
     "asset_turnover", "revenue_yoy", "net_profit_yoy", "ocf_to_net_profit", "notes"]
].copy()
for col in ["gross_margin", "net_margin", "roe", "debt_ratio", "revenue_yoy", "net_profit_yoy"]:
    show[col] = show[col].map(lambda v: "—" if pd.isna(v) else f"{v * 100:.2f}%")
for col in ["asset_turnover", "ocf_to_net_profit"]:
    show[col] = show[col].map(lambda v: "—" if pd.isna(v) else f"{v:.3f}")
show["notes"] = show["notes"].replace("", "—")
st.dataframe(show, use_container_width=True, hide_index=True)
st.caption(
    "「—」= 该指标为空，原因见 notes 列（missing_beginning_equity / non_positive_denominator 等，"
    "含义见 docs/metric_definitions.md 第 3 节）。空值是口径规则的结果，不是数据错误。"
)
