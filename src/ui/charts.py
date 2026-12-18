"""Plotly 图表构建：统一标题/单位/来源注脚，A 股涨红跌绿配色。

约定：
- 图标题必须含单位（如「收盘价（元）」「收益率（%）」）；
- 每张图底部注脚写数据来源与口径；
- 收益率/涨跌类颜色：**涨红（#d62f2f）跌绿（#1e9e5a）**（A 股惯例）。
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.graph_objects as go

UP_RED = "#d62f2f"
DOWN_GREEN = "#1e9e5a"
NEUTRAL_BLUE = "#2f5f9e"
GRID_COLOR = "#e3e6ea"

SOURCE_NOTE = "数据来源：新浪财经（AkShare）｜收益率为简单收益率｜价格为前复权（qfq）"


def _base_layout(title: str, y_title: str, note: str = SOURCE_NOTE) -> dict[str, Any]:
    return dict(
        title=dict(text=title, font=dict(size=15)),
        xaxis=dict(title="", gridcolor=GRID_COLOR),
        yaxis=dict(title=y_title, gridcolor=GRID_COLOR),
        margin=dict(l=40, r=20, t=60, b=60),
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
        annotations=[
            dict(
                text=note,
                xref="paper",
                yref="paper",
                x=0,
                y=-0.22,
                showarrow=False,
                font=dict(size=10, color="#888888"),
            )
        ],
    )


def _fin_layout(title: str, y_title: str, note: str = "数据来源：新浪财经三大报表（合并报表、元）") -> dict[str, Any]:
    return _base_layout(title, y_title, note)


def price_line(dates: pd.Series, close: pd.Series, *, title: str = "收盘价（元）") -> go.Figure:
    fig = go.Figure(go.Scatter(x=dates, y=close, mode="lines", line=dict(color=NEUTRAL_BLUE, width=1.6)))
    fig.update_layout(**_base_layout(f"{title}（前复权）", "元"))
    return fig


def cumulative_return_line(
    dates: pd.Series,
    values: pd.Series,
    *,
    title: str = "累计收益率（%）",
    bench: pd.Series | None = None,
    bench_name: str = "沪深300",
) -> go.Figure:
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=dates, y=values * 100, mode="lines", name="个股", line=dict(color=NEUTRAL_BLUE, width=1.6)))
    if bench is not None:
        fig.add_trace(go.Scatter(x=dates, y=bench * 100, mode="lines", name=bench_name, line=dict(color="#999999", width=1.2, dash="dot")))
    fig.update_layout(**_base_layout(title, "%"))
    return fig


def drawdown_area(dates: pd.Series, dd: pd.Series, *, title: str = "回撤（%）") -> go.Figure:
    fig = go.Figure(
        go.Scatter(x=dates, y=dd * 100, mode="lines", fill="tozeroy", line=dict(color=DOWN_GREEN, width=1.2), name="回撤")
    )
    fig.update_layout(**_base_layout(title, "%"))
    return fig


def rolling_vol_line(
    dates: pd.Series,
    series_map: dict[str, pd.Series],
    *,
    title: str = "滚动年化波动率（%）",
) -> go.Figure:
    fig = go.Figure()
    colors = {"20": UP_RED, "60": NEUTRAL_BLUE}
    for name, values in series_map.items():
        fig.add_trace(
            go.Scatter(x=dates, y=values * 100, mode="lines", name=f"{name} 日", line=dict(color=colors.get(str(name), "#888888"), width=1.4))
        )
    fig.update_layout(**_base_layout(title, "%"))
    return fig


def returns_bar(
    labels: pd.Series,
    values: pd.Series,
    *,
    title: str = "收益率（%）",
    y_title: str = "%",
    note: str = SOURCE_NOTE,
) -> go.Figure:
    """涨红跌绿柱状图（labels=年份/月份）。"""
    v = values * 100
    colors = [UP_RED if x >= 0 else DOWN_GREEN for x in v.fillna(0)]
    fig = go.Figure(go.Bar(x=labels, y=v, marker_color=colors, name="收益率"))
    fig.update_layout(**_base_layout(title, y_title, note))
    return fig


def grouped_bar(
    labels: pd.Series,
    series_map: dict[str, pd.Series],
    *,
    title: str,
    y_title: str,
    note: str = "数据来源：新浪财经（AkShare）",
) -> go.Figure:
    """多公司对比柱状图（labels=公司名）。"""
    fig = go.Figure()
    palette = ["#2f5f9e", "#d62f2f", "#1e9e5a", "#b8860b", "#7a5fa0"]
    for i, (name, values) in enumerate(series_map.items()):
        fig.add_trace(go.Bar(x=labels, y=values, name=name, marker_color=palette[i % len(palette)]))
    fig.update_layout(barmode="group", **_base_layout(title, y_title, note))
    return fig


def metric_trend_line(
    periods: pd.Series,
    values: pd.Series,
    *,
    title: str,
    y_title: str,
    note: str = "数据来源：新浪财经三大报表（合并报表）",
) -> go.Figure:
    fig = go.Figure(go.Scatter(x=periods, y=values, mode="lines+markers", line=dict(color=NEUTRAL_BLUE, width=1.8)))
    fig.update_layout(**_base_layout(title, y_title, note))
    return fig


def metric_trend_bar(
    periods: pd.Series,
    values: pd.Series,
    *,
    title: str,
    y_title: str,
    note: str = "数据来源：新浪财经三大报表（合并报表）",
) -> go.Figure:
    v = values
    colors = [UP_RED if (isinstance(x, float) and x >= 0) else DOWN_GREEN for x in v.fillna(0)]
    fig = go.Figure(go.Bar(x=periods, y=v, marker_color=colors))
    fig.update_layout(**_base_layout(title, y_title, note))
    return fig
