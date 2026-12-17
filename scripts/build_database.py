"""一键重建 SQLite 数据库（清洗 raw 快照 -> processed CSV -> 建表 -> 加载）。

第 2 周：行情日线（prices）；第 3 周起：财务数据（financials）。

用法（项目根目录，PowerShell）：
    .\\.venv\\Scripts\\python.exe scripts\\build_database.py --reset
    .\\.venv\\Scripts\\python.exe scripts\\build_database.py --no-reset   # 保留其他数据，仅重载所选标的

流程：
 1. 在 data/raw/<代码>/ 下找每个复权口径**最新**的行情快照并校验 sha256；
 2. 清洗行情（cleaning.clean_prices），写 data/processed/<代码>/<代码>_<复权>_clean_<批次>.csv；
    （若 data/raw/financials/<代码>/ 存在财报快照，同样清洗为 annual/quarter/ttm 三口径并写 processed CSV）
 3. 执行 database/schema.sql 重建表（--reset；DROP+CREATE，可重复初始化）；
 4. 写入 companies / prices / financials / trade_calendar / schema_meta；
 5. 打印核对摘要（清洗摘要、各表行数）。

退出码：0 = 成功；2 = 参数/清洗/数据源/数据库错误。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402
from database import db  # noqa: E402
from src.data.cleaning import (  # noqa: E402
    CSV_ENCODING,
    CleaningError,
    clean_prices,
    find_latest_snapshots,
    write_clean_csv,
)
from src.data.financials_cleaning import (  # noqa: E402
    DEFAULT_START_DATE as FINANCIALS_DEFAULT_START,
    FinancialsCleaningError,
    build_financials,
    find_latest_financial_snapshots,
    write_financials_csv,
)
from src.data.market_provider import CN_TZ, MarketDataError, fetch_trade_calendar, normalize_symbol  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="清洗 raw 行情快照并重建 SQLite 数据库（可重复初始化）。",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--reset", action=argparse.BooleanOptionalAction, default=True, help="是否 DROP+CREATE 全量重建")
    parser.add_argument("--symbols", nargs="*", default=None, help="要入库的代码列表；缺省为 data/raw 下全部标的")
    parser.add_argument("--db-path", default=str(settings.DB_PATH), help="SQLite 文件路径")
    parser.add_argument("--raw-dir", default=str(settings.RAW_DIR), help="行情原始快照根目录")
    parser.add_argument("--financials-dir", default=str(settings.RAW_DIR / "financials"), help="财报原始快照根目录")
    parser.add_argument("--processed-dir", default=str(settings.PROCESSED_DIR), help="清洗结果输出根目录")
    parser.add_argument("--financials-start", default=FINANCIALS_DEFAULT_START, help="financials 输出的最早报告期")
    parser.add_argument(
        "--allow-shrink",
        action="store_true",
        help="允许使用覆盖缩水的最新快照（行数变少或日期跨度变窄时默认报错防呆）",
    )
    return parser


def _display(path: Path) -> str:
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def discover_symbols(raw_dir: Path) -> list[str]:
    """data/raw 下含 meta.json 的标的目录（目录名即 6 位代码）。"""
    if not raw_dir.exists():
        return []
    found = []
    for child in sorted(raw_dir.iterdir()):
        if child.is_dir() and any(child.glob("*.meta.json")):
            found.append(normalize_symbol(child.name)[0])
    return found


def load_trade_calendar(processed_dir: Path) -> tuple[list[str], str]:
    """获取交易日历：优先在线（新浪），失败时退回本地缓存 CSV。返回 (日期列表, 来源说明)。"""
    cache = processed_dir / "trade_calendar.csv"
    try:
        dates = fetch_trade_calendar()
        cal_dates = [d.strftime("%Y-%m-%d") for d in dates]
        cache.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame({"cal_date": cal_dates}).to_csv(cache, index=False, encoding="utf-8", lineterminator="\n")
        return cal_dates, "akshare.tool_trade_date_hist_sina（本次在线获取）"
    except MarketDataError as exc:
        if cache.exists():
            cached = pd.read_csv(cache)["cal_date"].astype(str).tolist()
            return cached, f"本地缓存 {_display(cache)}（在线获取失败：{exc}）"
        raise


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    raw_dir = Path(args.raw_dir)
    financials_dir = Path(args.financials_dir)
    processed_dir = Path(args.processed_dir)
    db_path = Path(args.db_path)

    try:
        symbols = [normalize_symbol(s)[0] for s in (args.symbols or discover_symbols(raw_dir))]
        symbols = list(dict.fromkeys(symbols))  # 去重保序
        if not symbols:
            print(f"未在 {raw_dir} 下找到任何标的快照，请先运行 scripts/fetch_market_data.py", file=sys.stderr)
            return 2
        for code in symbols:
            if code not in settings.COMPANIES:
                raise CleaningError(f"标的 {code} 未在 config/settings.py 的 COMPANIES 中登记（名称/角色/交易所）")

        cal_dates, cal_source = load_trade_calendar(processed_dir)
        now = datetime.now(CN_TZ).isoformat(timespec="seconds")

        # ---- 1) 清洗：raw 快照 -> 标准长表 -> processed CSV ----
        prepared: list[dict] = []
        batches: dict[str, str] = {}
        for code in symbols:
            snaps = find_latest_snapshots(raw_dir, code, allow_shrink=args.allow_shrink)
            for adjust in settings.DEFAULT_ADJUSTS:
                if adjust not in snaps:
                    raise CleaningError(
                        f"{code} 缺少 {adjust} 口径的快照（现有：{sorted(snaps)}）；"
                        f"请先运行 scripts/fetch_market_data.py --symbol {code} --years 5"
                    )
                snap = snaps[adjust]
                raw = pd.read_csv(snap["csv_path"], encoding=CSV_ENCODING)
                cleaned = clean_prices(raw, symbol=code, adjust=adjust, source_batch=snap["batch"])
                out_path = write_clean_csv(cleaned, processed_dir, code, adjust, snap["batch"])
                prepared.append(
                    {"symbol": code, "adjust": adjust, "frame": cleaned.frame, "summary": cleaned.summary, "path": out_path}
                )
                batches[f"{code}:{adjust}"] = snap["batch"]

        # ---- 1b) 清洗财报（可选：存在 data/raw/financials/<代码>/ 时执行） ----
        fin_prepared: list[dict] = []
        fin_batches: dict[str, str] = {}
        fin_skipped: list[str] = []
        for code in symbols:
            folder = financials_dir / code
            if not folder.exists() or not any(folder.glob("*.meta.json")):
                fin_skipped.append(code)
                continue
            f_snaps = find_latest_financial_snapshots(financials_dir, code, allow_shrink=args.allow_shrink)
            income = pd.read_csv(f_snaps["income"]["csv_path"], encoding=CSV_ENCODING)
            balance = pd.read_csv(f_snaps["balance"]["csv_path"], encoding=CSV_ENCODING)
            cashflow = pd.read_csv(f_snaps["cashflow"]["csv_path"], encoding=CSV_ENCODING)
            f_batch = f_snaps["income"]["batch"]
            f_clean = build_financials(
                code,
                income,
                balance,
                cashflow,
                source_batch=f_batch,
                start_date=args.financials_start,
                source=str(f_snaps["income"]["meta"].get("source", "akshare")),
                source_version=str(f_snaps["income"]["meta"].get("source_version", "")),
                fetched_at=str(f_snaps["income"]["meta"].get("fetched_at", "")),
            )
            f_path = write_financials_csv(f_clean, processed_dir, code, f_batch)
            fin_prepared.append(
                {"symbol": code, "frame": f_clean.frame, "summary": f_clean.summary, "path": f_path}
            )
            fin_batches[code] = f_batch

        # ---- 2) 建库 ----
        db.init_db(db_path, reset=args.reset)
        conn = db.connect(db_path)
        try:
            company_rows = [
                {
                    "symbol": code,
                    "exchange": settings.COMPANIES[code]["exchange"],
                    "name": settings.COMPANIES[code]["name"],
                    "role": settings.COMPANIES[code]["role"],
                    "currency": "CNY",
                    "updated_at": now,
                }
                for code in symbols
            ]
            db.upsert_companies(conn, company_rows)

            price_rows = 0
            for code in symbols:
                frames = [p["frame"] for p in prepared if p["symbol"] == code]
                if args.reset:
                    for frame in frames:
                        price_rows += db.insert_prices(conn, frame)
                else:
                    price_rows += db.replace_prices_for_symbol(conn, code, frames)

            financial_rows = 0
            for item in fin_prepared:
                if args.reset:
                    financial_rows += db.insert_financials(conn, item["frame"])
                else:
                    financial_rows += db.replace_financials_for_symbol(conn, item["symbol"], item["frame"])

            db.insert_trade_calendar(conn, cal_dates)
            db.set_meta(
                conn,
                {
                    "schema_version": settings.SCHEMA_VERSION,
                    "built_at": now,
                    "source": "akshare.stock_zh_a_daily",
                    "adjusts": ",".join(settings.DEFAULT_ADJUSTS),
                    "symbols": ",".join(symbols),
                    "snapshot_batches": json.dumps(batches, ensure_ascii=False, sort_keys=True),
                    "calendar_days": len(cal_dates),
                    "prices_rows": price_rows,
                    "calendar_source": cal_source,
                    "financials_rows": financial_rows,
                    "financials_batches": json.dumps(fin_batches, ensure_ascii=False, sort_keys=True),
                    "financials_start": args.financials_start,
                },
            )
            counts = db.table_counts(conn)
        finally:
            conn.close()
    except (CleaningError, FinancialsCleaningError, MarketDataError, ValueError) as exc:
        print(f"失败：{exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # sqlite3.IntegrityError 等数据库错误
        print(f"数据库写入失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    # ---- 3) 摘要输出 ----
    mode = "--reset 全量重建" if args.reset else "--no-reset 增量重载"
    print(f"数据库：{_display(db_path)}（{mode}）")
    print(f"交易日历：{len(cal_dates)} 个交易日（{cal_dates[0]} ~ {cal_dates[-1]}） 来源：{cal_source}")
    for p in prepared:
        s = p["summary"]
        print(
            f"[{p['symbol']}] {s['adjust']:4s} 清洗 {s['rows_in']}→{s['rows_out']} 行"
            f"（去重 {s['duplicates_removed']}） {s['trade_date_min']} ~ {s['trade_date_max']}"
            f" → {_display(p['path'])}"
        )
    for item in fin_prepared:
        fs = item["summary"]
        print(
            f"[{item['symbol']}] 财报 清洗 {fs['rows_total']} 行（annual {fs['rows_annual']} / quarter {fs['rows_quarter']}"
            f" / ttm {fs['rows_ttm']}，{fs['report_period_min']} ~ {fs['report_period_max']}，"
            f"合并报表） → {_display(item['path'])}"
        )
    if fin_skipped:
        print(f"提示：{', '.join(fin_skipped)} 未找到财报快照，financials 表不含这些标的（先运行 scripts/fetch_financials.py）")
    print("表行数：" + "  ".join(f"{k}={v}" for k, v in counts.items()))
    print("结果：成功。重复运行 `--reset` 会得到行数一致的数据库（可重复初始化）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
