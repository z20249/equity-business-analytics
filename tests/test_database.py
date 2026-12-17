"""数据库访问层测试：建表、可重复初始化、约束、批量读写（全部使用临时库）。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from database import db


def make_company(symbol: str = "600519", **over) -> dict:
    row = {
        "symbol": symbol,
        "exchange": "SH",
        "name": "贵州茅台",
        "role": "research",
        "currency": "CNY",
        "updated_at": "2026-12-17T15:00:00+08:00",
    }
    row.update(over)
    return row


def make_price_row(**over) -> dict:
    row = {
        "symbol": "600519",
        "trade_date": "2024-01-02",
        "adjust": "qfq",
        "open": 100.0,
        "high": 102.0,
        "low": 99.0,
        "close": 101.0,
        "volume": 1000,
        "amount": 101000.0,
        "outstanding_share": 100000,
        "turnover": 0.01,
        "source_batch": "TESTBATCH",
    }
    row.update(over)
    return row


@pytest.fixture()
def fresh_db(tmp_path: Path) -> Path:
    path = tmp_path / "test.db"
    db.init_db(path, reset=True)
    return path


# ---------------------------------------------------------------- 初始化


def test_init_db_creates_all_tables_and_index(fresh_db: Path):
    conn = db.connect(fresh_db)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert set(db.TABLE_NAMES).issubset(tables)
        index = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index' AND name = 'idx_prices_symbol_adjust_date'"
        ).fetchone()
        assert index is not None
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()


def test_init_db_reset_is_repeatable(tmp_path: Path):
    path = tmp_path / "test.db"
    db.init_db(path, reset=True)
    conn = db.connect(path)
    db.upsert_companies(conn, [make_company()])
    assert db.table_counts(conn)["companies"] == 1

    db.init_db(path, reset=True)  # 再次初始化：表被重建，数据清空
    conn2 = db.connect(path)
    try:
        assert db.table_counts(conn2)["companies"] == 0
        assert db.table_counts(conn2)["prices"] == 0
        db.upsert_companies(conn2, [make_company()])
        assert db.table_counts(conn2)["companies"] == 1
    finally:
        conn2.close()
        conn.close()


def test_init_db_no_reset_keeps_data(fresh_db: Path):
    conn = db.connect(fresh_db)
    db.upsert_companies(conn, [make_company()])
    conn.close()
    db.init_db(fresh_db, reset=False)
    conn = db.connect(fresh_db)
    try:
        assert db.table_counts(conn)["companies"] == 1
    finally:
        conn.close()


# ---------------------------------------------------------------- 读写与约束


def test_companies_upsert_and_price_roundtrip(fresh_db: Path):
    conn = db.connect(fresh_db)
    try:
        db.upsert_companies(conn, [make_company()])
        db.upsert_companies(conn, [make_company(name="贵州茅台酒股份有限公司")])  # upsert 覆盖
        name = conn.execute("SELECT name FROM companies WHERE symbol = '600519'").fetchone()[0]
        assert name == "贵州茅台酒股份有限公司"

        rows = [make_price_row(), make_price_row(trade_date="2024-01-03", close=102.0)]
        frame = pd.DataFrame(rows)
        assert db.insert_prices(conn, frame) == 2

        df = db.query_df(
            "SELECT trade_date, close, volume FROM prices WHERE symbol = ? AND adjust = ? ORDER BY trade_date",
            ("600519", "qfq"),
            conn=conn,
        )
        assert list(df["trade_date"]) == ["2024-01-02", "2024-01-03"]
        assert list(df["close"]) == [101.0, 102.0]
        assert list(df["volume"]) == [1000, 1000]
    finally:
        conn.close()


def test_foreign_key_rejects_unknown_symbol(fresh_db: Path):
    conn = db.connect(fresh_db)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            db.insert_prices(conn, pd.DataFrame([make_price_row(symbol="999999")]))
    finally:
        conn.close()


def test_primary_key_rejects_duplicate_price(fresh_db: Path):
    conn = db.connect(fresh_db)
    try:
        db.upsert_companies(conn, [make_company()])
        db.insert_prices(conn, pd.DataFrame([make_price_row()]))
        with pytest.raises(sqlite3.IntegrityError):
            db.insert_prices(conn, pd.DataFrame([make_price_row()]))
    finally:
        conn.close()


@pytest.mark.parametrize(
    "over",
    [
        {"adjust": "bad"},
        {"volume": -1},
        {"close": 0.0},
        {"low": -5.0},
        {"trade_date": "2024/01/02"},
    ],
)
def test_check_constraints_reject_invalid_price_values(fresh_db: Path, over):
    conn = db.connect(fresh_db)
    try:
        db.upsert_companies(conn, [make_company()])
        with pytest.raises(sqlite3.IntegrityError):
            db.insert_prices(conn, pd.DataFrame([make_price_row(**over)]))
    finally:
        conn.close()


def test_companies_check_constraints(fresh_db: Path):
    conn = db.connect(fresh_db)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            db.upsert_companies(conn, [make_company(symbol="60051")])  # 不是 6 位
        with pytest.raises(sqlite3.IntegrityError):
            db.upsert_companies(conn, [make_company(exchange="HK")])
        with pytest.raises(sqlite3.IntegrityError):
            db.upsert_companies(conn, [make_company(role="boss")])
    finally:
        conn.close()


def test_nullable_optional_price_fields_allowed(fresh_db: Path):
    conn = db.connect(fresh_db)
    try:
        db.upsert_companies(conn, [make_company()])
        row = make_price_row(amount=None, outstanding_share=None, turnover=None)
        db.insert_prices(conn, pd.DataFrame([row]))
        out = db.query_df("SELECT amount, outstanding_share, turnover FROM prices", conn=conn)
        assert out.iloc[0].isna().all()
    finally:
        conn.close()


def test_financials_table_is_ready_but_empty(fresh_db: Path):
    conn = db.connect(fresh_db)
    try:
        assert db.table_counts(conn)["financials"] == 0
        db.upsert_companies(conn, [make_company()])
        with conn:
            conn.execute(
                """INSERT INTO financials (symbol, report_period, period_type, statement_scope,
                       revenue, gross_profit, net_profit, net_profit_attributable, total_assets,
                       total_liabilities, total_equity, equity_attributable, operating_cash_flow,
                       source, source_version, fetched_at)
                   VALUES ('600519', '2024-12-31', 'annual', 'consolidated',
                       1000, 900, 500, 480, 5000, 1000, 4000, 3800, 550, 'test', '0', '2026-12-17')"""
            )
        row = conn.execute("SELECT revenue, period_type FROM financials").fetchone()
        assert row["revenue"] == 1000 and row["period_type"] == "annual"
        with pytest.raises(sqlite3.IntegrityError):  # 主键重复
            with conn:
                conn.execute(
                    "INSERT INTO financials (symbol, report_period, period_type, statement_scope) "
                    "VALUES ('600519', '2024-12-31', 'annual', 'consolidated')"
                )
        with pytest.raises(sqlite3.IntegrityError):  # 非法期间类型
            with conn:
                conn.execute(
                    "INSERT INTO financials (symbol, report_period, period_type, statement_scope) "
                    "VALUES ('600519', '2024-09-30', 'half', 'consolidated')"
                )
    finally:
        conn.close()


# ---------------------------------------------------------------- 只读视图（口径防护）


def test_readonly_views_exist_and_filter_by_dimension(fresh_db: Path):
    conn = db.connect(fresh_db)
    try:
        views = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'view'")}
        assert {
            "v_financials_annual",
            "v_financials_quarter",
            "v_financials_ttm",
            "v_prices_qfq",
            "v_prices_none",
        }.issubset(views)

        db.upsert_companies(conn, [make_company()])
        db.insert_prices(
            conn,
            pd.DataFrame(
                [
                    make_price_row(adjust="qfq", trade_date="2024-01-02"),
                    make_price_row(adjust="none", trade_date="2024-01-02"),
                    make_price_row(adjust="qfq", trade_date="2024-01-03"),
                ]
            ),
        )
        for period_type in ("annual", "quarter", "ttm"):
            with conn:
                conn.execute(
                    """INSERT INTO financials (symbol, report_period, period_type, statement_scope,
                           revenue, source, source_version, fetched_at)
                       VALUES ('600519', '2024-12-31', ?, 'consolidated', 1000, 'test', '0', '2026-12-17')""",
                    (period_type,),
                )

        assert int(db.query_df("SELECT COUNT(*) AS n FROM v_prices_qfq", conn=conn).iloc[0]["n"]) == 2
        assert int(db.query_df("SELECT COUNT(*) AS n FROM v_prices_none", conn=conn).iloc[0]["n"]) == 1
        for view in ("v_financials_annual", "v_financials_quarter", "v_financials_ttm"):
            assert int(db.query_df(f"SELECT COUNT(*) AS n FROM {view}", conn=conn).iloc[0]["n"]) == 1
        # 视图与基表显式过滤结果一致
        base = db.query_df("SELECT COUNT(*) AS n FROM financials WHERE period_type = 'ttm'", conn=conn)
        assert int(base.iloc[0]["n"]) == int(
            db.query_df("SELECT COUNT(*) AS n FROM v_financials_ttm", conn=conn).iloc[0]["n"]
        )
    finally:
        conn.close()


def test_init_db_reset_twice_recreates_views(tmp_path: Path):
    """reset 连跑两次不能因视图残留而失败（schema.sql 必须先 DROP VIEW IF EXISTS）。"""
    path = tmp_path / "views.db"
    db.init_db(path, reset=True)
    db.init_db(path, reset=True)
    conn = db.connect(path)
    try:
        views = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'view'")}
        assert {"v_financials_annual", "v_prices_qfq"}.issubset(views)
    finally:
        conn.close()


def test_trade_calendar_and_schema_meta(fresh_db: Path):
    import datetime as dt

    conn = db.connect(fresh_db)
    try:
        n = db.insert_trade_calendar(conn, [dt.date(2024, 1, 2), "2024-01-03", dt.date(2024, 1, 4)])
        assert n == 3
        assert db.table_counts(conn)["trade_calendar"] == 3
        # 重复写入是 replace，不报错也不增行
        db.insert_trade_calendar(conn, ["2024-01-02"])
        assert db.table_counts(conn)["trade_calendar"] == 3

        db.set_meta(conn, {"schema_version": "1.0", "built_at": "t1"})
        db.set_meta(conn, {"built_at": "t2", "symbols": "600519"})
        meta = db.get_meta(conn)
        assert meta == {"built_at": "t2", "schema_version": "1.0", "symbols": "600519"}
    finally:
        conn.close()


def test_replace_prices_for_symbol(fresh_db: Path):
    conn = db.connect(fresh_db)
    try:
        db.upsert_companies(conn, [make_company()])
        db.insert_prices(conn, pd.DataFrame([make_price_row(), make_price_row(trade_date="2024-01-03")]))
        n = db.replace_prices_for_symbol(conn, "600519", [pd.DataFrame([make_price_row(trade_date="2024-02-01")])])
        assert n == 1
        out = db.query_df("SELECT trade_date FROM prices", conn=conn)
        assert list(out["trade_date"]) == ["2024-02-01"]
    finally:
        conn.close()


def test_query_df_requires_existing_db(tmp_path: Path):
    missing = tmp_path / "nope" / "missing.db"
    # sqlite3 会自动建空库 -> 查询不存在的表应报错（pandas 3 包装为 DatabaseError）
    with pytest.raises((sqlite3.OperationalError, pd.errors.DatabaseError)):
        db.query_df("SELECT * FROM prices", db_path=missing)


# ---------------------------------------------------------------- 命名 SQL 解析


def test_load_named_queries(tmp_path: Path):
    sql_file = tmp_path / "q.sql"
    sql_file.write_text(
        "-- 文件头说明\n"
        "-- name: first_query\n"
        "-- desc: 第一条说明\n"
        "SELECT 1 AS a;\n"
        "\n"
        "-- name: second_query\n"
        "SELECT 2 AS b\n"
        "FROM (SELECT 1)\n"
        "ORDER BY b;\n",
        encoding="utf-8",
    )
    queries = db.load_named_queries(sql_file)
    assert [q["name"] for q in queries] == ["first_query", "second_query"]
    assert queries[0]["desc"] == "第一条说明"
    assert queries[0]["sql"] == "SELECT 1 AS a"
    assert queries[1]["sql"].endswith("ORDER BY b")
    assert queries[1]["desc"] == ""


def test_load_named_queries_rejects_duplicate_names(tmp_path: Path):
    sql_file = tmp_path / "q.sql"
    sql_file.write_text("-- name: dup\nSELECT 1;\n-- name: dup\nSELECT 2;\n", encoding="utf-8")
    with pytest.raises(ValueError, match="重复"):
        db.load_named_queries(sql_file)


def test_real_query_file_parses_with_at_least_8_queries():
    from config import settings

    queries = db.load_named_queries(settings.QUERIES_DIR / "week2_practice.sql")
    assert len(queries) >= 8
    names = [q["name"] for q in queries]
    assert len(names) == len(set(names))
    for q in queries:
        assert q["sql"].strip()
        assert not q["sql"].strip().endswith(";")
        assert q["desc"], f"{q['name']} 缺少 -- desc 说明"
