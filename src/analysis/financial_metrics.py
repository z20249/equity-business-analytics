"""第 3 周：财务指标计算（纯函数 + 表级计算）。

口径总则（与 docs/metric_definitions.md 一致）：
- 报表范围：**合并报表**（``statement_scope = 'consolidated'``）；
- 金额单位：元；比率类指标单位：**小数**（0.9118 = 91.18%）；经营现金流净额为「元」原值；
- 期间口径：``annual``（年报累计）/ ``quarter``（**单季度**）/ ``ttm``（滚动 4 季），由
  ``financials`` 表给出；本层不再做期间换算，也不对单季指标年化；
- 利润/权益口径：ROE 与净利润同比用**归母**（net_profit_attributable / equity_attributable）；
  净利率、经营现金流/净利润用**合并净利润**（net_profit，含少数股东）；毛利率用
  （营业收入 − 营业成本）/ 营业收入；
- 边界规则：任一输入缺失、分母为 0 或 ≤ 0（分母要求为正）→ 返回 ``None``，**不返回 inf、
  不填 0**；分子为负照常计算；
- 平均余额 = (期初 + 期末) / 2：年度取上年末，单季取上季末，TTM 取上年同季末；
  **期初缺失就不计算，绝不退化为期末余额**；
- 同比对齐：annual 比上一年 annual；quarter（单季）比去年同季 quarter；ttm 比去年同季 ttm；
  上年同期 ≤ 0 或缺失 → 不计算。
"""

from __future__ import annotations

import math
from typing import Any

import pandas as pd

# 输出指标列（顺序固定）
METRIC_COLUMNS: tuple[str, ...] = (
    "gross_margin",
    "net_margin",
    "roe",
    "debt_ratio",
    "asset_turnover",
    "revenue_yoy",
    "net_profit_yoy",
    "operating_cash_flow",
    "ocf_to_net_profit",
)

# compute_financial_metrics 需要的输入列
REQUIRED_INPUT_COLUMNS: tuple[str, ...] = (
    "symbol",
    "report_period",
    "period_type",
    "revenue",
    "gross_profit",
    "net_profit",
    "net_profit_attributable",
    "total_assets",
    "total_liabilities",
    "total_equity",
    "equity_attributable",
    "operating_cash_flow",
)

_PERIOD_TYPE_ORDER = {"annual": 0, "quarter": 1, "ttm": 2}


# ---------------------------------------------------------------- 基础工具


def _to_float(value: Any) -> float | None:
    """转 float；None / NaN / inf / 非数字 -> None。"""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def _ratio_value(numerator: Any, denominator: Any) -> float | None:
    """通用比率：分子可为负；分母必须是有限正数，否则 None；结果非有限也返回 None。"""
    n = _to_float(numerator)
    d = _to_float(denominator)
    if n is None or d is None or d <= 0:
        return None
    value = n / d
    if math.isinf(value) or math.isnan(value):
        return None
    return value


def _ratio_with_reason(
    numerator: Any,
    denominator: Any,
    name: str,
    *,
    numerator_reason: str = "missing_input",
    denominator_reason: str = "missing_input",
) -> tuple[float | None, str | None]:
    """同 ``_ratio_value``，额外返回 None 时的原因码。"""
    n = _to_float(numerator)
    d = _to_float(denominator)
    if n is None:
        return None, f"{name}:{numerator_reason}"
    if d is None:
        return None, f"{name}:{denominator_reason}"
    if d <= 0:
        return None, f"{name}:non_positive_denominator"
    value = _ratio_value(n, d)
    if value is None:
        return None, f"{name}:non_finite_result"
    return value, None


def _yoy_with_reason(current: Any, prior: Any, name: str) -> tuple[float | None, str | None]:
    c = _to_float(current)
    p = _to_float(prior)
    if c is None:
        return None, f"{name}:missing_input"
    if p is None:
        return None, f"{name}:missing_prior_period"
    if p <= 0:
        return None, f"{name}:non_positive_prior"
    value = yoy_growth(c, p)
    if value is None:
        return None, f"{name}:non_finite_result"
    return value, None


# ---------------------------------------------------------------- 指标纯函数


def gross_margin(revenue: Any, gross_profit: Any) -> float | None:
    """毛利率 = 毛利 / 营业收入（小数）。分母（营业收入）必须 > 0。"""
    return _ratio_value(gross_profit, revenue)


def net_margin(net_profit: Any, revenue: Any) -> float | None:
    """净利率 = 净利润（合并）/ 营业收入（小数）。净利润为负时返回负值。"""
    return _ratio_value(net_profit, revenue)


