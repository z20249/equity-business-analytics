"""第 3 周财务指标单元测试：指标纯函数 + 表级口径（手算样例、边界、平均余额、期间对齐）。"""

from __future__ import annotations

import math

import pandas as pd
import pytest

from src.analysis import financial_metrics as fm
from src.analysis.financial_metrics import METRIC_COLUMNS, compute_financial_metrics

# ---------------------------------------------------------------- 合成 financials 表


def _row(
    symbol: str,
    report_period: str,
    period_type: str,
    *,
    revenue: float,
    gross_profit: float,
    net_profit: float,
    net_profit_attributable: float,
    operating_cash_flow: float,
    total_assets: float,
    equity_attributable: float,
    total_liabilities: float = 400.0,
    statement_scope: str = "consolidated",
) -> dict:
    return {
        "symbol": symbol,
        "report_period": report_period,
        "period_type": period_type,
        "statement_scope": statement_scope,
        "currency": "CNY",
        "unit": "yuan",
        "revenue": revenue,
        "gross_profit": gross_profit,
        "net_profit": net_profit,
        "net_profit_attributable": net_profit_attributable,
        "total_assets": total_assets,
        "total_liabilities": total_liabilities,
        "total_equity": total_assets - total_liabilities,
        "equity_attributable": equity_attributable,
        "operating_cash_flow": operating_cash_flow,
    }


# 余额序列（按报告期末）
BAL = {
    "2021-12-31": (1000.0, 500.0),
    "2022-03-31": (1040.0, 520.0),
    "2022-06-30": (1060.0, 540.0),
    "2022-09-30": (1080.0, 560.0),
    "2022-12-31": (1100.0, 580.0),
    "2023-03-31": (1140.0, 610.0),
    "2023-06-30": (1180.0, 640.0),
    "2023-09-30": (1220.0, 670.0),
    "2023-12-31": (1260.0, 700.0),
}


def make_financials() -> pd.DataFrame:
    rows: list[dict] = []

    def add(period: str, ptype: str, rev, gp, np_, np_attr, ocf, **over):
        assets, eq_attr = BAL[period]
        rows.append(
            _row(
                "600519",
                period,
                ptype,
                revenue=rev,
                gross_profit=gp,
                net_profit=np_,
                net_profit_attributable=np_attr,
                operating_cash_flow=ocf,
                total_assets=assets,
                equity_attributable=eq_attr,
                **over,
            )
        )

    # 年度
    add("2021-12-31", "annual", 90.0, 36.0, 18.0, 16.0, 20.0)
    add("2022-12-31", "annual", 100.0, 40.0, 20.0, 18.0, 25.0)
    add("2023-12-31", "annual", 120.0, 50.0, 25.0, 22.0, 30.0)
    # 单季
    add("2022-03-31", "quarter", 22.0, 9.0, 4.0, 3.5, 5.0)
    add("2022-06-30", "quarter", 24.0, 9.6, 4.5, 4.0, 6.0)
    add("2022-09-30", "quarter", 25.0, 10.0, 5.0, 4.5, 7.0)
    add("2022-12-31", "quarter", 29.0, 11.4, 6.5, 6.0, 7.0)
    add("2023-03-31", "quarter", 26.0, 10.5, 5.0, 4.4, 6.0)
    add("2023-06-30", "quarter", 28.0, 11.5, 5.6, 5.0, 7.0)
    add("2023-09-30", "quarter", 30.0, 12.5, 6.0, 5.4, 8.0)
    # TTM
    add("2022-09-30", "ttm", 98.0, 39.0, 19.5, 17.5, 24.0)
    add("2023-09-30", "ttm", 110.0, 45.0, 22.5, 20.0, 27.0)
    return pd.DataFrame(rows)


def pick(metrics: pd.DataFrame, period: str, ptype: str) -> pd.Series:
    sub = metrics[(metrics["report_period"] == period) & (metrics["period_type"] == ptype)]
    assert len(sub) == 1
    return sub.iloc[0]


# ---------------------------------------------------------------- 指标纯函数：手算样例


def test_gross_margin_hand_example():
    assert fm.gross_margin(1000, 400) == pytest.approx(0.4)


def test_net_margin_hand_example_and_negative_profit():
    assert fm.net_margin(200, 1000) == pytest.approx(0.2)
    assert fm.net_margin(-50, 1000) == pytest.approx(-0.05)  # 亏损 -> 负净利率照常计算


