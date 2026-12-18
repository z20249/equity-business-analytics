"""第 4 周 CLI：市场表现与风险指标 → 真实数据报告。

在项目根目录运行（PowerShell）：
    .\\.venv\\Scripts\\python.exe scripts\\report_market_metrics.py

产出：
    reports/market_metrics/market_metrics.md

内容：600519 / 000858 / 沪深300（000300）的
日/月/年收益、累计收益、年化波动率、最大回撤、滚动波动率、超额收益；
口径摘要、手工核对（含与第 2 周 SQL 核对值的交叉验证）、已知限制。

内置硬核对（不一致即退出报错）：
    2025 年区间收益（2025-01-02 → 2025-12-31，qfq）必须复现第 2 周 verify_sql 的
    600519 = -4.0270%、000858 = -17.1831%。
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402
from database import db  # noqa: E402
from src.analysis import market_metrics as mm  # noqa: E402
from src.data.cleaning import find_latest_index_snapshot  # noqa: E402

REPORT_DIR = settings.REPORTS_DIR / "market_metrics"
INDEX_RAW_DIR = settings.RAW_DIR / "index"
INDEX_CODE = "000300"

# 第 2 周 verify_sql.py 的 2025 年区间收益核对值（qfq，2025-01-02 → 2025-12-31）
SQL_CROSS_CHECK = {"600519": -0.040270, "000858": -0.171831}
SQL_CROSS_TOL = 1e-6  # 报告值保留 4 位小数（百分数）→ 小数形式容差 1e-6 足够


def pct(x: float | None) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    return f"{x * 100:.2f}%"


def load_stock_close(symbol: str) -> pd.Series:
    frame = db.query_df(
        "SELECT trade_date, close FROM prices WHERE symbol = ? AND adjust = 'qfq' ORDER BY trade_date",
        params=(symbol,),
    )
    if frame.empty:
        raise RuntimeError(f"prices 表没有 {symbol} 的 qfq 数据，请先 scripts/build_database.py --reset")
    return pd.Series(frame["close"].to_numpy(dtype="float64"), index=frame["trade_date"].astype(str))


def load_index_close(code: str) -> pd.Series:
    snap = find_latest_index_snapshot(INDEX_RAW_DIR, code)
    frame = pd.read_csv(snap["csv_path"], encoding="utf-8-sig")
    dates = pd.to_datetime(frame["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    return pd.Series(frame["close"].to_numpy(dtype="float64"), index=dates)


def fmt_factor(x: float) -> str:
    return f"{x:.1f}"


def main() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    names = {"600519": "贵州茅台", "000858": "五粮液", INDEX_CODE: "沪深300"}
    closes_raw: dict[str, pd.Series] = {
        "600519": load_stock_close("600519"),
        "000858": load_stock_close("000858"),
        INDEX_CODE: load_index_close(INDEX_CODE),
    }
    # 三者统一切到共同交易日窗口（指数快照是全历史，不切会与个股 5 年窗口不同轴）
    common = (
        closes_raw["600519"]
        .index.intersection(closes_raw["000858"].index)
        .intersection(closes_raw[INDEX_CODE].index)
        .sort_values()
    )
    if len(common) < 2:
        raise RuntimeError("三个标的的共同交易日不足 2 天，无法对比")
    closes = {code: s.loc[common] for code, s in closes_raw.items()}

    metrics: dict[str, dict] = {}
    for code, close in closes.items():
        factor = mm.annualization_factor(len(close), close.index[0], close.index[-1])
        metrics[code] = mm.compute_market_metrics(close, periods_per_year=factor)

    # 基准对比（共同交易日）
    bench_close = closes[INDEX_CODE]
    comparisons: dict[str, dict] = {}
    for code in ("600519", "000858"):
        s_close, b_close = mm.aligned_returns(closes[code], bench_close)
        s_ret, b_ret = mm.daily_returns(s_close), mm.daily_returns(b_close)
        comparisons[code] = {
            "n_common": len(s_close),
            "start": str(s_close.index[0]),
            "end": str(s_close.index[-1]),
            "excess_daily": mm.excess_daily_returns(s_ret, b_ret),
            "excess_cum": mm.cumulative_excess_returns(s_ret, b_ret),
            "stock_total": float(s_close.iloc[-1] / s_close.iloc[0] - 1.0),
            "bench_total": float(b_close.iloc[-1] / b_close.iloc[0] - 1.0),
        }

    # ---- 硬核对：复现第 2 周 SQL 的 2025 年区间收益 ----
    cross_rows: list[str] = []
    cross_ok = True
    for code, expected in SQL_CROSS_CHECK.items():
        res = mm.interval_return(closes[code], "2025-01-02", "2025-12-31")
        actual = res["return"]
        ok = abs(actual - expected) <= SQL_CROSS_TOL
        cross_ok = cross_ok and ok
        cross_rows.append(
            f"| {code} | {res['start']} → {res['end']} | {res['n_trading_days']} | "
            f"{pct(actual)} | {pct(expected)} | {'一致' if ok else '**不一致**'} |"
        )

    # ---- 报告渲染 ----
    lines: list[str] = []
    lines.append("# 市场表现与风险报告（第 4 周）")
    lines.append("")
    lines.append(f"生成：`scripts/report_market_metrics.py`｜口径：[docs/market_metric_definitions.md](../docs/market_metric_definitions.md)")
    lines.append("")
    lines.append("## 1. 口径摘要")
    lines.append("")
    lines.append("| 项目 | 口径 |")
    lines.append("|---|---|")
    lines.append("| 价格 | 个股 qfq 前复权收盘价（`prices` 表）；基准 = 沪深300 价格指数（新浪 `stock_zh_index_daily`，不含分红） |")
    lines.append("| 收益 | 简单收益率；月/年收益 = 期末最后交易日 vs 上期末最后交易日 |")
    f60 = metrics["600519"]["annualization_factor"]
    lines.append(f"| 年化因子 | 样本交易日 ÷ 年数（600519 样本 = **{fmt_factor(f60)}**；参照：2022–2024 各 242、2025 年 243） |")
    lines.append("| 年化波动率 | 日收益 std(ddof=1) × √年化因子 |")
    lines.append("| 最大回撤 | min(净值/历史最高净值 − 1)，净值 = close/close₀ |")
    lines.append("")
    lines.append("## 2. 指标汇总")
    lines.append("")
    lines.append("| 标的 | 样本区间（共同交易日） | 交易日 | 年化因子 | 累计收益 | 年化波动率 | 最大回撤 | 峰→谷 | 收复日 | 滚动20日 | 滚动60日 |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for code in ("600519", "000858", INDEX_CODE):
        m = metrics[code]
        rv = m["rolling_volatility"]
        rv20 = rv[20].dropna()
        rv60 = rv[60].dropna()
        lines.append(
            f"| {names[code]} {code} | {m['start']} ~ {m['end']} | {m['n_obs']} | "
            f"{fmt_factor(m['annualization_factor'])} | {pct(m['total_return'])} | "
            f"{pct(m['annualized_volatility'])} | {pct(m['max_drawdown'])} | "
            f"{m['max_drawdown_peak']} → {m['max_drawdown_trough']} | "
            f"{m['max_drawdown_recovery'] or '未收复'} | "
            f"{pct(float(rv20.iloc[-1]) if len(rv20) else None)} | "
            f"{pct(float(rv60.iloc[-1]) if len(rv60) else None)} |"
        )
    lines.append("")
    lines.append("## 3. 年度收益（上年末收盘 → 年末收盘）")
    lines.append("")
    years = sorted({i[:4] for m in metrics.values() for i in m["yearly_returns"].index})
    lines.append("| 年份 | " + " | ".join(f"{names[c]} {c}" for c in ("600519", "000858", INDEX_CODE)) + " |")
    lines.append("|---|---|---|---|")
    for y in years:
        cells = [y]
        for code in ("600519", "000858", INDEX_CODE):
            yr = metrics[code]["yearly_returns"]
            cells.append(pct(float(yr[y]) if y in yr.index and not pd.isna(yr[y]) else None))
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    lines.append("> 2026 年为 YTD（至样本末日）；2021 年（样本起始年）无上年末基期 → 空。")
    lines.append("")
    lines.append("## 4. 月度收益（最近 12 个月）")
    lines.append("")
    all_months = sorted({i for m in metrics.values() for i in m["monthly_returns"].index})
    recent = all_months[-12:]
    lines.append("| 月份 | " + " | ".join(f"{names[c]}" for c in ("600519", "000858", INDEX_CODE)) + " |")
    lines.append("|---|---|---|---|")
    for mo in recent:
        cells = [mo]
        for code in ("600519", "000858", INDEX_CODE):
            mr = metrics[code]["monthly_returns"]
            cells.append(pct(float(mr[mo]) if mo in mr.index and not pd.isna(mr[mo]) else None))
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    lines.append("## 5. 基准对比（vs 沪深300，共同交易日）")
    lines.append("")
    lines.append("| 标的 | 共同区间 | 交易日 | 个股累计 | 基准累计 | 累计超额 | 日超额年化波动 |")
    lines.append("|---|---|---|---|---|---|---|")
    for code in ("600519", "000858"):
        cmp_ = comparisons[code]
        ex_vol = mm.annualized_volatility(cmp_["excess_daily"], metrics[code]["annualization_factor"])
        lines.append(
            f"| {names[code]} {code} | {cmp_['start']} ~ {cmp_['end']} | {cmp_['n_common']} | "
            f"{pct(cmp_['stock_total'])} | {pct(cmp_['bench_total'])} | "
            f"{pct(float(cmp_['excess_cum'].iloc[-1]))} | {pct(ex_vol)} |"
        )
    lines.append("")
    lines.append("## 6. 手工核对")
    lines.append("")
    lines.append("### 6.1 与第 2 周 SQL 核对值交叉验证（2025 年区间收益，qfq）")
    lines.append("")
    lines.append("| 标的 | 窗口（首日→末日） | 交易日 | 本报告 | 第 2 周 verify_sql | 结论 |")
    lines.append("|---|---|---|---|---|---|")
    lines.extend(cross_rows)
    lines.append("")
    lines.append(
        "> 注意口径：第 2 周 SQL 的「2025 年区间收益」是**年内首日收盘 → 年末收盘**（2025-01-02 → 2025-12-31），"
        "与第 3 节的「上年末 → 年末」年收益差 2025-01-02 当天的日收益，两个数都对、只是窗口不同。"
    )
    lines.append("")
    lines.append("### 6.2 最大回撤路径（600519）")
    lines.append("")
    m = metrics["600519"]
    lines.append(
        f"- 峰值日 {m['max_drawdown_peak']} → 谷底日 {m['max_drawdown_trough']}，"
        f"回撤 {pct(m['max_drawdown'])}；收复日 {m['max_drawdown_recovery'] or '未收复'}，"
        f"持续 {m['max_drawdown_duration_days']} 天（峰值→收复/样本末日）。"
    )
    lines.append("- 逐点手算核对见 `tests/test_market_metrics.py::test_max_drawdown_hand_example`（净值 [1.0, 1.2, 0.9, 1.1, 0.8, 1.0] → −33.33%）。")
    lines.append("")
    lines.append("## 7. 已知限制")
    lines.append("")
    lines.append("1. 沪深300 是**价格指数（不含分红）**，个股 qfq 含分红 → 长期对比系统性偏向个股（茅台分红率高，偏差更明显）。")
    lines.append("2. qfq 快照按批次重算，跨批次数字不可比；本报告全部基于当前批次（行情 `20261217T150614`/`20261217T152008`，指数 `20261218T133842`）。")
    lines.append("3. 回撤/波动率是历史统计，不预测未来；本项目不构成投资建议。")
    lines.append("")

    report_path = REPORT_DIR / "market_metrics.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")

    print(f"报告：{report_path.relative_to(ROOT).as_posix()}")
    for code in ("600519", "000858", INDEX_CODE):
        m = metrics[code]
        print(
            f"  [{names[code]} {code}] 累计 {pct(m['total_return'])}　年化波动 {pct(m['annualized_volatility'])}　"
            f"最大回撤 {pct(m['max_drawdown'])}（{m['max_drawdown_peak']} → {m['max_drawdown_trough']}）"
        )
    if not cross_ok:
        print("结果：与第 2 周 SQL 核对值不一致，请排查 qfq 数据或口径变更。", file=sys.stderr)
        return 2
    print("结果：成功。2025 年区间收益与第 2 周 SQL 核对值一致。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