def roe(net_profit_attributable: Any, average_equity_attributable: Any) -> float | None:
    """ROE = 归母净利润 / 平均归母股东权益（小数）。平均权益必须 > 0。"""
    return _ratio_value(net_profit_attributable, average_equity_attributable)


def debt_ratio(total_liabilities: Any, total_assets: Any) -> float | None:
    """资产负债率 = 总负债 / 总资产（期末时点，小数）。总资产必须 > 0。"""
    return _ratio_value(total_liabilities, total_assets)


def asset_turnover(revenue: Any, average_total_assets: Any) -> float | None:
    """总资产周转率 = 营业收入 / 平均总资产（倍，小数形式）。平均总资产必须 > 0。"""
    return _ratio_value(revenue, average_total_assets)


def yoy_growth(current: Any, prior: Any) -> float | None:
    """同比增速 = (本期 − 上年同期) / 上年同期（小数）。上年同期 ≤ 0 或缺失 -> None。"""
    c = _to_float(current)
    p = _to_float(prior)
    if c is None or p is None or p <= 0:
        return None
    value = (c - p) / p
    if math.isinf(value) or math.isnan(value):
        return None
    return value


def operating_cash_flow_net(operating_cash_flow: Any) -> float | None:
    """经营现金流净额（元）：原值直取，缺失 -> None。允许为负。"""
    return _to_float(operating_cash_flow)


def ocf_to_net_profit(operating_cash_flow: Any, net_profit: Any) -> float | None:
    """经营现金流 / 净利润 = 经营活动现金流量净额 / 合并净利润（小数）。净利润必须 > 0。"""
    return _ratio_value(operating_cash_flow, net_profit)


def average_balance(beginning: Any, ending: Any) -> float | None:
    """平均余额 = (期初 + 期末) / 2。任一端缺失 -> None（绝不退化为期末值）。"""
    b = _to_float(beginning)
    e = _to_float(ending)
    if b is None or e is None:
        return None
    return (b + e) / 2.0


# ---------------------------------------------------------------- 表级计算


def _prior_period(report_period: str, period_type: str) -> str:
    """同比对应的上年同期报告期。"""
    ts = pd.Timestamp(report_period)
    if period_type == "annual":
        return f"{ts.year - 1}-12-31"
    # quarter（单季）与 ttm 都比"去年同季"
    return (ts - pd.DateOffset(years=1)).strftime("%Y-%m-%d")


def _previous_quarter_end(ts: pd.Timestamp) -> str:
    """上一个季度末（3/6/9/12 月末）。不能简单减 3 个月：6 月 30 日减 3 个月会得到 3 月 30 日。"""
    quarter = ts.quarter
    if quarter == 1:
        return f"{ts.year - 1}-12-31"
    prev_month = {2: 3, 3: 6, 4: 9}[quarter]
    prev_end = pd.Timestamp(year=ts.year, month=prev_month, day=1) + pd.offsets.MonthEnd(0)
    return prev_end.strftime("%Y-%m-%d")


def _beginning_period(report_period: str, period_type: str) -> str:
    """平均余额的期初报告期：年度=上年末，单季=上季末，TTM=上年同季末。"""
    ts = pd.Timestamp(report_period)
    if period_type == "annual":
        return f"{ts.year - 1}-12-31"
    if period_type == "quarter":
        return _previous_quarter_end(ts)
    return (ts - pd.DateOffset(years=1)).strftime("%Y-%m-%d")