def test_roe_hand_example():
    assert fm.roe(180, 1000) == pytest.approx(0.18)


def test_debt_ratio_hand_example():
    assert fm.debt_ratio(400, 1000) == pytest.approx(0.4)


def test_asset_turnover_hand_example():
    assert fm.asset_turnover(1000, 800) == pytest.approx(1.25)


def test_yoy_growth_hand_example():
    assert fm.yoy_growth(110, 100) == pytest.approx(0.1)
    assert fm.yoy_growth(90, 100) == pytest.approx(-0.1)


def test_ocf_and_ocf_to_net_profit_hand_example():
    assert fm.operating_cash_flow_net(123.45) == pytest.approx(123.45)
    assert fm.ocf_to_net_profit(120, 100) == pytest.approx(1.2)
    assert fm.ocf_to_net_profit(-20, 100) == pytest.approx(-0.2)  # 经营现金流为负 -> 负比率有含义


def test_average_balance_hand_example_and_no_fallback():
    assert fm.average_balance(100, 120) == pytest.approx(110)
    assert fm.average_balance(None, 120) is None  # 缺期初 -> None，绝不退化为期末值
    assert fm.average_balance(float("nan"), 120) is None
    assert fm.average_balance(100, None) is None


@pytest.mark.parametrize("bad", [None, float("nan"), "abc", "", float("inf")])
def test_missing_or_invalid_inputs_return_none(bad):
    assert fm.gross_margin(bad, 10) is None
    assert fm.gross_margin(100, bad) is None
    assert fm.net_margin(bad, 100) is None
    assert fm.roe(bad, 100) is None
    assert fm.debt_ratio(bad, 100) is None
    assert fm.asset_turnover(bad, 100) is None
    assert fm.yoy_growth(110, bad) is None
    assert fm.operating_cash_flow_net(bad) is None
    assert fm.ocf_to_net_profit(bad, 100) is None


def test_zero_and_non_positive_denominators_return_none():
    assert fm.gross_margin(0, 10) is None
    assert fm.gross_margin(-100, 10) is None
    assert fm.net_margin(10, 0) is None
    assert fm.net_margin(10, -5) is None
    assert fm.roe(10, 0) is None
    assert fm.roe(10, -100) is None
    assert fm.debt_ratio(100, 0) is None
    assert fm.debt_ratio(100, -1) is None
    assert fm.asset_turnover(100, 0) is None
    assert fm.asset_turnover(100, -1) is None
    assert fm.ocf_to_net_profit(10, 0) is None
    assert fm.ocf_to_net_profit(10, -10) is None  # 净利润 ≤ 0 -> 不计算
    assert fm.yoy_growth(110, 0) is None
    assert fm.yoy_growth(110, -10) is None  # 上年同期 ≤ 0 -> 不计算


def test_never_returns_inf():
    assert fm.gross_margin(1e-300, 1e300) is None
    assert fm.yoy_growth(1e308, 1e-300) is None
    for value in [fm.gross_margin(1000, 400), fm.net_margin(200, 1000)]:
        assert math.isfinite(value)


# ---------------------------------------------------------------- 期间对齐辅助函数（含 6 月 30 日回归）


def test_previous_quarter_end_handles_june_30():
    assert fm._previous_quarter_end(pd.Timestamp("2026-06-30")) == "2026-03-31"  # 不能是 03-30
    assert fm._previous_quarter_end(pd.Timestamp("2026-03-31")) == "2025-12-31"
    assert fm._previous_quarter_end(pd.Timestamp("2026-09-30")) == "2026-06-30"
    assert fm._previous_quarter_end(pd.Timestamp("2026-12-31")) == "2026-09-30"


def test_beginning_period_by_period_type():
    assert fm._beginning_period("2023-12-31", "annual") == "2022-12-31"
    assert fm._beginning_period("2026-06-30", "quarter") == "2026-03-31"
    assert fm._beginning_period("2026-09-30", "ttm") == "2025-09-30"
    assert fm._prior_period("2026-09-30", "ttm") == "2025-09-30"
    assert fm._prior_period("2026-06-30", "quarter") == "2025-06-30"
    assert fm._prior_period("2023-12-31", "annual") == "2022-12-31"


# ---------------------------------------------------------------- 表级计算


