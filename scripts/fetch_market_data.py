"""第 1 周 CLI：抓取 A 股历史日线 -> 保存原始快照 -> 只读校验 -> 输出报告。

在项目根目录运行（PowerShell）：
    .\\.venv\\Scripts\\python.exe scripts\\fetch_market_data.py --symbol 600519 --years 5
    .\\.venv\\Scripts\\python.exe scripts\\fetch_market_data.py --symbol 600519 --start 20211217 --end 20261217 --adjust all

产出：
    data/raw/<代码>/<代码>_<复权>_<时间戳>.csv          原始快照（原样保存，不改列名）
    data/raw/<代码>/<代码>_<复权>_<时间戳>.meta.json    元数据（来源/接口/参数/抓取时间/行数/sha256）
    reports/validation/<代码>_<复权>_<时间戳>.validation.md/.json   只读校验报告

退出码：0 = 校验通过（可含 warning）；1 = 校验发现 error；2 = 取数/参数失败。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.data.market_provider import (  # noqa: E402
    ADJUST_LABELS,
    CN_TZ,
    MarketDataError,
    FetchResult,
    fetch_daily_bars,
    fetch_trade_calendar,
    normalize_date,
    normalize_symbol,
)
from src.data.validation import (  # noqa: E402
    ValidationReport,
    format_report_markdown,
    validate_daily_bars,
)

CSV_ENCODING = "utf-8-sig"


@dataclass(frozen=True)
class Snapshot:
    csv_path: Path
    meta_path: Path
    sha256: str
    row_count: int


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="抓取 A 股历史日线原始快照，并做只读质量校验。",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--symbol", default="600519", help="A 股代码，如 600519 / 600519.SH / 000858.SZ")
    parser.add_argument("--start", default=None, help="开始日期 YYYYMMDD；缺省按 --years 从结束日倒推")
    parser.add_argument("--end", default=None, help="结束日期 YYYYMMDD；缺省为今天（北京时间）")
    parser.add_argument("--years", type=int, default=5, help="未给 --start 时，回溯的年数")
    parser.add_argument(
        "--adjust",
        choices=["all", "none", "qfq", "hfq"],
        default="all",
        help="复权口径：all=同时抓取 none(不复权) + qfq(前复权)",
    )
    parser.add_argument("--raw-dir", default=str(ROOT / "data" / "raw"), help="原始快照根目录")
    parser.add_argument("--report-dir", default=str(ROOT / "reports" / "validation"), help="校验报告根目录")
    return parser


def resolve_date_range(
    start: str | None, end: str | None, years: int, today: datetime | None = None
) -> tuple[str, str]:
    """解析请求区间，返回 ``(start_yyyymmdd, end_yyyymmdd)``。"""
    today = today or datetime.now(CN_TZ)
    end_d = normalize_date(end, "end") if end else today.strftime("%Y%m%d")
    end_dt = datetime.strptime(end_d, "%Y%m%d").date()
    if start:
        start_d = normalize_date(start, "start")
    else:
        if years < 1:
            raise ValueError(f"--years 至少为 1，收到 {years}")
        try:
            start_dt = end_dt.replace(year=end_dt.year - years)
        except ValueError:  # 2 月 29 日
            start_dt = end_dt.replace(year=end_dt.year - years, day=28)
        start_d = start_dt.strftime("%Y%m%d")
    if start_d > end_d:
        raise ValueError(f"开始日期 {start_d} 晚于结束日期 {end_d}")
    return start_d, end_d


def resolve_adjust_modes(adjust: str) -> list[str]:
    """``all`` -> ``["none", "qfq"]``；其余原样返回单个模式。"""
    if adjust == "all":
        return ["none", "qfq"]
    if adjust not in ADJUST_LABELS:
        raise ValueError(f"不支持的复权口径：{adjust!r}")
    return [adjust]


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_snapshot(result: FetchResult, raw_dir: Path, run_stamp: str) -> Snapshot:
    """把原始 DataFrame 原样落盘（CSV）+ 同名 meta.json，返回快照信息。"""
    target_dir = raw_dir / result.symbol
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{result.symbol}_{result.adjust}_{run_stamp}"
    csv_path = target_dir / f"{stem}.csv"
    meta_path = target_dir / f"{stem}.meta.json"

    result.frame.to_csv(csv_path, index=False, encoding=CSV_ENCODING, lineterminator="\n")
    sha256 = _sha256_of(csv_path)

    dates = pd.to_datetime(result.frame["date"], errors="coerce")
    meta: dict[str, object] = {
        "file_schema_version": "1.0",
        **result.meta(),
        "csv_file": csv_path.name,
        "encoding": CSV_ENCODING,
        "row_count": int(len(result.frame)),
        "actual_first_date": dates.min().strftime("%Y-%m-%d") if dates.notna().any() else None,
        "actual_last_date": dates.max().strftime("%Y-%m-%d") if dates.notna().any() else None,
        "columns": [str(c) for c in result.frame.columns],
        "dtypes": {str(c): str(t) for c, t in result.frame.dtypes.items()},
        "sha256": sha256,
        "notes": "原始快照，未做任何清洗或缺失值填补；列名保持数据源原样。",
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return Snapshot(csv_path=csv_path, meta_path=meta_path, sha256=sha256, row_count=int(len(result.frame)))


def write_validation_report(
    report: ValidationReport, report_dir: Path, symbol: str, adjust: str, run_stamp: str
) -> tuple[Path, Path]:
    report_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{symbol}_{adjust}_{run_stamp}.validation"
    md_path = report_dir / f"{stem}.md"
    json_path = report_dir / f"{stem}.json"
    md_path.write_text(format_report_markdown(report), encoding="utf-8")
    json_path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return md_path, json_path


def _display(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        symbol, exchange = normalize_symbol(args.symbol)
        modes = resolve_adjust_modes(args.adjust)
        start, end = resolve_date_range(args.start, args.end, args.years)
    except ValueError as exc:
        print(f"参数错误：{exc}", file=sys.stderr)
        return 2

    run_stamp = datetime.now(CN_TZ).strftime("%Y%m%dT%H%M%S")
    raw_dir = Path(args.raw_dir)
    report_dir = Path(args.report_dir)
    print(f"标的：{symbol}.{exchange}　区间：{start} ~ {end}　复权：{'+'.join(ADJUST_LABELS[m] for m in modes)}　批次：{run_stamp}")

    # 交易日历用于精确判定"缺口是长假还是真缺数据"；取不到则退回自然日间隔启发式，不阻断主流程
    calendar = None
    try:
        calendar = fetch_trade_calendar()
        print(f"交易日历：akshare.tool_trade_date_hist_sina，{len(calendar)} 个交易日（{calendar[0]} ~ {calendar[-1]}）")
    except MarketDataError as exc:
        print(f"提示：交易日历获取失败，校验退回自然日间隔启发式：{exc}")

    any_error = False
    for idx, mode in enumerate(modes, start=1):
        label = ADJUST_LABELS[mode]
        print(f"\n[{idx}/{len(modes)}] 正在获取 {label}({mode}) 日线…")
        try:
            result = fetch_daily_bars(symbol, start, end, adjust=mode)
        except MarketDataError as exc:
            print(f"  取数失败：{exc}", file=sys.stderr)
            return 2

        snapshot = write_snapshot(result, raw_dir, run_stamp)
        print(f"  原始快照：{_display(snapshot.csv_path)}（{snapshot.row_count} 行）")
        print(f"  元数据　：{_display(snapshot.meta_path)}")
        print(f"  sha256　：{snapshot.sha256}")

        # 只读校验：读取刚落盘的 CSV，验证"落盘后的文件"本身
        saved = pd.read_csv(snapshot.csv_path, encoding=CSV_ENCODING)
        report = validate_daily_bars(
            saved,
            symbol=symbol,
            adjust_label=label,
            requested_start=start,
            requested_end=end,
            trading_calendar=calendar,
        )
        report.stats["sha256"] = snapshot.sha256
        if calendar is not None:
            report.stats["trading_calendar_source"] = "akshare:tool_trade_date_hist_sina"
        md_path, json_path = write_validation_report(report, report_dir, symbol, mode, run_stamp)
        print(f"  校验结论：{report.verdict}（error={report.error_count}，warning={report.warning_count}）")
        for issue in report.issues:
            sample = f"；样本：{'、'.join(issue.samples)}" if issue.samples else ""
            print(f"    - [{issue.severity}] {issue.code} ×{issue.count}：{issue.message}{sample}")
        print(f"  校验报告：{_display(md_path)}")
        print(f"            {_display(json_path)}")
        if report.has_errors:
            any_error = True

    if any_error:
        print("\n结果：校验发现 error 级问题，请查看上面报告，人工核查后再使用。", file=sys.stderr)
        return 1
    print("\n结果：原始快照已保存到 data/raw/，校验未发现 error 级问题。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
