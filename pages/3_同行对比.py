"""页面 3：同行对比 —— 5 家白酒公司指标与市场表现（含可比性闸门状态）。"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from scripts.report_peer_comparison import comparability_gate  # 复用第 5 周硬闸门
from src.ui import charts
from src.ui import data as uidata

st.set_page_config(page_title="同行对比", layout="wide")
uidata.require_local_data()

st.title("同行对比（白酒行业 5 家）")
st.caption(
    "研究标的：贵州茅台 600519｜可比公司：五粮液 000858、泸州老窖 000568、山西汾酒 600809、洋河股份 002304。"
    "数据来源：新浪财经（AkShare）。完整分析见 reports/peer_comparison/peer_comparison.md。"
)

SYMBOLS = ["600519", "000858", "000568", "600809", "002304"]

try:
    fin_frames = [uidata.load_financials(s) for s in SYMBOLS]
    fin = pd.concat(fin_frames, ignore_index=True)
    comparability_gate(fin, SYMBOLS)
    st.success("可比性闸门：通过（各家期间覆盖 / 单位 / 合并口径一致）")
except Exception as exc:
    st.error(f"可比性闸门未通过，拒绝直接比较：{exc}")
    st.stop()

names = {s: n for s, n in zip(SYMBOLS, ["贵州茅台", "五粮液", "泸州老窖", "山西汾酒", "洋河股份"])}
year = "2025-12-31"

rows = []
mkt_rows = []
for s in SYMBOLS:
    m = uidata.load_financial_metric_table(s)
    ann = m[(m["period_type"] == "annual") & (m["report_period"] == year)]
    fin_ann = fin[(fin["symbol"] == s) & (fin["period_type"] == "annual") & (fin["report_period"] == year)]
    a = ann.iloc[0] if len(ann) else None
    f = fin_ann.iloc[0] if len(fin_ann) else None
    rd = uidata.r_and_d_ratio(f["revenue"], f["r_and_d_expense"]) if f is not None else None
    rows.append(
        {
            "公司": names[s],
            "营收(亿)": None if f is None else f["revenue"] / 1e8,
            "营收同比": None if a is None else a["revenue_yoy"],
            "毛利率": None if a is None else a["gross_margin"],
            "净利率": None if a is None else a["net_margin"],
            "ROE": None if a is None else a["roe"],
            "资产负债率": None if a is None else a["debt_ratio"],
            "OCF/净利": None if a is None else a["ocf_to_net_profit"],
            "研发费用率": rd,
        }
    )
    mkt = uidata.load_market_summary(s)
    mkt_rows.append(
        {
            "公司": names[s],
            "累计收益": mkt["total_return"],
            "年化波动率": mkt["annualized_volatility"],
            "最大回撤": mkt["max_drawdown"],
        }
    )

comp = pd.DataFrame(rows)
mkt_df = pd.DataFrame(mkt_rows)

st.subheader("2025 年度财务指标")
show = comp.copy()
for col in ["营收同比", "毛利率", "净利率", "ROE", "资产负债率", "研发费用率"]:
    show[col] = show[col].map(lambda v: "—" if v is None or pd.isna(v) else f"{v * 100:.2f}%")
show["营收(亿)"] = show["营收(亿)"].map(lambda v: "—" if v is None else f"{v:.1f}")
show["OCF/净利"] = show["OCF/净利"].map(lambda v: "—" if v is None or pd.isna(v) else f"{v:.3f}")
st.dataframe(show, use_container_width=True, hide_index=True)

c1, c2 = st.columns(2)
with c1:
    fig = charts.grouped_bar(
        comp["公司"], {"毛利率": comp["毛利率"]}, title="2025 毛利率（%）", y_title="%"
    )
    fig.data[0].y = [None if pd.isna(v) else v * 100 for v in comp["毛利率"]]
    fig.data[0].marker.color = charts.UP_RED
    st.plotly_chart(fig, use_container_width=True)
with c2:
    fig2 = charts.grouped_bar(
        comp["公司"], {"ROE": comp["ROE"]}, title="2025 ROE（%）", y_title="%"
    )
    fig2.data[0].y = [None if pd.isna(v) else v * 100 for v in comp["ROE"]]
    fig2.data[0].marker.color = charts.NEUTRAL_BLUE
    st.plotly_chart(fig2, use_container_width=True)

st.subheader("市场表现（qfq，各自全样本区间）")
show2 = mkt_df.copy()
for col in ["累计收益", "年化波动率", "最大回撤"]:
    show2[col] = show2[col].map(lambda v: "—" if v is None or pd.isna(v) else f"{v * 100:.2f}%")
st.dataframe(show2, use_container_width=True, hide_index=True)

fig3 = charts.grouped_bar(
    mkt_df["公司"], {"累计收益": mkt_df["累计收益"]}, title="累计收益率（%）", y_title="%"
)
fig3.data[0].y = [None if pd.isna(v) else v * 100 for v in mkt_df["累计收益"]]
fig3.data[0].marker.color = [charts.UP_RED if v >= 0 else charts.DOWN_GREEN for v in mkt_df["累计收益"].fillna(0)]
st.plotly_chart(fig3, use_container_width=True)

st.caption(
    "口径：合并报表、元；比率小数×100；ROE=归母净利润/平均归母权益；研发费用率=研发费用/营业收入。"
    "市场表现为各公司自身样本区间（共同窗口对比见报告）。不构成投资建议。"
)