def test_output_has_all_metric_columns_and_sorted():
    metrics = compute_financial_metrics(make_financials())
    assert list(metrics.columns) == ["symbol", "report_period", "period_type", *METRIC_COLUMNS, "notes"]
    assert len(metrics) == 12
    assert metrics[["report_period"]].iloc[0, 0] <= metrics[["report_period"]].iloc[-1, 0]


def test_annual_metrics_hand_calculated():
    m = pick(compute_financial_metrics(make_financials()), "2023-12-31", "annual")
    # 营收 120，毛利 50，合并净利 25，归母 22，OCF 30；期末资产 1260 负债 400 归母权益 700；期初资产 1100 归母权益 580
    assert m["gross_margin"] == pytest.approx(50 / 120)
    assert m["net_margin"] == pytest.approx(25 / 120)
    assert m["roe"] == pytest.approx(22 / ((580 + 700) / 2))
    assert m["debt_ratio"] == pytest.approx(400 / 1260)
    assert m["asset_turnover"] == pytest.approx(120 / ((1100 + 1260) / 2))
    assert m["revenue_yoy"] == pytest.approx((120 - 100) / 100)
    assert m["net_profit_yoy"] == pytest.approx((22 - 18) / 18)
    assert m["operating_cash_flow"] == pytest.approx(30)
    assert m["ocf_to_net_profit"] == pytest.approx(30 / 25)
    assert m["notes"] == ""


def test_quarter_metrics_use_previous_quarter_balance_including_june():
    m = pick(compute_financial_metrics(make_financials()), "2023-06-30", "quarter")
    # 单季营收 28，归母 5.0；期初 = 2023-03-31（资产 1140，归母权益 610），期末 = 2023-06-30（1180，640）
    assert m["roe"] == pytest.approx(5.0 / ((610 + 640) / 2))
    assert m["asset_turnover"] == pytest.approx(28 / ((1140 + 1180) / 2))
    # 同比对去年同季（2022-06-30：营收 24，归母 4.0）
    assert m["revenue_yoy"] == pytest.approx((28 - 24) / 24)
    assert m["net_profit_yoy"] == pytest.approx((5.0 - 4.0) / 4.0)
    assert m["notes"] == ""
    # 单季不年化：roe 是当期值（约 0.8%），不是 ×4
    assert m["roe"] < 0.02


def test_quarter_q1_uses_previous_year_end_balance():
    m = pick(compute_financial_metrics(make_financials()), "2023-03-31", "quarter")
    # 单季归母 4.4；期初 = 2022-12-31 归母权益 580，期末 610
    assert m["roe"] == pytest.approx(4.4 / ((580 + 610) / 2))
    assert m["asset_turnover"] == pytest.approx(26 / ((1100 + 1140) / 2))


def test_ttm_metrics_use_year_ago_balance_and_year_ago_ttm_yoy():
    m = pick(compute_financial_metrics(make_financials()), "2023-09-30", "ttm")
    # TTM 归母 20；期初 = 2022-09-30 归母权益 560，期末 2023-09-30 670
    assert m["roe"] == pytest.approx(20 / ((560 + 670) / 2))
    assert m["asset_turnover"] == pytest.approx(110 / ((1080 + 1220) / 2))
    # 同比对去年同季 TTM（2022-09-30：营收 98，归母 17.5）
    assert m["revenue_yoy"] == pytest.approx((110 - 98) / 98)
    assert m["net_profit_yoy"] == pytest.approx((20 - 17.5) / 17.5)
    assert m["notes"] == ""


def test_only_consolidated_rows_are_used():
    df = make_financials()
    parent = _row(
        "600519", "2023-12-31", "annual",
        revenue=999.0, gross_profit=1.0, net_profit=1.0, net_profit_attributable=1.0,
        operating_cash_flow=1.0, total_assets=9999.0, equity_attributable=1.0,
        statement_scope="parent",
    )
    metrics = compute_financial_metrics(pd.concat([df, pd.DataFrame([parent])], ignore_index=True))
    assert len(metrics) == 12  # parent 行被排除
    assert pick(metrics, "2023-12-31", "annual")["gross_margin"] == pytest.approx(50 / 120)


# ---------------------------------------------------------------- 缺失与边界（表级）


