"""第 7 周 CLI：双均线回测报告（教育用途）。

在项目根目录运行（PowerShell）：
    .\\.venv\\Scripts\\python.exe scripts\\report_backtest.py

产出：
    reports/backtest/backtest.md

内容：主参数 (5,20) 结果、vs 买入持有、60/40 样本内外、参数敏感性全表（不选优）、
成本敏感性（0/1/2 倍）、5 家公司对照、红线声明（不宣称有效、不构成投资建议）。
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
from src.analysis import backtest as bt  # noqa: E402
from src.analysis import market_metrics as mm  # noqa: E402

REPORT_DIR = settings.REPORTS_DIR / "backtest"
SYMBOLS = ["600519", "000858", "000568", "600809", "002304"]
NAMES = {"600519": "贵州茅台", "000858": "五粮液", "000568": "泸州老窖", "600809": "山西汾酒", "002304": "洋河股份"}
GRID = [(5, 20), (10, 30), (10, 60), (20, 60)]
MAIN = (5, 20)


def pct(x: float | None) -> str:
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return "—"
    return f"{x * 100:.2f}%"


def num(x: float | None, nd: int = 2) -> str:
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return "—"
    return f"{x:.{nd}f}"


def load_oc(symbol: str) -> tuple[pd.Series, pd.Series]:
    frame = db.query_df(
        "SELECT trade_date, open, close FROM prices WHERE symbol = ? AND adjust = 'qfq' ORDER BY trade_date",
        params=(symbol,),
    )
    if frame.empty:
        raise RuntimeError(f"{symbol} 无 qfq 数据")
    idx = frame["trade_date"].astype(str)
    return (
        pd.Series(frame["open"].to_numpy(dtype="float64"), index=idx),
        pd.Series(frame["close"].to_numpy(dtype="float64"), index=idx),
    )


def run(symbol: str, fast: int, slow: int, *, start: str | None = None, end: str | None = None,
        commission: float = bt.DEFAULT_COMMISSION, slippage: float = bt.DEFAULT_SLIPPAGE) -> dict:
    o, c = load_oc(symbol)
    if start:
        o, c = o[o.index >= start], c[c.index >= start]
    if end:
        o, c = o[o.index <= end], c[c.index <= end]
    return bt.run_ma_cross_backtest(
        o, c, fast=fast, slow=slow, commission=commission, slippage=slippage
    )


def main() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    full = run("600519", *MAIN)
    bh = bt.buy_and_hold_returns(mm._check_close(load_oc("600519")[1]))
    ppy = full["periods_per_year"]
    bh_sum = bt.performance_summary(bh, periods_per_year=ppy)

    # 样本内外：时间顺序 60/40 切分，各自独立运行同一套规则（不调参）
    o_all, c_all = load_oc("600519")
    k = int(len(c_all) * 0.6)
    is_end, oos_start = c_all.index[k - 1], c_all.index[k]
    is_run = run("600519", *MAIN, end=is_end)
    oos_run = run("600519", *MAIN, start=oos_start)

    # 参数敏感性（全表列出，不选优）
    grid_runs = [(f, s, run("600519", f, s)) for f, s in GRID]

    # 成本敏感性
    cost_runs = [
        ("0 倍（无成本）", 0.0, 0.0),
        ("1 倍（默认）", bt.DEFAULT_COMMISSION, bt.DEFAULT_SLIPPAGE),
        ("2 倍", bt.DEFAULT_COMMISSION * 2, bt.DEFAULT_SLIPPAGE * 2),
    ]
    cost_results = [(label, run("600519", *MAIN, commission=cc, slippage=ss)) for label, cc, ss in cost_runs]

    # 5 家对照
    peer_runs = [(s, run(s, *MAIN)) for s in SYMBOLS]

    lines: list[str] = []
    lines.append("# 双均线策略历史回测报告（第 7 周，教育用途）")
    lines.append("")
    lines.append("生成：`scripts/report_backtest.py`｜实现：`src/analysis/backtest.py`｜"
                 "口径：[docs/market_metric_definitions.md](../docs/market_metric_definitions.md)（qfq、年化因子=样本交易日÷年数）")
    lines.append("")
    lines.append("> **红线声明（计划书要求）**：① 本回测**不**反复调参挑选历史最优后宣称有效——主参数预先声明，敏感性全表披露；"
                 "② 历史表现**不**外推为未来收益；③ 不构成任何投资建议；④ 信号与成交时点明确分离，无未来函数。")
    lines.append("")

    lines.append("## 1. 策略规则与成交时点")
    lines.append("")
    lines.append("| 项目 | 约定 |")
    lines.append("|---|---|")
    lines.append(f"| 信号 | T 日**收盘后**：SMA({MAIN[0]}) > SMA({MAIN[1]}) → 持有，否则空仓（SMA 只用截至 T 日数据） |")
    lines.append("| 成交 | **T+1 日开盘价**（qfq）；T+1 无数据则不成交（末日信号作废） |")
    lines.append(f"| 成本 | 单边佣金 {bt.DEFAULT_COMMISSION * 10000:.0f}‱ + 滑点 {bt.DEFAULT_SLIPPAGE * 100:.1f}%，买卖都收 |")
    lines.append("| 记账 | 逐日收益 = 隔夜段（前收→今开，旧仓位）× 日内段（今开→今收，新仓位）− 交易成本（乘法分解） |")
    lines.append(f"| 样本 | 600519 qfq，{full['start']} ~ {full['end']}（{full['n_obs']} 个交易日，年化因子 {ppy:.1f}） |")
    lines.append("")

    lines.append("## 2. 主参数 (5,20) vs 买入持有（全样本）")
    lines.append("")
    lines.append("| 指标 | 双均线 (5,20) | 买入持有 |")
    lines.append("|---|---|---|")
    lines.append(f"| 累计收益 | {pct(full['total_return'])} | {pct(bh_sum['total_return'])} |")
    lines.append(f"| 年化收益 | {pct(full['annualized_return'])} | {pct(bh_sum['annualized_return'])} |")
    lines.append(f"| 年化波动率 | {pct(full['annualized_volatility'])} | {pct(bh_sum['annualized_volatility'])} |")
    lines.append(f"| 最大回撤 | {pct(full['max_drawdown'])} | {pct(bh_sum['max_drawdown'])} |")
    lines.append(f"| 夏普比率（rf=0） | {num(full['sharpe'])} | {num(bh_sum['sharpe'])} |")
    lines.append(f"| 交易次数 | {full['n_trades']} | 1（买入即持有） |")
    lines.append(f"| 年化换手率 | {pct(full['turnover_annual'])} | — |")
    lines.append(f"| 持仓占比 | {pct(full['exposure'])} | 100% |")
    lines.append("")

    tr = full["trades"]
    if len(tr) > 0:
        sample = tr.head(6)
        lines.append("成交明细（前 6 笔，完整序列见代码输出）：")
        lines.append("")
        lines.append("| 日期 | 方向 | 调仓后仓位 |")
        lines.append("|---|---|---|")
        for _, r in sample.iterrows():
            lines.append(f"| {r['date']} | {r['side']} | {r['position']:.0f} |")
        lines.append("")

    lines.append("## 3. 样本内 / 样本外（时间顺序 60/40 切分，规则不变）")
    lines.append("")
    lines.append("| 区间 | 交易日 | 累计收益 | 年化收益 | 最大回撤 | 夏普 | 交易次数 |")
    lines.append("|---|---|---|---|---|---|---|")
    for label, r in [("样本内（前 60%）", is_run), ("样本外（后 40%）", oos_run)]:
        lines.append(
            f"| {label} {r['start']}~{r['end']} | {r['n_obs']} | {pct(r['total_return'])} | "
            f"{pct(r['annualized_return'])} | {pct(r['max_drawdown'])} | {num(r['sharpe'])} | {r['n_trades']} |"
        )
    lines.append("")
    lines.append("> 切分仅用于检验规则在不同时段的表现稳定性；**未在样本内调参后拿到样本外验证**——本报告根本不做参数挑选。")
    lines.append("")

    lines.append("## 4. 参数敏感性（全表披露，**不选优**）")
    lines.append("")
    lines.append("| (fast, slow) | 累计收益 | 年化收益 | 最大回撤 | 夏普 | 交易次数 | 年化换手 |")
    lines.append("|---|---|---|---|---|---|---|")
    for f, s, r in grid_runs:
        tag = "（主参）" if (f, s) == MAIN else ""
        lines.append(
            f"| ({f}, {s}){tag} | {pct(r['total_return'])} | {pct(r['annualized_return'])} | "
            f"{pct(r['max_drawdown'])} | {num(r['sharpe'])} | {r['n_trades']} | {pct(r['turnover_annual'])} |"
        )
    lines.append("")
    lines.append("> 网格结果的差异本身就是结论的一部分：**没有哪个参数被宣布为最优**。任何「某参数最好」的表述都违反本报告红线。")
    lines.append("")

    lines.append("## 5. 成本敏感性（主参数）")
    lines.append("")
    lines.append("| 成本档位 | 累计收益 | 最大回撤 | 交易次数 |")
    lines.append("|---|---|---|---|")
    for label, r in cost_results:
        lines.append(f"| {label} | {pct(r['total_return'])} | {pct(r['max_drawdown'])} | {r['n_trades']} |")
    lines.append("")

    lines.append("## 6. 5 家公司对照（主参数 (5,20)，各自全样本）")
    lines.append("")
    lines.append("| 公司 | 样本 | 策略累计 | 买入持有累计 | 策略最大回撤 | 买入持有最大回撤 | 交易次数 |")
    lines.append("|---|---|---|---|---|---|---|")
    for sym, r in peer_runs:
        o, c = load_oc(sym)
        bh_r = bt.buy_and_hold_returns(mm._check_close(c))
        bh_s = bt.performance_summary(bh_r, periods_per_year=r["periods_per_year"])
        lines.append(
            f"| {NAMES[sym]} | {r['start']}~{r['end']} | {pct(r['total_return'])} | {pct(bh_s['total_return'])} | "
            f"{pct(r['max_drawdown'])} | {pct(bh_s['max_drawdown'])} | {r['n_trades']} |"
        )
    lines.append("")

    lines.append("## 7. 风险与限制")
    lines.append("")
    lines.append("1. **样本单一**：仅 A 股 5 家白酒公司 5 年日线；结论不具统计普适性。")
    lines.append("2. **未含**停牌、涨跌停无法成交、资金容量冲击——T+1 开盘成交假设在极端行情下不成立。")
    lines.append("3. 成本与滑点是估计值；第 5 节显示结果对成本敏感。")
    lines.append("4. qfq 前复权含分红再投资假设；基准对照（第 2 节）为个股买入持有，未计沪深300（见第 4 周报告）。")
    lines.append("5. **不宣称有效**：本策略为教学示例，任何形式的「回测赚钱」表述都不是对未来收益的承诺。")
    lines.append("")

    report_path = REPORT_DIR / "backtest.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"报告：{report_path.relative_to(ROOT).as_posix()}")
    print(f"  [600519 主参(5,20)] 策略累计 {pct(full['total_return'])}　买入持有 {pct(bh_sum['total_return'])}　"
          f"回撤 {pct(full['max_drawdown'])} vs {pct(bh_sum['max_drawdown'])}　交易 {full['n_trades']} 次")
    print("结果：成功。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