def compute_financial_metrics(financials: pd.DataFrame, *, symbol: str | None = None) -> pd.DataFrame:
    """对 ``financials`` 表（可含多只股票、三种期间）逐行计算 9 个指标。

    返回列：``symbol, report_period, period_type`` + ``METRIC_COLUMNS`` + ``notes``
    （``notes`` 用 ``指标:原因码`` 记录哪些指标为何返回空，例如 ``roe:missing_beginning_equity``）。
    仅使用 ``statement_scope == 'consolidated'`` 的行（若该列存在）。
    """
    missing_cols = [c for c in REQUIRED_INPUT_COLUMNS if c not in financials.columns]
    if missing_cols:
        raise ValueError(f"financials 缺少列：{missing_cols}")
    if financials.empty:
        raise ValueError("financials 为空，无法计算指标")

    work = financials.copy()
    if "statement_scope" in work.columns:
        work = work[work["statement_scope"] == "consolidated"]
        if work.empty:
            raise ValueError("financials 中没有 statement_scope='consolidated' 的合并报表记录")
    if symbol is not None:
        work = work[work["symbol"] == symbol]
        if work.empty:
            raise ValueError(f"financials 中没有 symbol={symbol!r} 的记录")

    work = work.assign(_order=work["period_type"].map(_PERIOD_TYPE_ORDER))
    work = work.sort_values(["symbol", "report_period", "_order"], kind="mergesort")

    records: list[dict[str, Any]] = []
    for sym, group in work.groupby("symbol", sort=True):
        rows = group.to_dict("records")

        # 流量行查找：(period_type, report_period) -> row
        lookup: dict[tuple[str, str], dict[str, Any]] = {
            (str(r["period_type"]), str(r["report_period"])): r for r in rows
        }
        # 资产负债表余额按报告期查找（annual / quarter / ttm 同一期末余额应相同，任一即可）
        # 同一报告期不同 period_type 行的余额必须一致，不一致说明入库数据有问题 → 报错，不静默取首行
        balances: dict[str, tuple[Any, Any]] = {}
        for r in rows:
            key = str(r["report_period"])
            entry = (r["total_assets"], r["equity_attributable"])
            existing = balances.get(key)
            if existing is None:
                balances[key] = entry
                continue
            for a, b in zip(existing, entry):
                a_f, b_f = _to_float(a), _to_float(b)
                if (a_f is None) != (b_f is None) or (a_f is not None and b_f is not None and a_f != b_f):
                    raise ValueError(
                        f"同一报告期 {key} 在不同 period_type 行的期末余额不一致（{existing} vs {entry}），需人工核查"
                    )

        for r in rows:
            period = str(r["report_period"])
            ptype = str(r["period_type"])
            notes: list[str] = []

            revenue = r["revenue"]
            gross_profit = r["gross_profit"]
            net_profit = r["net_profit"]
            np_attr = r["net_profit_attributable"]
            ocf = r["operating_cash_flow"]
            total_assets = r["total_assets"]
            total_liabilities = r["total_liabilities"]
            equity_attr = r["equity_attributable"]

            # 1) 毛利率 / 净利率 / 资产负债率 / 现金流比率
            gm, note = _ratio_with_reason(gross_profit, revenue, "gross_margin", numerator_reason="missing_input")
            if note:
                notes.append(note)
            nm, note = _ratio_with_reason(net_profit, revenue, "net_margin", numerator_reason="missing_input")
            if note:
                notes.append(note)
            dr, note = _ratio_with_reason(total_liabilities, total_assets, "debt_ratio")
            if note:
                notes.append(note)
            ocf_np, note = _ratio_with_reason(ocf, net_profit, "ocf_to_net_profit")
            if note:
                notes.append(note)
            ocf_value = operating_cash_flow_net(ocf)
            if ocf_value is None:
                notes.append("operating_cash_flow:missing_input")

            # 2) 平均余额类：ROE、总资产周转率
            begin_period = _beginning_period(period, ptype)
            begin_assets, begin_eq = balances.get(begin_period, (None, None))

            avg_assets = average_balance(begin_assets, total_assets)
            avg_eq = average_balance(begin_eq, equity_attr)

            # 期初/期末有一端缺失 -> average_balance 返回 None，原因码区分"期末缺失"与"期初缺失"
            den_reason = "missing_input" if _to_float(equity_attr) is None else "missing_beginning_equity"
            roe_value, note = _ratio_with_reason(
                np_attr, avg_eq, "roe", numerator_reason="missing_input", denominator_reason=den_reason
            )
            if note:
                notes.append(note)

            den_reason = "missing_input" if _to_float(total_assets) is None else "missing_beginning_assets"
            turnover, note = _ratio_with_reason(
                revenue, avg_assets, "asset_turnover", numerator_reason="missing_input", denominator_reason=den_reason
            )
            if note:
                notes.append(note)

            # 3) 同比：营收同比（营业收入）、净利润同比（归母净利润）
            prior_period = _prior_period(period, ptype)
            prior_row = lookup.get((ptype, prior_period))
            rev_yoy, note = _yoy_with_reason(
                revenue, prior_row["revenue"] if prior_row else None, "revenue_yoy"
            )
            if note:
                notes.append(note)
            np_yoy, note = _yoy_with_reason(
                np_attr,
                prior_row["net_profit_attributable"] if prior_row else None,
                "net_profit_yoy",
            )
            if note:
                notes.append(note)

            records.append(
                {
                    "symbol": sym,
                    "report_period": period,
                    "period_type": ptype,
                    "gross_margin": gm,
                    "net_margin": nm,
                    "roe": roe_value,
                    "debt_ratio": dr,
                    "asset_turnover": turnover,
                    "revenue_yoy": rev_yoy,
                    "net_profit_yoy": np_yoy,
                    "operating_cash_flow": ocf_value,
                    "ocf_to_net_profit": ocf_np,
                    "notes": "; ".join(notes),
                }
            )

    out_cols = ["symbol", "report_period", "period_type", *METRIC_COLUMNS, "notes"]
    return pd.DataFrame(records, columns=out_cols).reset_index(drop=True)
