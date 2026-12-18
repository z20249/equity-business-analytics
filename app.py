"""Equity & Business Analytics Workbench — Streamlit 仪表盘入口（第 6 周）。

运行（项目根目录，PowerShell）：
    .\\.venv\\Scripts\\python.exe -m streamlit run app.py

页面见 pages/：1 公司概览 / 2 财务分析 / 3 同行对比 / 4 市场表现 / 5 策略研究（占位）。
计算逻辑全部在 src/（financial_metrics / market_metrics），本文件与 pages/ 只做编排与展示。
"""

from __future__ import annotations

import streamlit as st

from src.ui import data as uidata

st.set_page_config(page_title="上市公司经营分析与量化研究平台", page_icon="📈", layout="wide")

uidata.require_local_data()

st.title("上市公司经营分析与量化研究平台")
st.caption("MBA 学习与作品展示用途，不构成任何投资建议。")

st.markdown(
    """
本平台对 A 股上市公司完成**行情与财务数据导入 → 清洗 → 存储 → 指标计算 → 同行比较 → 市场风险分析**，
并通过左侧页面导航展示：

| 页面 | 内容 |
|---|---|
| 1 公司概览 | 公司主数据、最新行情、核心指标快照 |
| 2 财务分析 | 9 个财务指标的趋势（年度 / 单季 / TTM） |
| 3 同行对比 | 5 家白酒公司指标与市场表现对比（含可比性闸门状态） |
| 4 市场表现 | 收益、波动、回撤、滚动波动率与基准对比 |
| 5 策略研究 | 占位（第 7 周双均线回测） |
"""
)

meta = uidata.load_meta()
st.subheader("数据与口径摘要")
c1, c2, c3 = st.columns(3)
c1.metric("库构建时间", meta.get("built_at", "未知"))
c2.metric("行情批次", meta.get("snapshot_batches", "未知")[:40] + "…")
c3.metric("财报批次", meta.get("financials_batches", "未知")[:40] + "…")

st.markdown(
    f"""
- **价格口径**：收益率/波动/回撤一律用**前复权（qfq）**；展示盘面价用不复权（none）。
- **单位**：金额「元」（展示换算亿元）；比率「小数」（展示 ×100 加 %）。
- **年化因子**：样本交易日数 ÷ 年数（非美股 252）。
- **财务口径**：合并报表；ROE/净利同比用归母，净利率/OCF 比用合并净利润；平均余额 =(期初+期末)÷2。
- **基准**：沪深300 **价格指数**（不含分红），与个股 qfq 对比略偏向个股。
- 详细口径见仓库 `docs/metric_definitions.md` 与 `docs/market_metric_definitions.md`。
"""
)

st.info("缺失指标显示「—」，鼠标悬停或查看财务分析页的 notes 列可知原因（如 missing_beginning_equity）。")
