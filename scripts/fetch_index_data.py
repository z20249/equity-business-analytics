"""第 4 周 CLI：抓取指数日线原始快照（基准对比用，如沪深300）。

在项目根目录运行（PowerShell）：
    .\\.venv\\Scripts\\python.exe scripts\\fetch_index_data.py
    .\\.venv\\Scripts\\python.exe scripts\\fetch_index_data.py --symbol 000300 --start 20211217

产出：
    data/raw/index/<代码>/<代码>_<时间戳>.csv          原始快照（原样保存）
    data/raw/index/<代码>/<代码>_<时间戳>.meta.json    元数据（来源/接口/抓取时间/行数/sha256）

说明：
- 指数是价格指数（不含分红），无需复权，快照**不进 SQLite**（消费方只有市场指标报告）；
- 与行情快照同一套「CSV + meta.json + sha256」约定，且保留批次时间戳、不覆盖旧快照；
- 校验只读：重复日期 / 日期解析 / 非正收盘价 任一不过就退出报错，不填补、不静默。

退出码：0 = 通过；2 = 取数/参数/校验失败。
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

from src.data.market_provider import (  # noqa: E402
    CN_TZ,
    MarketDataError,
    fetch_index_daily,
    normalize_index_symbol,
)

CSV_ENCODING = "utf-8-sig"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="抓取指数日线原始快照（基准对比用）。",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--symbol", default="000300", help="指数代码：000300 / sh000300 / 000300.SH")
    parser.add_argument("--start", default=None, help="开始日期 YYYYMMDD（缺省=接口全历史）")
    parser.add_argument("--end", default=None, help="结束日期 YYYYMMDD（缺省=今天）")
    parser.add_argument("--raw-dir", default=str(ROOT / "data" / "raw" / "index"), help="指数快照根目录")
    return parser


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_index_frame(frame: pd.DataFrame) -> list[str]:
    """只读校验，返回问题列表（空 = 通过）。不修改数据。"""
    problems: list[str] = []
    dates = pd.to_datetime(frame["date"], errors="coerce")
    if dates.isna().any():
        problems.append(f"日期无法解析 {int(dates.isna().sum())} 行")
    if frame["date"].duplicated().any():
        dup = sorted(frame.loc[frame["date"].duplicated(keep=False), "date"].unique().tolist())[:5]
        problems.append(f"重复日期：{dup}")
    close = pd.to_numeric(frame["close"], errors="coerce")
    if close.isna().any():
        problems.append(f"收盘价缺失/非数字 {int(close.isna().sum())} 行")
    elif (close <= 0).any():
        problems.append(f"非正收盘价 {int((close <= 0).sum())} 行")
    return problems


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        code, exchange, name, ak_symbol = normalize_index_symbol(args.symbol)
    except ValueError as exc:
        print(f"参数错误：{exc}", file=sys.stderr)
        return 2

    run_stamp = datetime.now(CN_TZ).strftime("%Y%m%dT%H%M%S")
    raw_dir = Path(args.raw_dir)
    print(f"指数：{code}.{exchange} {name}（{ak_symbol}）　批次：{run_stamp}")

    try:
        result = fetch_index_daily(code, start_date=args.start, end_date=args.end)
    except (MarketDataError, ValueError) as exc:
        print(f"取数失败：{exc}", file=sys.stderr)
        return 2

    target_dir = raw_dir / code
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{code}_{run_stamp}"
    csv_path = target_dir / f"{stem}.csv"
    meta_path = target_dir / f"{stem}.meta.json"

    result.frame.to_csv(csv_path, index=False, encoding=CSV_ENCODING, lineterminator="\n")
    sha256 = _sha256_of(csv_path)

    dates = pd.to_datetime(result.frame["date"], errors="coerce")
    meta: dict[str, object] = {
        "file_schema_version": "1.0",
        "instrument_type": "index",
        "name": name,
        **result.meta(),
        "csv_file": csv_path.name,
        "encoding": CSV_ENCODING,
        "row_count": int(len(result.frame)),
        "actual_first_date": dates.min().strftime("%Y-%m-%d") if dates.notna().any() else None,
        "actual_last_date": dates.max().strftime("%Y-%m-%d") if dates.notna().any() else None,
        "columns": [str(c) for c in result.frame.columns],
        "dtypes": {str(c): str(t) for c, t in result.frame.dtypes.items()},
        "sha256": sha256,
        "notes": "指数价格快照（价格指数、不含分红、无需复权），原样保存未清洗；不进 SQLite。",
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 只读校验：读回落盘后的文件本身
    saved = pd.read_csv(csv_path, encoding=CSV_ENCODING)
    problems = validate_index_frame(saved)

    print(f"  原始快照：{csv_path.relative_to(ROOT).as_posix()}（{len(saved)} 行，{meta['actual_first_date']} ~ {meta['actual_last_date']}）")
    print(f"  元数据　：{meta_path.relative_to(ROOT).as_posix()}")
    print(f"  sha256　：{sha256}")
    if problems:
        for p in problems:
            print(f"  [error] {p}", file=sys.stderr)
        print("结果：校验发现 error 级问题，请人工核查。", file=sys.stderr)
        return 2
    print("结果：指数快照已保存，校验通过（重复 0、日期可解析、收盘价均为正）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
