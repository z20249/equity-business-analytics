"""第 3 周 CLI：抓取财务三大报表原始快照（合并报表、累计值）。

在项目根目录运行（PowerShell）：
    .\\.venv\\Scripts\\python.exe scripts\\fetch_financials.py
    .\\.venv\\Scripts\\python.exe scripts\\fetch_financials.py --symbols 600519 000858

产出：
    data/raw/financials/<代码>/<代码>_<income|balance|cashflow>_<批次>.csv       原始快照（原样保存）
    data/raw/financials/<代码>/<代码>_<income|balance|cashflow>_<批次>.meta.json 元数据（来源/接口/抓取时间/行数/sha256）

退出码：0 = 成功；2 = 参数/取数失败。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402
from src.data.financials_provider import (  # noqa: E402
    STATEMENTS,
    FinancialsDataError,
    StatementResult,
    fetch_statement,
)
from src.data.market_provider import CN_TZ, normalize_symbol  # noqa: E402

CSV_ENCODING = "utf-8-sig"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="抓取 A 股财务三大报表原始快照（新浪，合并报表、累计值）。",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--symbols", nargs="*", default=None, help="代码列表；缺省为 config/settings.py 的全部 COMPANIES")
    parser.add_argument("--out-dir", default=str(settings.RAW_DIR / "financials"), help="财报快照输出根目录")
    return parser


def _display(path: Path) -> str:
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_statement_snapshot(result: StatementResult, out_dir: Path, run_stamp: str) -> tuple[Path, Path, str]:
    """把原始报表原样落盘（CSV）+ 同名 meta.json，返回 (csv_path, meta_path, sha256)。"""
    target_dir = out_dir / result.symbol
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{result.symbol}_{result.statement_code}_{run_stamp}"
    csv_path = target_dir / f"{stem}.csv"
    meta_path = target_dir / f"{stem}.meta.json"

    result.frame.to_csv(csv_path, index=False, encoding=CSV_ENCODING, lineterminator="\n")
    sha256 = _sha256_of(csv_path)

    raw_dates = result.frame["报告日"].astype(str)
    meta: dict[str, object] = {
        "file_schema_version": "1.0",
        **result.meta(),
        "csv_file": csv_path.name,
        "encoding": CSV_ENCODING,
        "row_count": int(len(result.frame)),
        "report_date_min": raw_dates.min(),
        "report_date_max": raw_dates.max(),
        "report_dates_unique": int(raw_dates.nunique()),
        "columns": [str(c) for c in result.frame.columns],
        "dtypes": {str(c): str(t) for c, t in result.frame.dtypes.items()},
        "sha256": sha256,
        "notes": "原始报表快照：合并报表、累计值；列名与数值保持数据源原样，未做任何清洗或填补。",
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return csv_path, meta_path, sha256


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        raw_symbols = args.symbols or list(settings.COMPANIES)
        symbols = list(dict.fromkeys(normalize_symbol(s)[0] for s in raw_symbols))
    except ValueError as exc:
        print(f"参数错误：{exc}", file=sys.stderr)
        return 2
    if not symbols:
        print("没有要抓取的标的（--symbols 为空）", file=sys.stderr)
        return 2

    run_stamp = datetime.now(CN_TZ).strftime("%Y%m%dT%H%M%S")
    out_dir = Path(args.out_dir)
    print(f"标的：{', '.join(symbols)}　报表：{' / '.join(STATEMENTS)}　批次：{run_stamp}")

    for symbol in symbols:
        print(f"\n[{symbol}]")
        for idx, statement in enumerate(STATEMENTS, start=1):
            code = str(STATEMENTS[statement]["code"])
            try:
                result = fetch_statement(symbol, statement)
            except FinancialsDataError as exc:
                print(f"  [{idx}/{len(STATEMENTS)}] {statement} 取数失败：{exc}", file=sys.stderr)
                return 2
            csv_path, meta_path, sha256 = write_statement_snapshot(result, out_dir, run_stamp)
            raw_dates = result.frame["报告日"].astype(str)
            print(
                f"  [{idx}/{len(STATEMENTS)}] {statement:6s} → {csv_path.name}（{len(result.frame)} 行，"
                f"{raw_dates.min()} ~ {raw_dates.max()}）sha256={sha256[:12]}…"
            )
            print(f"            meta: {_display(meta_path)}")

    print("\n结果：三大报表原始快照已保存到 data/raw/financials/。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
