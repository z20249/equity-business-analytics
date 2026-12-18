"""UI 数据装载层：SQLite → DataFrame / 指标结果，供 pages/ 编排使用。

约定：
- 纯读取，不写库；查询铁律：价格/收益用 qfq，量额用 none；
- ``db_path`` 可注入（测试用临时库），缺省用 ``settings.DB_PATH``；
- 结果按需用 ``st.cache_data`` 在调用处缓存（本模块保持无 Streamlit 依赖，便于单测）。
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from config import settings
from database import db
from src.analysis import financial_metrics as fm
from src.analysis import market_metrics as mm
from src.data.cleaning import find_latest_index_snapshot


@st.cache_data(ttl=600, show_spinner=False)
def load_companies(*, db_path: Path | None = None) -> pd.DataFrame:
    """公司主数据（symbol, name, role, exchange）。"""
    return db.query_df(
        "SELECT symbol, name, role, exchange FROM companies ORDER BY symbol", db_path=db_path
    )


@st.cache_data(ttl=600, show_spinner=False)
def load_prices(
    symbol: str,
    *,
    adjust: str = "qfq",
    start: str | None = None,
    end: str | None = None,
    db_path: Path | None = None,
) -> pd.DataFrame:
    """日线（trade_date, open, high, low, close, volume, amount），按日期升序。"""
    sql = "SELECT trade_date, open, high, low, close, volume, amount FROM prices WHERE symbol = ? AND adjust = ?"
    params: list[Any] = [symbol, adjust]
    if start:
        sql += " AND trade_date >= ?"
        params.append(start)
    if end:
        sql += " AND trade_date <= ?"
        params.append(end)
    sql += " ORDER BY trade_date"
    return db.query_df(sql, params=params, db_path=db_path)


@st.cache_data(ttl=600, show_spinner=False)
def load_financials(symbol: str, *, db_path: Path | None = None) -> pd.DataFrame:
    """某公司的财务宽表（含 r_and_d_expense），按报告期升序。"""
    return db.query_df(
        "SELECT * FROM financials WHERE symbol = ? ORDER BY report_period, period_type",
        params=(symbol,),
        db_path=db_path,
    )


def load_financial_metric_table(symbol: str, *, db_path: Path | None = None) -> pd.DataFrame:
    """第 3 周指标表（9 指标 + notes 原因码）。"""
    fin = load_financials(symbol, db_path=db_path)
    if fin.empty:
        return pd.DataFrame()
    return fm.compute_financial_metrics(fin)


def load_market_summary(
    symbol: str,
    *,
    start: str | None = None,
    end: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """第 4 周市场指标全套（qfq）；数据不足 2 个交易日时报错由调用方转 st.error。"""
    close_df = load_prices(symbol, adjust="qfq", start=start, end=end, db_path=db_path)
    if close_df.empty:
        raise ValueError(f"{symbol} 在所选日期区间内没有 qfq 行情数据")
    close = pd.Series(close_df["close"].to_numpy(dtype="float64"), index=close_df["trade_date"].astype(str))
    factor = mm.annualization_factor(len(close), close.index[0], close.index[-1])
    out = mm.compute_market_metrics(close, periods_per_year=factor)
    return out


def load_index_close(*, db_path: Path | None = None) -> pd.Series:
    """沪深300 收盘价序列（独立快照，不进库）。"""
    snap = find_latest_index_snapshot(settings.RAW_DIR / "index", "000300")
    idx = pd.read_csv(snap["csv_path"], encoding="utf-8-sig")
    dates = pd.to_datetime(idx["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    return pd.Series(idx["close"].to_numpy(dtype="float64"), index=dates, name="close")


def load_bench_summary(
    close_index: pd.Series,
    *,
    start: str | None = None,
    end: str | None = None,
) -> dict[str, Any]:
    """给定日期窗口内基准（沪深300）的市场指标。"""
    s = close_index
    if start:
        s = s[s.index >= start]
    if end:
        s = s[s.index <= end]
    if len(s) < 2:
        raise ValueError("所选日期区间内基准数据不足")
    factor = mm.annualization_factor(len(s), s.index[0], s.index[-1])
    return mm.compute_market_metrics(s, periods_per_year=factor)


def load_meta(*, db_path: Path | None = None) -> dict[str, str]:
    """schema_meta（构建时间、批次等），用于「更新时间」展示。"""
    conn = db.connect(db_path)
    try:
        return db.get_meta(conn)
    finally:
        conn.close()


def r_and_d_ratio(revenue: Any, r_and_d: Any) -> float | None:
    """研发费用率 = 研发费用 ÷ 营业收入；缺失/分母非正 → None（同第 3 周边界规则）。"""
    try:
        rev = float(revenue)
        rd = float(r_and_d)
    except (TypeError, ValueError):
        return None
    if math.isnan(rev) or math.isnan(rd) or rev <= 0:
        return None
    return rd / rev
