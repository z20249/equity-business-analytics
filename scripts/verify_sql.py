"""第 2 周：SQL 练习查询 vs pandas 独立实现，逐条核对（验收：SQL 与 pandas 抽样核对一致）。

用法（项目根目录）：
    .\\.venv\\Scripts\\python.exe scripts\\verify_sql.py

流程：
 1. 从 database/equity.db 读取 prices / companies / trade_calendar；
 2. 逐条执行 database/queries/week2_practice.sql 中的命名查询；
 3. 每条查询同时用 pandas **独立**算一遍（不读 SQL 结果），按主键对齐比较（浮点容差 rtol=1e-6, atol=1e-6）；
 4. 输出 reports/sql_checks/week2_sql_checks.md，全部一致退出码 0，否则 1。
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402
from database import db  # noqa: E402
from src.data.market_provider import CN_TZ  # noqa: E402

QUERIES_PATH = settings.QUERIES_DIR / "week2_practice.sql"
DEFAULT_REPORT = settings.SQL_CHECKS_DIR / "week2_sql_checks.md"

PERIOD_START = "2025-01-02"
PERIOD_END = "2025-12-31"
LATEST_N = 30
RTOL = 1e-6
ATOL = 1e-6


# ---------------------------------------------------------------- pandas 独立实现


def _qfq(ctx: dict[str, Any]) -> pd.DataFrame:
    p = ctx["prices"]
    return p[p["adjust"] == "qfq"]


def _none(ctx: dict[str, Any]) -> pd.DataFrame:
    p = ctx["prices"]
    return p[p["adjust"] == "none"]


def pd_latest_30_trading_days(ctx: dict[str, Any]) -> pd.DataFrame:
    qfq = _qfq(ctx).sort_values(["symbol", "trade_date"], ascending=[True, False])
    tail = qfq.groupby("symbol", group_keys=False).head(LATEST_N)
    return (
        tail.sort_values(["symbol", "trade_date"])[["symbol", "trade_date", "close", "volume"]]
        .reset_index(drop=True)
    )


def pd_monthly_avg_close(ctx: dict[str, Any]) -> pd.DataFrame:
    q = _qfq(ctx).copy()
    q["month"] = q["trade_date"].str.slice(0, 7)
    out = q.groupby(["symbol", "month"], as_index=False).agg(
        trading_days=("close", "size"),
        avg_close=("close", "mean"),
        min_close=("close", "min"),
        max_close=("close", "max"),
    )
    return out.sort_values(["symbol", "month"]).reset_index(drop=True)


def pd_monthly_volume(ctx: dict[str, Any]) -> pd.DataFrame:
    n = _none(ctx).copy()
    n["month"] = n["trade_date"].str.slice(0, 7)
    out = n.groupby(["symbol", "month"], as_index=False).agg(
        trading_days=("trade_date", "size"),
        total_volume=("volume", "sum"),
        total_amount=("amount", "sum"),
    )
    return out.sort_values(["symbol", "month"]).reset_index(drop=True)


def pd_period_high_low(ctx: dict[str, Any]) -> pd.DataFrame:
    q = _qfq(ctx)
    q = q[(q["trade_date"] >= "2025-01-01") & (q["trade_date"] <= PERIOD_END)]
    out = q.groupby("symbol", as_index=False).agg(
        first_date=("trade_date", "min"),
        last_date=("trade_date", "max"),
        period_high=("high", "max"),
        period_low=("low", "min"),
    )
    return out.sort_values("symbol").reset_index(drop=True)


def pd_yearly_summary(ctx: dict[str, Any]) -> pd.DataFrame:
    q = _qfq(ctx).copy()
    q["year"] = q["trade_date"].str.slice(0, 4)
    out = q.groupby(["symbol", "year"], as_index=False).agg(
        trading_days=("close", "size"),
        avg_close=("close", "mean"),
        year_high=("high", "max"),
        year_low=("low", "min"),
        total_volume=("volume", "sum"),
        total_amount=("amount", "sum"),
    )
    return out.sort_values(["symbol", "year"]).reset_index(drop=True)


def pd_missing_field_records(ctx: dict[str, Any]) -> pd.DataFrame:
    p = ctx["prices"]
    core = ["open", "high", "low", "close", "volume"]
    optional = ["amount", "outstanding_share", "turnover"]
    mask = p[core + optional].isna().any(axis=1)
    sub = p.loc[mask, ["symbol", "trade_date", "adjust"]].copy()
    sub["core_nulls"] = p.loc[mask, core].isna().sum(axis=1).astype(int).to_numpy()
    sub["optional_nulls"] = p.loc[mask, optional].isna().sum(axis=1).astype(int).to_numpy()
    return sub.sort_values(["symbol", "adjust", "trade_date"]).reset_index(drop=True)


def pd_missing_trading_days(ctx: dict[str, Any]) -> pd.DataFrame:
    q = _qfq(ctx)
    open_dates = ctx["calendar"].loc[ctx["calendar"]["is_open"] == 1, "cal_date"].astype(str).tolist()
    rows: list[tuple[str, str]] = []
    for symbol, grp in q.groupby("symbol"):
        have = set(grp["trade_date"].astype(str))
        lo, hi = min(have), max(have)
        for day in open_dates:
            if day < lo:
                continue
            if day > hi:
                break
            if day not in have:
                rows.append((str(symbol), day))
    return pd.DataFrame(rows, columns=["symbol", "missing_date"])


def pd_duplicate_records(ctx: dict[str, Any]) -> pd.DataFrame:
    p = ctx["prices"]
    counts = p.groupby(["symbol", "trade_date", "adjust"], as_index=False).size().rename(columns={"size": "row_count"})
    return counts[counts["row_count"] > 1].sort_values(["symbol", "trade_date", "adjust"]).reset_index(drop=True)


def pd_two_company_period_return(ctx: dict[str, Any]) -> pd.DataFrame:
    q = _qfq(ctx)
    q = q[(q["trade_date"] >= PERIOD_START) & (q["trade_date"] <= PERIOD_END)].sort_values(["symbol", "trade_date"])
    g = q.groupby("symbol", as_index=False).agg(
        first_date=("trade_date", "first"),
        first_close=("close", "first"),
        last_date=("trade_date", "last"),
        last_close=("close", "last"),
        trading_days=("close", "size"),
    )
    g["return_pct"] = (g["last_close"] / g["first_close"] - 1.0) * 100.0
    g = g.merge(ctx["companies"][["symbol", "name"]], on="symbol", how="left")
    cols = ["symbol", "name", "first_date", "first_close", "last_date", "last_close", "trading_days", "return_pct"]
    return g[cols].sort_values("symbol").reset_index(drop=True)


def pd_latest_close_by_adjust(ctx: dict[str, Any]) -> pd.DataFrame:
    p = ctx["prices"]
    idx = p.groupby(["symbol", "adjust"])["trade_date"].idxmax()
    out = p.loc[idx, ["symbol", "adjust", "trade_date", "close"]]
    return out.sort_values(["symbol", "adjust"]).reset_index(drop=True)


def pd_data_coverage(ctx: dict[str, Any]) -> pd.DataFrame:
    p = ctx["prices"]
    out = p.groupby(["symbol", "adjust"], as_index=False).agg(
        row_count=("trade_date", "size"),
        first_date=("trade_date", "min"),
        last_date=("trade_date", "max"),
        distinct_dates=("trade_date", "nunique"),
        source_batch=("source_batch", "min"),
    )
    return out.sort_values(["symbol", "adjust"]).reset_index(drop=True)


@dataclass(frozen=True)
class QuerySpec:
    """一条查询的核对规格：主键列、数值列、文本列、pandas 实现。"""

    keys: tuple[str, ...]
    numeric: tuple[str, ...]
    text: tuple[str, ...]
    pandas_fn: Callable[[dict[str, Any]], pd.DataFrame]


SPECS: dict[str, QuerySpec] = {
    "latest_30_trading_days": QuerySpec(
        keys=("symbol", "trade_date"), numeric=("close", "volume"), text=(), pandas_fn=pd_latest_30_trading_days
    ),
    "monthly_avg_close": QuerySpec(
        keys=("symbol", "month"),
        numeric=("trading_days", "avg_close", "min_close", "max_close"),
        text=(),
        pandas_fn=pd_monthly_avg_close,
    ),
    "monthly_volume": QuerySpec(
        keys=("symbol", "month"),
        numeric=("trading_days", "total_volume", "total_amount"),
        text=(),
        pandas_fn=pd_monthly_volume,
    ),
    "period_high_low": QuerySpec(
        keys=("symbol",),
        numeric=("period_high", "period_low"),
        text=("first_date", "last_date"),
        pandas_fn=pd_period_high_low,
    ),
    "yearly_summary": QuerySpec(
        keys=("symbol", "year"),
        numeric=("trading_days", "avg_close", "year_high", "year_low", "total_volume", "total_amount"),
        text=(),
        pandas_fn=pd_yearly_summary,
    ),
    "missing_field_records": QuerySpec(
        keys=("symbol", "trade_date", "adjust"),
        numeric=("core_nulls", "optional_nulls"),
        text=(),
        pandas_fn=pd_missing_field_records,
    ),
    "missing_trading_days": QuerySpec(
        keys=("symbol", "missing_date"), numeric=(), text=(), pandas_fn=pd_missing_trading_days
    ),
    "duplicate_records": QuerySpec(
        keys=("symbol", "trade_date", "adjust"), numeric=("row_count",), text=(), pandas_fn=pd_duplicate_records
    ),
    "two_company_period_return": QuerySpec(
        keys=("symbol",),
        numeric=("first_close", "last_close", "trading_days", "return_pct"),
        text=("name", "first_date", "last_date"),
        pandas_fn=pd_two_company_period_return,
    ),
    "latest_close_by_adjust": QuerySpec(
        keys=("symbol", "adjust"), numeric=("close",), text=("trade_date",), pandas_fn=pd_latest_close_by_adjust
    ),
    "data_coverage": QuerySpec(
        keys=("symbol", "adjust"),
        numeric=("row_count", "distinct_dates"),
        text=("first_date", "last_date", "source_batch"),
        pandas_fn=pd_data_coverage,
    ),
}


# ---------------------------------------------------------------- 比较器


def compare_frames(
    sql_df: pd.DataFrame,
    pd_df: pd.DataFrame,
    *,
    keys: tuple[str, ...],
    numeric: tuple[str, ...],
    text: tuple[str, ...],
    rtol: float = RTOL,
    atol: float = ATOL,
) -> tuple[bool, str]:
    """按主键对齐比较 SQL 结果与 pandas 结果。返回 (是否一致, 说明)。"""
    expected = list(keys) + list(numeric) + list(text)
    if set(sql_df.columns) != set(expected):
        return False, f"SQL 返回列不一致：{list(sql_df.columns)}，期望 {expected}"
    if set(pd_df.columns) != set(expected):
        return False, f"pandas 实现列名与预期不一致：{list(pd_df.columns)}"

    s = sql_df[expected].copy()
    p = pd_df[expected].copy()
    for col in numeric:
        s[col] = pd.to_numeric(s[col], errors="coerce").astype("float64")
        p[col] = pd.to_numeric(p[col], errors="coerce").astype("float64")
    for col in text:
        s[col] = s[col].astype(str)
        p[col] = p[col].astype(str)

    if len(s) != len(p):
        return False, f"行数不一致：SQL={len(s)} 行，pandas={len(p)} 行"
    if len(s) == 0:
        return True, "两边均为 0 行"

    s = s.sort_values(list(keys)).reset_index(drop=True)
    p = p.sort_values(list(keys)).reset_index(drop=True)
    for col in keys:
        if not (s[col].astype(str).to_numpy() == p[col].astype(str).to_numpy()).all():
            return False, f"主键列 {col} 不一致"
    for col in numeric:
        a = s[col].to_numpy(dtype=float)
        b = p[col].to_numpy(dtype=float)
        if not np.allclose(a, b, rtol=rtol, atol=atol, equal_nan=True):
            finite = np.isfinite(a - b)
            max_abs = float(np.max(np.abs(a[finite] - b[finite]))) if finite.any() else float("nan")
            return False, f"数值列 {col} 不一致（最大绝对差 {max_abs:.6g}）"
    for col in text:
        if not (s[col].to_numpy() == p[col].to_numpy()).all():
            return False, f"文本列 {col} 不一致"
    return True, f"{len(s)} 行全部一致"


# ---------------------------------------------------------------- 主流程


def _md_cell(value: Any) -> str:
    text = str(value).replace("|", "\\|").replace("\n", " ")
    return text


def _preview_markdown(df: pd.DataFrame, *, max_rows: int = 5) -> str:
    if df.empty:
        return "（0 行）"
    disp = df.head(max_rows).copy()
    for col in disp.columns:
        if pd.api.types.is_float_dtype(disp[col]):
            disp[col] = disp[col].round(4)
    lines = ["| " + " | ".join(_md_cell(c) for c in disp.columns) + " |",
             "| " + " | ".join("---" for _ in disp.columns) + " |"]
    for row in disp.itertuples(index=False, name=None):
        lines.append("| " + " | ".join(_md_cell(v) for v in row) + " |")
    return "\n".join(lines)


def run_checks(db_path: Path, queries_path: Path) -> list[dict[str, Any]]:
    prices = db.query_df("SELECT * FROM prices", db_path=db_path)
    companies = db.query_df("SELECT symbol, name FROM companies", db_path=db_path)
    calendar = db.query_df("SELECT cal_date, is_open FROM trade_calendar ORDER BY cal_date", db_path=db_path)
    if prices.empty:
        raise RuntimeError(f"数据库 {db_path} 的 prices 表为空，请先运行 scripts/build_database.py --reset")
    ctx: dict[str, Any] = {"prices": prices, "companies": companies, "calendar": calendar}

    queries = db.load_named_queries(queries_path)
    results: list[dict[str, Any]] = []
    for query in queries:
        name = query["name"]
        if name not in SPECS:
            results.append(
                {"name": name, "desc": query["desc"], "ok": False, "note": "未在 verify_sql.py 中登记 pandas 实现", "sql_df": None}
            )
            continue
        spec = SPECS[name]
        sql_df = db.query_df(query["sql"], db_path=db_path)
        pd_df = spec.pandas_fn(ctx)
        ok, note = compare_frames(sql_df, pd_df, keys=spec.keys, numeric=spec.numeric, text=spec.text)
        results.append(
            {"name": name, "desc": query["desc"], "ok": ok, "note": note, "sql_df": sql_df, "sql_rows": len(sql_df), "pd_rows": len(pd_df)}
        )
    return results


def _rel(path: Path) -> str:
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def render_report(results: list[dict[str, Any]], *, db_path: Path, queries_path: Path) -> str:
    total = len(results)
    passed = sum(1 for r in results if r["ok"])
    generated_at = datetime.now(CN_TZ).isoformat(timespec="seconds")
    lines: list[str] = []
    lines.append("# 第 2 周 SQL 与 pandas 核对报告")
    lines.append("")
    lines.append(f"- 生成时间：{generated_at}")
    lines.append(f"- 数据库：`{_rel(db_path)}`")
    lines.append(f"- 查询文件：`{_rel(queries_path)}`")
    lines.append(
        f"- 核对口径：价格/收益率用 `adjust='qfq'`；成交量/成交额用 `adjust='none'`；"
        f"区间示例 `{PERIOD_START}` ~ `{PERIOD_END}`；最近 {LATEST_N} 个交易日按各股最新交易日回数"
    )
    lines.append(f"- 浮点容差：rtol={RTOL}, atol={ATOL}")
    lines.append(f"- 结果：**{passed} / {total} 条一致**" + ("（全部通过）" if passed == total else "（存在不一致，见明细）"))
    lines.append("")
    lines.append("| # | 查询名 | 说明 | SQL 行数 | pandas 行数 | 结果 |")
    lines.append("|---|---|---|---|---|---|")
    for i, r in enumerate(results, start=1):
        lines.append(
            f"| {i} | `{r['name']}` | {_md_cell(r.get('desc', ''))} | {r.get('sql_rows', '—')} | "
            f"{r.get('pd_rows', '—')} | {'✅ 一致' if r['ok'] else '❌ 不一致'} |"
        )
    lines.append("")
    lines.append("## 明细")
    lines.append("")
    for i, r in enumerate(results, start=1):
        lines.append(f"### {i}. `{r['name']}` — {'一致' if r['ok'] else '不一致'}")
        lines.append("")
        if r.get("desc"):
            lines.append(f"- 说明：{r['desc']}")
        lines.append(f"- 核对结论：{r['note']}")
        lines.append("")
        if r.get("sql_df") is not None:
            lines.append(f"SQL 结果预览（前 5 行）：")
            lines.append("")
            lines.append(_preview_markdown(r["sql_df"]))
            lines.append("")
    lines.append("> 说明：pandas 实现与 SQL 各自独立计算（pandas 不读 SQL 结果），按主键对齐后逐列比较数值与文本。")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SQL 练习查询 vs pandas 逐条核对")
    parser.add_argument("--db-path", default=str(settings.DB_PATH))
    parser.add_argument("--queries", default=str(QUERIES_PATH))
    parser.add_argument("--out", default=str(DEFAULT_REPORT))
    args = parser.parse_args(argv)

    db_path = Path(args.db_path)
    queries_path = Path(args.queries)
    out_path = Path(args.out)

    try:
        results = run_checks(db_path, queries_path)
    except Exception as exc:  # 读库失败等
        print(f"核对失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    report = render_report(results, db_path=db_path, queries_path=queries_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")

    passed = sum(1 for r in results if r["ok"])
    for r in results:
        flag = "PASS" if r["ok"] else "FAIL"
        print(f"[{flag}] {r['name']:28s} {r['note']}")
    print(f"\n核对结果：{passed}/{len(results)} 条一致；报告：{out_path}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
