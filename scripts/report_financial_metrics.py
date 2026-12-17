"""第 3 周：从 SQLite 读 financials → 计算财务指标 → 输出真实数据预览与手工核对报告。

用法（项目根目录）：
    .\\.venv\\Scripts\\python.exe scripts\\report_financial_metrics.py

产出：reports/financial_metrics/financial_metrics.md（入 Git 作验收证据）
退出码：0 = 成功；2 = 读取/计算失败。
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402
from database import db  # noqa: E402
from src.analysis.financial_metrics import METRIC_COLUMNS, compute_financial_metrics  # noqa: E402
from src.data.market_provider import CN_TZ  # noqa: E402

DEFAULT_REPORT = settings.REPORTS_DIR / "financial_metrics" / "financial_metrics.md"

DISPLAY_COLUMNS: list[tuple[str, str]] = [
    ("report_period", "报告期"),
    ("revenue_yi", "营业收入(亿元)"),
    ("np_attr_yi", "归母净利润(亿元)"),
    ("gross_margin", "毛利率"),
    ("net_margin", "净利率"),
    ("roe", "ROE"),
    ("debt_ratio", "资产负债率"),
    ("asset_turnover", "总资产周转率"),
    ("revenue_yoy", "营收同比"),
    ("net_profit_yoy", "净利同比"),
    ("ocf_yi", "经营现金流净额(亿元)"),
    ("ocf_to_net_profit", "经营现金流/净利润"),
]


def _rel(path: Path) -> str:
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def _yi(value: Any) -> str:
    if value is None or pd.isna(value):
        return "—"
    return f"{float(value) / 1e8:,.2f}"


def _pct(value: Any) -> str:
    if value is None or pd.isna(value):
        return "—"
    return f"{float(value) * 100:.2f}%"


def _rel_pct(value: Any) -> str:
    if value is None or pd.isna(value):
        return "—"
    return f"{float(value) * 100:+.2f}%"


def _num(value: Any, digits: int = 3) -> str:
    if value is None or pd.isna(value):
        return "—"
    return f"{float(value):.{digits}f}"


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|")


def _markdown_table(headers: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(_cell(h) for h in headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(_cell(c) for c in row) + " |")
    return "\n".join(lines)


def _detail_row(merged: pd.DataFrame, report_period: str) -> list[str]:
    row = merged[merged["report_period"] == report_period].iloc[0]
    return [
        report_period,
        _yi(row["revenue"]),
        _yi(row["net_profit_attributable"]),
        _pct(row["gross_margin"]),
        _pct(row["net_margin"]),
        _pct(row["roe"]),
        _pct(row["debt_ratio"]),
        _num(row["asset_turnover"]),
        _rel_pct(row["revenue_yoy"]),
        _rel_pct(row["net_profit_yoy"]),
        _yi(row["operating_cash_flow"]),
        _num(row["ocf_to_net_profit"]),
    ]


def _manual_check(fin: pd.DataFrame, metrics: pd.DataFrame, symbol: str, report_period: str = "2025-12-31") -> list[str]:
    """对一只股票的某个年度报告期做 4 项手工代算，与函数返回值比对。"""
    one = fin[(fin["symbol"] == symbol) & (fin["statement_scope"] == "consolidated")]
    cur = one[(one["report_period"] == report_period) & (one["period_type"] == "annual")].iloc[0]
    prev = one[(one["report_period"] == f"{int(report_period[:4]) - 1}-12-31") & (one["period_type"] == "annual")].iloc[0]
    m = metrics[(metrics["symbol"] == symbol) & (metrics["report_period"] == report_period) & (metrics["period_type"] == "annual")].iloc[0]

    rows: list[list[str]] = []

    gm_manual = float(cur["gross_profit"]) / float(cur["revenue"])
    rows.append(["毛利率", "毛利 ÷ 营业收入", f"{float(cur['gross_profit']) / 1e8:,.2f} 亿 ÷ {float(cur['revenue']) / 1e8:,.2f} 亿 = {gm_manual:.6f}", f"{float(m['gross_margin']):.6f}", "一致" if abs(gm_manual - float(m["gross_margin"])) < 1e-12 else "不一致"])

    avg_eq = (float(prev["equity_attributable"]) + float(cur["equity_attributable"])) / 2.0
    roe_manual = float(cur["net_profit_attributable"]) / avg_eq
    rows.append(["ROE", "归母净利润 ÷ 平均归母权益", f"{float(cur['net_profit_attributable']) / 1e8:,.2f} 亿 ÷ [({float(prev['equity_attributable']) / 1e8:,.2f} + {float(cur['equity_attributable']) / 1e8:,.2f}) ÷ 2 = {avg_eq / 1e8:,.2f} 亿] = {roe_manual:.6f}", f"{float(m['roe']):.6f}", "一致" if abs(roe_manual - float(m["roe"])) < 1e-12 else "不一致"])

    rev_yoy_manual = (float(cur["revenue"]) - float(prev["revenue"])) / float(prev["revenue"])
    rows.append(["营收同比", "(本期 − 上年同期) ÷ 上年同期", f"({float(cur['revenue']) / 1e8:,.2f} − {float(prev['revenue']) / 1e8:,.2f}) ÷ {float(prev['revenue']) / 1e8:,.2f} = {rev_yoy_manual:.6f}", f"{float(m['revenue_yoy']):.6f}", "一致" if abs(rev_yoy_manual - float(m["revenue_yoy"])) < 1e-12 else "不一致"])

    ocf_np_manual = float(cur["operating_cash_flow"]) / float(cur["net_profit"])
    rows.append(["经营现金流/净利润", "经营活动现金流量净额 ÷ 合并净利润", f"{float(cur['operating_cash_flow']) / 1e8:,.2f} 亿 ÷ {float(cur['net_profit']) / 1e8:,.2f} 亿 = {ocf_np_manual:.6f}", f"{float(m['ocf_to_net_profit']):.6f}", "一致" if abs(ocf_np_manual - float(m["ocf_to_net_profit"])) < 1e-12 else "不一致"])

    header = f"### {symbol} {report_period} 年度（上年 {int(report_period[:4]) - 1} 年末余额作期初）\n"
    table = _markdown_table(["指标", "公式", "代入数值与手算", "函数返回值", "核对"], rows)
    extra = (
        f"\n- 资产负债率手算：{float(cur['total_liabilities']) / 1e8:,.2f} 亿 ÷ {float(cur['total_assets']) / 1e8:,.2f} 亿 = "
        f"{float(cur['total_liabilities']) / float(cur['total_assets']):.6f}，函数值 {float(m['debt_ratio']):.6f}\n"
        f"- 总资产周转率手算：{float(cur['revenue']) / 1e8:,.2f} 亿 ÷ [({float(prev['total_assets']) / 1e8:,.2f} + {float(cur['total_assets']) / 1e8:,.2f}) ÷ 2] = "
        f"{float(cur['revenue']) / ((float(prev['total_assets']) + float(cur['total_assets'])) / 2):.6f}，函数值 {float(m['asset_turnover']):.6f}\n"
        f"- 净利润同比手算：({float(cur['net_profit_attributable']) / 1e8:,.2f} − {float(prev['net_profit_attributable']) / 1e8:,.2f}) ÷ "
        f"{float(prev['net_profit_attributable']) / 1e8:,.2f} = "
        f"{(float(cur['net_profit_attributable']) - float(prev['net_profit_attributable'])) / float(prev['net_profit_attributable']):.6f}，函数值 {float(m['net_profit_yoy']):.6f}\n"
    )
    return [header, table, extra]


def build_report(db_path: Path) -> tuple[str, dict[str, int]]:
    fin = db.query_df("SELECT * FROM financials ORDER BY symbol, report_period, period_type", db_path=db_path)
    if fin.empty:
        raise RuntimeError("financials 表为空，请先运行 scripts/build_database.py --reset")
    metrics = compute_financial_metrics(fin, symbol=None)
    names = db.query_df("SELECT symbol, name FROM companies", db_path=db_path).set_index("symbol")["name"].to_dict()

    merged = fin.merge(metrics, on=["symbol", "report_period", "period_type"], how="left", suffixes=("", "_m"))
    generated_at = datetime.now(CN_TZ).isoformat(timespec="seconds")
    latest_ttm_period = metrics.loc[metrics["period_type"] == "ttm", "report_period"].max()
    latest_quarter_periods = sorted(metrics.loc[metrics["period_type"] == "quarter", "report_period"].unique())[-4:]

    lines: list[str] = []
    lines.append("# 第 3 周：财务指标计算结果（真实数据）")
    lines.append("")
    lines.append(f"- 生成时间：{generated_at}")
    lines.append(f"- 数据来源：`{_rel(db_path)}` 的 `financials` 表（新浪三大报表·合并报表，金额单位：元；快照批次见 `schema_meta.financials_batches`）")
    lines.append("- 口径：ROE 与净利润同比用**归母**口径；净利率、经营现金流/净利润用**合并净利润**；毛利率 =（营业收入 − 营业成本）÷ 营业收入；比率用小数，表中显示为百分比")
    lines.append("- 期间：`annual` = 年报累计；`quarter` = **单季度**（累计差分，**未年化**）；`ttm` = 滚动 4 季；平均余额 =（期初 + 期末）÷ 2，期初缺失不计算、绝不用期末代替")
    lines.append("- 边界：分母 ≤ 0 或输入缺失 → 空（`—`），原因码见 `notes` 列。公式与限制详见 `docs/metric_definitions.md`")
    lines.append("")

    lines.append("## 1. 年度指标（annual）")
    lines.append("")
    headers = [label for _, label in DISPLAY_COLUMNS]
    for sym in sorted(fin["symbol"].unique()):
        ann = merged[(merged["symbol"] == sym) & (merged["period_type"] == "annual")].sort_values("report_period")
        lines.append(f"### {sym} {names.get(sym, '')}")
        lines.append("")
        lines.append(_markdown_table(headers, [_detail_row(ann, p) for p in ann["report_period"]]))
        lines.append("")

    lines.append(f"## 2. 最新 TTM（报告期 {latest_ttm_period}）")
    lines.append("")
    ttm_rows = []
    for sym in sorted(fin["symbol"].unique()):
        sub = merged[(merged["symbol"] == sym) & (merged["period_type"] == "ttm")]
        if (sub["report_period"] == latest_ttm_period).any():
            ttm_rows.append([f"{sym} {names.get(sym, '')}", *_detail_row(sub, latest_ttm_period)])
    lines.append(_markdown_table(["公司", *headers], ttm_rows))
    lines.append("")

    lines.append(f"## 3. 最近 4 个单季度（quarter，单季未年化）：{'、'.join(latest_quarter_periods)}")
    lines.append("")
    q_rows = []
    for sym in sorted(fin["symbol"].unique()):
        sub = merged[(merged["symbol"] == sym) & (merged["period_type"] == "quarter")]
        for p in latest_quarter_periods:
            if (sub["report_period"] == p).any():
                q_rows.append([f"{sym} {names.get(sym, '')}", *_detail_row(sub, p)])
    lines.append(_markdown_table(["公司", *headers], q_rows))
    lines.append("")

    lines.append("## 4. 手工核对样例（函数值 vs 手算）")
    lines.append("")
    for block in _manual_check(fin, metrics, "600519", "2025-12-31"):
        lines.append(block)
    lines.append("")

    lines.append("## 5. 空值与边界核对")
    lines.append("")
    non_empty_notes = metrics[metrics["notes"].astype(str).str.len() > 0]
    lines.append(f"- 指标总行数：{len(metrics)}（annual {int((metrics['period_type']=='annual').sum())} / quarter {int((metrics['period_type']=='quarter').sum())} / ttm {int((metrics['period_type']=='ttm').sum())}）")
    lines.append(f"- 含空指标的行数：{len(non_empty_notes)}")
    if len(non_empty_notes):
        note_counts: dict[str, int] = {}
        for text in non_empty_notes["notes"]:
            for item in str(text).split("; "):
                code = item.split(":")[-1]
                note_counts[code] = note_counts.get(code, 0) + 1
        lines.append("- 原因码统计：" + "；".join(f"`{k}` ×{v}" for k, v in sorted(note_counts.items())))
        lines.append("")
        sample = non_empty_notes.sort_values(["symbol", "report_period", "period_type"]).head(8)
        lines.append(_markdown_table(
            ["symbol", "report_period", "period_type", "notes"],
            [[r.symbol, r.report_period, r.period_type, r.notes] for r in sample.itertuples(index=False)],
        ))
        lines.append("")
    else:
        lines.append("- 所有行的 9 个指标均有值（无空值）")
        lines.append("")

    lines.append("> 说明：单季指标不做年化；跨期比较请用 TTM 或年度。任何空值都不代表 0，请读 `notes` 的原因码。")
    lines.append("")
    summary = {
        "financials_rows": int(len(fin)),
        "metrics_rows": int(len(metrics)),
        "rows_with_missing": int(len(non_empty_notes)),
    }
    return "\n".join(lines), summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成财务指标真实数据报告")
    parser.add_argument("--db-path", default=str(settings.DB_PATH))
    parser.add_argument("--out", default=str(DEFAULT_REPORT))
    args = parser.parse_args(argv)

    try:
        report, summary = build_report(Path(args.db_path))
    except Exception as exc:
        print(f"生成失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")
    print(f"报告已生成：{_rel(out_path)}")
    print(f"financials 行数：{summary['financials_rows']}；指标行数：{summary['metrics_rows']}；含空指标行数：{summary['rows_with_missing']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
