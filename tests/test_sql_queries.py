"""练习 SQL 的语义测试：内存临时库 + 合成数据（不依赖 data/raw 与真实数据库文件）。

每个测试都执行 database/queries/week2_practice.sql 里的真实 SQL 文本，
用可手算的合成数据断言其语义正确。
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from config import settings
from database import db

SQL_PATH = settings.QUERIES_DIR / "week2_practice.sql"
QUERIES = {q["name"]: q["sql"] for q in db.load_named_queries(SQL_PATH)}

N_DAYS = 60
DATES = pd.bdate_range("2024-11-01", periods=N_DAYS)  # 2024-11-01 ~ 2025-01-23（跨两个年度、三个月份）
BASE = {"600519": 100.0, "000858": 200.0}
CAL = pd.bdate_range("2024-10-01", "2025-03-31")


def _close_none(symbol: str) -> np.ndarray:
    return BASE[symbol] + np.arange(N_DAYS, dtype=float)


def _factor() -> np.ndarray:
    """前复权因子：最后一天 = 1（qfq 最新价 == 不复权最新价），更早按比例缩小。"""
    idx = np.arange(N_DAYS, dtype=float)
    return 1.0 - 0.1 * (N_DAYS - 1 - idx) / (N_DAYS - 1)


def _close_qfq(symbol: str) -> np.ndarray:
    return _close_none(symbol) * _factor()


def run(conn: sqlite3.Connection, name: str) -> pd.DataFrame:
    return db.query_df(QUERIES[name], conn=conn)


@pytest.fixture()
def seeded(tmp_path: Path):
    path = tmp_path / "sql_test.db"
    db.init_db(path, reset=True)
    conn = db.connect(path)
    now = "2026-12-17T15:00:00+08:00"
    db.upsert_companies(
        conn,
        [
            {"symbol": "600519", "exchange": "SH", "name": "贵州茅台", "role": "research", "currency": "CNY", "updated_at": now},
            {"symbol": "000858", "exchange": "SZ", "name": "五粮液", "role": "peer", "currency": "CNY", "updated_at": now},
        ],
    )
    frames = []
    idx = np.arange(N_DAYS)
    dates = DATES.strftime("%Y-%m-%d")
    for symbol in BASE:
        for adjust, close, scale in (
            ("none", _close_none(symbol), 1.0),
            ("qfq", _close_qfq(symbol), _factor()),
        ):
            frames.append(
                pd.DataFrame(
                    {
                        "symbol": symbol,
                        "trade_date": dates,
                        "adjust": adjust,
                        "open": close,
                        "high": close + 1.0 * scale,
                        "low": close - 1.0 * scale,
                        "close": close,
                        "volume": 1000 + idx,
                        "amount": close * (1000 + idx),
                        "outstanding_share": 1_000_000,
                        "turnover": (1000 + idx) / 1_000_000,
                        "source_batch": "TESTBATCH",
                    }
                )
            )
    db.insert_prices(conn, pd.concat(frames, ignore_index=True))
    db.insert_trade_calendar(conn, [d.date() for d in CAL])
    yield conn
    conn.close()


# ---------------------------------------------------------------- 文件本身


def test_sql_file_has_expected_named_queries():
    assert len(QUERIES) >= 8
    for required in [
        "latest_30_trading_days",
        "monthly_avg_close",
        "monthly_volume",
        "period_high_low",
        "yearly_summary",
        "missing_field_records",
        "missing_trading_days",
        "duplicate_records",
        "two_company_period_return",
    ]:
        assert required in QUERIES


# ---------------------------------------------------------------- 价格 / 量额 / 汇总


def test_latest_30_trading_days(seeded):
    df = run(seeded, "latest_30_trading_days")
    assert len(df) == 60  # 2 只 × 30 天
    for symbol in BASE:
        sub = df[df["symbol"] == symbol]
        assert len(sub) == 30
        assert list(sub["trade_date"]) == list(DATES[-30:].strftime("%Y-%m-%d"))
        assert np.allclose(sub["close"].to_numpy(), _close_qfq(symbol)[-30:])
        assert list(sub["volume"]) == list(1000 + np.arange(N_DAYS - 30, N_DAYS))


def test_monthly_avg_close(seeded):
    df = run(seeded, "monthly_avg_close")
    assert len(df) == 6  # 2 只 × 3 个月（2024-11 / 2024-12 / 2025-01）
    assert set(df["month"]) == {"2024-11", "2024-12", "2025-01"}
    sub = df[(df["symbol"] == "600519") & (df["month"] == "2024-11")].iloc[0]
    mask = DATES.strftime("%Y-%m") == "2024-11"
    qfq = _close_qfq("600519")[mask]
    assert sub["trading_days"] == int(mask.sum())
    assert sub["avg_close"] == pytest.approx(qfq.mean())
    assert sub["min_close"] == pytest.approx(qfq.min())
    assert sub["max_close"] == pytest.approx(qfq.max())


def test_monthly_volume(seeded):
    df = run(seeded, "monthly_volume")
    assert len(df) == 6
    sub = df[(df["symbol"] == "000858") & (df["month"] == "2024-11")].iloc[0]
    mask = DATES.strftime("%Y-%m") == "2024-11"
    idx = np.arange(N_DAYS)
    expected_volume = int((1000 + idx)[mask].sum())
    expected_amount = float((_close_none("000858") * (1000 + idx))[mask].sum())
    assert sub["trading_days"] == int(mask.sum())
    assert sub["total_volume"] == expected_volume
    assert sub["total_amount"] == pytest.approx(expected_amount)


def test_period_high_low(seeded):
    df = run(seeded, "period_high_low")
    assert len(df) == 2
    mask = (DATES >= pd.Timestamp("2025-01-01")) & (DATES <= pd.Timestamp("2025-12-31"))
    for symbol in BASE:
        sub = df[df["symbol"] == symbol].iloc[0]
        qfq_close = _close_qfq(symbol)[mask]
        factor = _factor()[mask]
        assert sub["first_date"] == DATES[mask][0].strftime("%Y-%m-%d")
        assert sub["last_date"] == DATES[mask][-1].strftime("%Y-%m-%d")
        assert sub["period_high"] == pytest.approx(float((qfq_close + factor).max()))
        assert sub["period_low"] == pytest.approx(float((qfq_close - factor).min()))


def test_yearly_summary(seeded):
    df = run(seeded, "yearly_summary")
    assert len(df) == 4  # 2 只 × 2 年（2024 / 2025）
    assert set(df["year"]) == {"2024", "2025"}
    assert sorted(df["trading_days"].groupby(df["symbol"]).sum().tolist()) == [N_DAYS, N_DAYS]
    mask_2024 = DATES.year == 2024
    sub = df[(df["symbol"] == "600519") & (df["year"] == "2024")].iloc[0]
    assert sub["trading_days"] == int(mask_2024.sum())
    assert sub["avg_close"] == pytest.approx(_close_qfq("600519")[mask_2024].mean())
    assert int(sub["total_volume"]) == int((1000 + np.arange(N_DAYS))[mask_2024].sum())


# ---------------------------------------------------------------- 质量检查类


def test_missing_field_records_empty(seeded):
    df = run(seeded, "missing_field_records")
    assert len(df) == 0
    assert list(df.columns) == ["symbol", "trade_date", "adjust", "core_nulls", "optional_nulls"]


def test_duplicate_records_empty(seeded):
    df = run(seeded, "duplicate_records")
    assert len(df) == 0
    assert list(df.columns) == ["symbol", "trade_date", "adjust", "row_count"]


def test_missing_trading_days_empty_then_detects_deleted_day(seeded):
    assert len(run(seeded, "missing_trading_days")) == 0

    deleted = DATES[10].strftime("%Y-%m-%d")
    with seeded:
        seeded.execute(
            "DELETE FROM prices WHERE symbol = '000858' AND adjust = 'qfq' AND trade_date = ?", (deleted,)
        )
    df = run(seeded, "missing_trading_days")
    assert list(df.columns) == ["symbol", "missing_date"]
    assert df.to_dict("records") == [{"symbol": "000858", "missing_date": deleted}]


# ---------------------------------------------------------------- 两家公司收益 / 复权对照 / 覆盖


def test_two_company_period_return(seeded):
    df = run(seeded, "two_company_period_return")
    assert len(df) == 2
    mask = (DATES >= pd.Timestamp("2025-01-02")) & (DATES <= pd.Timestamp("2025-12-31"))
    first_close = _close_qfq("600519")[mask][0]
    last_close = _close_qfq("600519")[mask][-1]
    sub = df[df["symbol"] == "600519"].iloc[0]
    assert sub["name"] == "贵州茅台"
    assert sub["first_date"] == DATES[mask][0].strftime("%Y-%m-%d")
    assert sub["last_date"] == DATES[mask][-1].strftime("%Y-%m-%d")
    assert sub["first_close"] == pytest.approx(first_close)
    assert sub["last_close"] == pytest.approx(last_close)
    assert sub["trading_days"] == int(mask.sum())
    assert sub["return_pct"] == pytest.approx((last_close / first_close - 1.0) * 100.0)


def test_latest_close_by_adjust(seeded):
    df = run(seeded, "latest_close_by_adjust")
    assert len(df) == 4
    for symbol in BASE:
        sub = df[df["symbol"] == symbol]
        assert list(sub["adjust"].sort_values()) == ["none", "qfq"]
        assert set(sub["trade_date"]) == {DATES[-1].strftime("%Y-%m-%d")}
        # 前复权以最新价为基准：qfq 最新收盘 == 不复权最新收盘
        assert sub["close"].nunique() == 1
        assert sub["close"].iloc[0] == pytest.approx(BASE[symbol] + N_DAYS - 1)


def test_data_coverage(seeded):
    df = run(seeded, "data_coverage")
    assert len(df) == 4
    for row in df.itertuples(index=False):
        assert row.row_count == N_DAYS
        assert row.distinct_dates == N_DAYS
        assert row.first_date == DATES[0].strftime("%Y-%m-%d")
        assert row.last_date == DATES[-1].strftime("%Y-%m-%d")
        assert row.source_batch == "TESTBATCH"


# ---------------------------------------------------------------- 口径防混用 lint


def test_named_sql_never_mixes_price_or_financial_dimensions():
    """裸查 prices 必须带 adjust、裸查 financials 必须带 period_type；引用 v_* 视图免过滤。

    背景：同一交易日 prices 有 none/qfq 两行、同一报告期 financials 有
    annual/quarter/ttm 三行，不带口径过滤的聚合会静默混口径。
    """
    for name, sql in QUERIES.items():
        text = sql.lower()
        if re.search(r"from\s+prices\b", text) and "adjust" not in text:
            pytest.fail(f"命名查询 {name} 裸查 prices 但未过滤 adjust（或改用 v_prices_* 视图）")
        if re.search(r"from\s+financials\b", text) and "period_type" not in text:
            pytest.fail(f"命名查询 {name} 裸查 financials 但未过滤 period_type（或改用 v_financials_* 视图）")
