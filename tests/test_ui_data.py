"""UI 支撑层测试：数据装载（临时库）与图表构建（合成数据，不依赖真实库）。"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import pytest

from config import settings
from database import db
from src.ui import charts
from src.ui import data as uidata


@pytest.fixture()
def temp_db(tmp_path: Path) -> Path:
    path = tmp_path / "ui.db"
    db.init_db(path, reset=True)
    conn = db.connect(path)
    try:
        db.upsert_companies(
            conn,
            [
                {"symbol": "600519", "exchange": "SH", "name": "贵州茅台", "role": "research",
                 "currency": "CNY", "updated_at": "2026-12-18T10:00:00+08:00"},
            ],
        )
        rows = []
        prices = [("2024-01-02", 100.0), ("2024-01-03", 110.0), ("2024-01-04", 105.0)]
        for adjust in ("qfq", "none"):
            for d, c in prices:
                rows.append(
                    {"symbol": "600519", "trade_date": d, "adjust": adjust, "open": c, "high": c + 1,
                     "low": c - 1, "close": c, "volume": 1000, "amount": c * 1000.0,
                     "outstanding_share": 100, "turnover": 0.01, "source_batch": "T"}
                )
        db.insert_prices(conn, pd.DataFrame(rows))
        with conn:
            conn.execute(
                """INSERT INTO financials (symbol, report_period, period_type, statement_scope,
                       revenue, gross_profit, net_profit, net_profit_attributable, total_assets,
                       total_liabilities, total_equity, equity_attributable, operating_cash_flow,
                       r_and_d_expense, source, source_version, fetched_at)
                   VALUES ('600519', '2024-12-31', 'annual', 'consolidated',
                       1000, 900, 500, 480, 5000, 1000, 4000, 3800, 550, 5, 'test', '0', '2026-12-18')"""
            )
    finally:
        conn.close()
    return path


# ---------------------------------------------------------------- 数据装载


def test_load_prices_respects_adjust_and_date_range(temp_db: Path):
    qfq = uidata.load_prices("600519", adjust="qfq", db_path=temp_db)
    assert len(qfq) == 3
    sub = uidata.load_prices("600519", adjust="qfq", start="2024-01-03", db_path=temp_db)
    assert list(sub["trade_date"]) == ["2024-01-03", "2024-01-04"]
    none = uidata.load_prices("600519", adjust="none", db_path=temp_db)
    assert len(none) == 3 and float(none.iloc[0]["close"]) == 100.0


def test_load_financial_metric_table_and_market_summary(temp_db: Path):
    m = uidata.load_financial_metric_table("600519", db_path=temp_db)
    assert len(m) == 1
    row = m.iloc[0]
    assert row["gross_margin"] == pytest.approx(0.9)  # 900 / 1000
    # 夹具只有 2024-12-31 一期：缺 2023-12-31 期初权益 → ROE 为空 + 原因码（绝不退化为期末）
    assert row["roe"] is None
    assert "missing_beginning_equity" in str(row["notes"])

    s = uidata.load_market_summary("600519", db_path=temp_db)
    assert s["n_obs"] == 3
    assert s["total_return"] == pytest.approx(105 / 100 - 1)


def test_r_and_d_ratio_edges():
    assert uidata.r_and_d_ratio(1000.0, 5.0) == pytest.approx(0.005)
    assert uidata.r_and_d_ratio(0.0, 5.0) is None
    assert uidata.r_and_d_ratio(1000.0, None) is None
    assert uidata.r_and_d_ratio(float("nan"), 5.0) is None


# ---------------------------------------------------------------- 图表构建


def test_chart_builders_return_figures_with_units_in_title():
    dates = pd.Series(["2024-01-02", "2024-01-03"])
    close = pd.Series([100.0, 101.0])
    assert isinstance(charts.price_line(dates, close), go.Figure)
    assert "元" in charts.price_line(dates, close).layout.title.text

    ret = pd.Series([0.01, -0.02])
    fig = charts.returns_bar(dates, ret, title="收益率（%）")
    assert isinstance(fig, go.Figure)
    # 涨红跌绿
    assert fig.data[0].marker.color[0] == charts.UP_RED
    assert fig.data[0].marker.color[1] == charts.DOWN_GREEN
    assert "%" in fig.layout.title.text

    fig2 = charts.cumulative_return_line(dates, pd.Series([0.0, 0.01]), bench=pd.Series([0.0, 0.005]))
    assert len(fig2.data) == 2  # 个股 + 基准

    fig3 = charts.drawdown_area(dates, pd.Series([0.0, -0.1]))
    assert isinstance(fig3, go.Figure)
