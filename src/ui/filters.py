"""侧边栏筛选控件：公司单选 + 日期区间（session_state 跨页共享）。"""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from src.ui import data as uidata


def sidebar_filters(default_symbol: str = "600519") -> dict[str, Any]:
    """渲染侧边栏筛选，返回 ``{"symbol", "start", "end", "name"}``（ISO 日期字符串）。

    - 公司单选作用于概览/财务/市场三页；同行对比页固定展示全部公司；
    - 日期区间作用于行情相关图表；财务报表页不按日期过滤（按 period_type 展示）；
    - 选择写入 ``st.session_state``，跨页切换保持。
    """
    companies = uidata.load_companies()
    if companies.empty:
        st.sidebar.error("companies 表为空，请先运行 scripts/build_database.py --reset")
        st.stop()

    options = companies["symbol"].tolist()
    label_map = dict(zip(companies["symbol"], companies["name"]))

    if "ui_symbol" not in st.session_state or st.session_state["ui_symbol"] not in options:
        st.session_state["ui_symbol"] = default_symbol if default_symbol in options else options[0]

    symbol = st.sidebar.selectbox(
        "公司",
        options=options,
        key="ui_symbol",
        format_func=lambda s: f"{label_map[s]} {s}",
    )

    price = uidata.load_prices(symbol, adjust="qfq")
    if price.empty:
        st.sidebar.warning(f"{symbol} 暂无行情数据")
        d_min, d_max = pd.Timestamp.today().date(), pd.Timestamp.today().date()
    else:
        d_min = pd.to_datetime(price["trade_date"].iloc[0]).date()
        d_max = pd.to_datetime(price["trade_date"].iloc[-1]).date()

    if "ui_date_range" not in st.session_state:
        st.session_state["ui_date_range"] = (d_min, d_max)
    else:
        cur_start, cur_end = st.session_state["ui_date_range"]
        if cur_start < d_min or cur_end > d_max or cur_start > cur_end:
            st.session_state["ui_date_range"] = (d_min, d_max)

    date_range = st.sidebar.date_input(
        "日期区间",
        key="ui_date_range",
        min_value=d_min,
        max_value=d_max,
    )
    if isinstance(date_range, tuple) and len(date_range) == 2:
        start, end = str(date_range[0]), str(date_range[1])
    else:  # 用户还在点第二个日期
        start, end = str(d_min), str(d_max)

    st.sidebar.caption(
        f"数据来源：新浪财经（AkShare）｜库构建：{uidata.load_meta().get('built_at', '未知')}"
    )
    return {"symbol": symbol, "start": start, "end": end, "name": label_map[symbol]}
