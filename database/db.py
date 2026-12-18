"""SQLite 访问层：连接、初始化、批量加载、查询、命名 SQL 解析。

设计取舍：
- 直接用标准库 ``sqlite3`` + ``pandas.read_sql_query``，不引入 ORM——对 SQL 初学者更透明；
- ``init_db(reset=True)`` 在一个连接里执行 ``schema.sql``（DROP + CREATE），可重复初始化；
- 所有写入走参数化的 ``executemany``，不做字符串拼接；
- 外键约束在每个连接上 ``PRAGMA foreign_keys = ON`` 强制开启。
"""

from __future__ import annotations

import math
import re
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = ROOT / "database" / "equity.db"
SCHEMA_PATH = ROOT / "database" / "schema.sql"
QUERIES_DIR = ROOT / "database" / "queries"

TABLE_NAMES: tuple[str, ...] = ("companies", "prices", "financials", "trade_calendar", "schema_meta")

PRICE_COLUMNS: tuple[str, ...] = (
    "symbol",
    "trade_date",
    "adjust",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
    "outstanding_share",
    "turnover",
    "source_batch",
)

COMPANY_COLUMNS: tuple[str, ...] = ("symbol", "exchange", "name", "role", "currency", "updated_at")

FINANCIAL_COLUMNS: tuple[str, ...] = (
    "symbol",
    "report_period",
    "period_type",
    "statement_scope",
    "currency",
    "unit",
    "revenue",
    "gross_profit",
    "net_profit",
    "net_profit_attributable",
    "total_assets",
    "total_liabilities",
    "total_equity",
    "equity_attributable",
    "operating_cash_flow",
    "r_and_d_expense",
    "source",
    "source_version",
    "fetched_at",
    "source_batch",
)


# ---------------------------------------------------------------- 连接与初始化


def connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    """打开（不存在则创建）SQLite 连接，并开启外键约束。"""
    path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _has_schema(conn: sqlite3.Connection) -> bool:
    placeholders = ",".join("?" for _ in TABLE_NAMES)
    row = conn.execute(
        f"SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name IN ({placeholders})",
        TABLE_NAMES,
    ).fetchone()
    return int(row[0]) == len(TABLE_NAMES)


def init_db(
    db_path: Path | str | None = None,
    *,
    reset: bool = True,
    schema_path: Path | str | None = None,
) -> None:
    """初始化数据库结构。

    ``reset=True``：删除并按 ``schema.sql`` 重建全部表（重复执行结果一致）。
    ``reset=False``：库不存在/缺表时才建表，已有数据保留。
    """
    path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    schema = Path(schema_path) if schema_path is not None else SCHEMA_PATH
    conn = connect(path)
    try:
        if reset or not _has_schema(conn):
            # DROP 父表前先关外键（PRAGMA 须在事务外执行）
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.executescript(schema.read_text(encoding="utf-8"))
            conn.execute("PRAGMA foreign_keys = ON")
            conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- 写入


def _to_sql_value(value: Any) -> Any:
    """把 pandas / numpy 标量转成 sqlite3 可接受的 Python 原生类型；缺失 -> NULL。"""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, float) and math.isnan(value):
        return None
    if hasattr(value, "item"):  # numpy 标量 / pandas NA 之外的可转标量
        try:
            return value.item()
        except (ValueError, AttributeError):
            return value
    return value


def upsert_companies(conn: sqlite3.Connection, rows: Sequence[Mapping[str, Any]]) -> int:
    """写入/更新公司主数据。每行需含 symbol, exchange, name, role, currency, updated_at。"""
    sql = """
        INSERT INTO companies (symbol, exchange, name, role, currency, updated_at)
        VALUES (:symbol, :exchange, :name, :role, :currency, :updated_at)
        ON CONFLICT(symbol) DO UPDATE SET
            exchange = excluded.exchange,
            name = excluded.name,
            role = excluded.role,
            currency = excluded.currency,
            updated_at = excluded.updated_at
    """
    records = [dict(r) for r in rows]
    with conn:
        conn.executemany(sql, records)
    return len(records)


def insert_prices(conn: sqlite3.Connection, frame: pd.DataFrame) -> int:
    """批量写入 prices（12 列全量），返回写入行数。重复主键盘触发 IntegrityError。"""
    missing = [c for c in PRICE_COLUMNS if c not in frame.columns]
    if missing:
        raise ValueError(f"prices DataFrame 缺少列：{missing}")
    placeholders = ",".join("?" for _ in PRICE_COLUMNS)
    sql = f"INSERT INTO prices ({','.join(PRICE_COLUMNS)}) VALUES ({placeholders})"
    records = [tuple(_to_sql_value(v) for v in row) for row in frame[list(PRICE_COLUMNS)].itertuples(index=False, name=None)]
    with conn:
        conn.executemany(sql, records)
    return len(records)