def test_missing_beginning_balance_gives_none_and_note_never_end_fallback():
    single = pd.DataFrame([_row(
        "600519", "2023-12-31", "annual",
        revenue=120.0, gross_profit=50.0, net_profit=25.0, net_profit_attributable=22.0,
        operating_cash_flow=30.0, total_assets=1260.0, equity_attributable=700.0,
    )])
    m = compute_financial_metrics(single).iloc[0]
    assert pd.isna(m["roe"]) and pd.isna(m["asset_turnover"])  # 不用期末余额替代
    assert "roe:missing_beginning_equity" in m["notes"]
    assert "asset_turnover:missing_beginning_assets" in m["notes"]
    assert "revenue_yoy:missing_prior_period" in m["notes"]
    assert "net_profit_yoy:missing_prior_period" in m["notes"]
    # 不依赖平均余额/前期的指标仍正常
    assert m["gross_margin"] == pytest.approx(50 / 120)
    assert m["net_margin"] == pytest.approx(25 / 120)
    assert m["debt_ratio"] == pytest.approx(400 / 1260)


def test_negative_profit_and_zero_denominator_rows():
    df = pd.DataFrame(
        [
            # Z 公司：2021、2022 亏损（归母 < 0），2023 仍亏损；检查负分子可用、负分母/负基期不计算
            _row("Z", "2021-12-31", "annual", revenue=100.0, gross_profit=40.0, net_profit=-10.0,
                 net_profit_attributable=-8.0, operating_cash_flow=5.0, total_assets=1000.0, equity_attributable=500.0),
            _row("Z", "2022-12-31", "annual", revenue=100.0, gross_profit=40.0, net_profit=-10.0,
                 net_profit_attributable=-8.0, operating_cash_flow=5.0, total_assets=1000.0, equity_attributable=500.0),
            _row("Z", "2023-12-31", "annual", revenue=100.0, gross_profit=40.0, net_profit=-10.0,
                 net_profit_attributable=-8.0, operating_cash_flow=-20.0, total_assets=1000.0, equity_attributable=500.0),
            # Y 公司：营收 0、净利 0、总资产 0、权益 0（零分母）
            _row("Y", "2023-12-31", "annual", revenue=0.0, gross_profit=10.0, net_profit=0.0,
                 net_profit_attributable=0.0, operating_cash_flow=5.0, total_assets=0.0, equity_attributable=0.0,
                 total_liabilities=0.0),
        ]
    )
    m = compute_financial_metrics(df)
    z23 = m[(m["symbol"] == "Z") & (m["report_period"] == "2023-12-31")].iloc[0]
    assert z23["net_margin"] == pytest.approx(-10.0 / 100.0)  # 分子为负照常计算
    assert z23["roe"] == pytest.approx(-8.0 / 500.0)
    assert z23["ocf_to_net_profit"] is None and "ocf_to_net_profit:non_positive_denominator" in z23["notes"]
    assert z23["net_profit_yoy"] is None and "net_profit_yoy:non_positive_prior" in z23["notes"]
    assert z23["operating_cash_flow"] == pytest.approx(-20.0)  # 负现金流原值保留
    z22 = m[(m["symbol"] == "Z") & (m["report_period"] == "2022-12-31")].iloc[0]
    assert z22["revenue_yoy"] == pytest.approx(0.0)  # 100 vs 100
    assert z22["roe"] == pytest.approx(-8.0 / 500.0)

    y23 = m[m["symbol"] == "Y"].iloc[0]
    for col in ("gross_margin", "net_margin", "roe", "debt_ratio", "ocf_to_net_profit"):
        assert pd.isna(y23[col]), col
    for code in (
        "gross_margin:non_positive_denominator",
        "net_margin:non_positive_denominator",
        "ocf_to_net_profit:non_positive_denominator",
    ):
        assert code in y23["notes"]
    assert y23["operating_cash_flow"] == pytest.approx(5.0)


# ---------------------------------------------------------------- 输入校验


def test_missing_required_columns_raises():
    df = make_financials().drop(columns=["revenue"])
    with pytest.raises(ValueError, match="缺少列"):
        compute_financial_metrics(df)


def test_empty_or_unknown_symbol_raises():
    empty = make_financials().iloc[0:0]
    with pytest.raises(ValueError, match="为空"):
        compute_financial_metrics(empty)
    with pytest.raises(ValueError, match="symbol"):
        compute_financial_metrics(make_financials(), symbol="999999")


def test_symbol_filter_returns_only_that_symbol():
    df = make_financials()
    m = compute_financial_metrics(df, symbol="600519")
    assert len(m) == 12 and (m["symbol"] == "600519").all()
