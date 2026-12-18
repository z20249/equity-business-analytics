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

ROOT = Path(__file__).resolve().parents[1]
PAGES = [
    "app.py",
    "pages/1_公司概览.py",
    "pages/2_财务分析.py",
    "pages/3_同行对比.py",
    "pages/4_市场表现.py",
    "pages/5_策略研究.py",
]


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


# ---------------------------------------------------------------- 本地数据守卫


def test_missing_local_data_flags_absent_files_without_creating_them(tmp_path: Path):
    issues = uidata.missing_local_data(db_path=tmp_path / "nope.db", raw_dir=tmp_path / "raw")
    assert len(issues) == 2
    assert any("equity.db" in s for s in issues)
    assert any("000300" in s for s in issues)
    assert not (tmp_path / "nope.db").exists()  # 只读检查，不创建空库


def test_missing_local_data_ready_and_incomplete(temp_db: Path, tmp_path: Path):
    raw = tmp_path / "raw"
    idx = raw / "index" / "000300"
    idx.mkdir(parents=True)
    (idx / "000300_T.csv").write_text("date,close\n2024-01-02,1\n", encoding="utf-8")
    assert uidata.missing_local_data(db_path=temp_db, raw_dir=raw) == []

    empty = tmp_path / "empty.db"
    db.init_db(empty, reset=True)  # 有表但 companies 为空
    issues = uidata.missing_local_data(db_path=empty, raw_dir=raw)
    assert len(issues) == 1 and "companies" in issues[0]


@pytest.mark.parametrize("rel_path", PAGES)
def test_pages_show_guidance_instead_of_crashing_without_local_data(
    monkeypatch, tmp_path: Path, rel_path: str
):
    """干净克隆（无 equity.db / 无 raw 快照）下每个页面都给缺失提示，不抛异常。"""
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr(settings, "DB_PATH", tmp_path / "missing" / "equity.db")
    monkeypatch.setattr(settings, "RAW_DIR", tmp_path / "raw")
    at = AppTest.from_file(str(ROOT / rel_path), default_timeout=60)
    at.run()
    assert not at.exception, f"{rel_path} 在无本地数据时抛异常：{at.exception}"
    assert at.error and "本地数据未就绪" in str(at.error[0].value)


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