def replace_prices_for_symbol(conn: sqlite3.Connection, symbol: str, frames: Iterable[pd.DataFrame]) -> int:
    """删除某只股票的全部行情后重新写入（``--no-reset`` 增量重载用）。"""
    total = 0
    with conn:
        conn.execute("DELETE FROM prices WHERE symbol = ?", (symbol,))
    for frame in frames:
        total += insert_prices(conn, frame)
    return total


def insert_financials(conn: sqlite3.Connection, frame: pd.DataFrame) -> int:
    """批量写入 financials（18 列全量），返回写入行数。重复主键盘触发 IntegrityError。"""
    missing = [c for c in FINANCIAL_COLUMNS if c not in frame.columns]
    if missing:
        raise ValueError(f"financials DataFrame 缺少列：{missing}")
    placeholders = ",".join("?" for _ in FINANCIAL_COLUMNS)
    sql = f"INSERT INTO financials ({','.join(FINANCIAL_COLUMNS)}) VALUES ({placeholders})"
    records = [
        tuple(_to_sql_value(v) for v in row)
        for row in frame[list(FINANCIAL_COLUMNS)].itertuples(index=False, name=None)
    ]
    with conn:
        conn.executemany(sql, records)
    return len(records)


def replace_financials_for_symbol(conn: sqlite3.Connection, symbol: str, frame: pd.DataFrame) -> int:
    """删除某只股票的全部财务数据后重新写入（``--no-reset`` 增量重载用）。"""
    with conn:
        conn.execute("DELETE FROM financials WHERE symbol = ?", (symbol,))
    return insert_financials(conn, frame)


def insert_trade_calendar(conn: sqlite3.Connection, dates: Iterable[Any]) -> int:
    """写入交易日（is_open = 1）。接受 datetime.date / 'YYYY-MM-DD' 字符串。"""
    records = []
    for d in dates:
        text = d if isinstance(d, str) else d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else str(d)
        records.append((text, 1))
    with conn:
        conn.executemany("INSERT OR REPLACE INTO trade_calendar (cal_date, is_open) VALUES (?, ?)", records)
    return len(records)


def set_meta(conn: sqlite3.Connection, mapping: Mapping[str, Any]) -> None:
    """写入/更新 schema_meta（键值表）。"""
    records = [(str(k), str(v)) for k, v in mapping.items()]
    with conn:
        conn.executemany(
            "INSERT INTO schema_meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            records,
        )


def get_meta(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT key, value FROM schema_meta ORDER BY key").fetchall()
    return {row["key"]: row["value"] for row in rows}


# ---------------------------------------------------------------- 读取


def table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """返回各表行数（只统计存在的表）。"""
    counts: dict[str, int] = {}
    existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for table in TABLE_NAMES:
        if table in existing:
            counts[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    return counts


def query_df(
    sql: str,
    params: Sequence[Any] = (),
    *,
    conn: sqlite3.Connection | None = None,
    db_path: Path | str | None = None,
) -> pd.DataFrame:
    """执行 SELECT 并返回 DataFrame。可传入已有连接，或按 ``db_path`` 临时开连接。"""
    own = conn is None
    if own:
        conn = connect(db_path)
    try:
        return pd.read_sql_query(sql, conn, params=tuple(params))
    finally:
        if own:
            conn.close()


# ---------------------------------------------------------------- 命名 SQL 文件解析


_NAME_RE = re.compile(r"^--\s*name:\s*([A-Za-z0-9_]+)\s*$")
_DESC_RE = re.compile(r"^--\s*desc:\s*(.+?)\s*$")


def load_named_queries(path: Path | str) -> list[dict[str, str]]:
    """解析 ``-- name: xxx`` 分隔的 SQL 文件。

    返回列表，每项 ``{"name": str, "desc": str, "sql": str}``；
    ``-- desc:`` 行作为说明（不进入 SQL 本体）；SQL 末尾分号会被去掉。
    """
    queries: list[dict[str, str]] = []
    current_name: str | None = None
    current_desc = ""
    buffer: list[str] = []

    def flush() -> None:
        if current_name is None:
            return
        sql = "\n".join(buffer).strip().rstrip(";").strip()
        queries.append({"name": current_name, "desc": current_desc, "sql": sql})

    for line in Path(path).read_text(encoding="utf-8").splitlines():
        name_match = _NAME_RE.match(line)
        if name_match:
            flush()
            current_name = name_match.group(1)
            current_desc = ""
            buffer = []
            continue
        if current_name is None:
            continue  # 文件头部说明
        desc_match = _DESC_RE.match(line)
        if desc_match and not buffer:
            current_desc = desc_match.group(1)
            continue
        buffer.append(line)
    flush()
    names = [q["name"] for q in queries]
    if len(names) != len(set(names)):
        raise ValueError(f"SQL 文件中存在重复的查询名：{names}")
    return queries
