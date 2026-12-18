"""财报清洗层单元测试：累计值 -> 单季 / TTM 差分、字段映射、质量闸门（合成数据）。"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.data import financials_cleaning as fc

# 合成累计报表：2018–2020 共 12 个季度。
# 每年累计营收：2018 = [70, 150, 250, 340]；2019 = [80, 180, 300, 420]；2020 = [100, 220, 360, 500]
REV_CUM = {
    2018: [70.0, 150.0, 250.0, 340.0],
    2019: [80.0, 180.0, 300.0, 420.0],
    2020: [100.0, 220.0, 360.0, 500.0],
}
QUARTER_ENDS = ["03-31", "06-30", "09-30", "12-31"]


def make_statements() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    inc_rows, bs_rows, cf_rows = [], [], []
    q_index = 0
    for year, cums in REV_CUM.items():
        for month_day, rev_cum in zip(QUARTER_ENDS, cums):
            date = f"{year}{month_day.replace('-', '')}"
            inc_rows.append(
                {
                    "报告日": date,
                    "类型": "合并期末",
                    "营业收入": rev_cum,
                    "营业成本": rev_cum * 0.4,
                    "净利润": rev_cum * 0.2,
                    "归属于母公司所有者的净利润": rev_cum * 0.18,
                    "研发费用": rev_cum * 0.05,
                }
            )
            assets = 1000.0 + 50.0 * q_index
            liab = 400.0
            equity = assets - liab
            bs_rows.append(
                {
                    "报告日": date,
                    "类型": "合并期末",
                    "资产总计": assets,
                    "负债合计": liab,
                    "所有者权益(或股东权益)合计": equity,
                    "归属于母公司股东权益合计": equity - 50.0,
                }
            )
            cf_rows.append(
                {
                    "报告日": date,
                    "类型": "合并期末",
                    "经营活动产生的现金流量净额": rev_cum * 0.25,
                }
            )
            q_index += 1
    return pd.DataFrame(inc_rows), pd.DataFrame(bs_rows), pd.DataFrame(cf_rows)


def build(income=None, balance=None, cashflow=None, **over):
    inc, bal, cfs = make_statements()
    kwargs = {
        "source_batch": "TESTBATCH",
        "start_date": "2019-01-01",
        "source": "akshare",
        "source_version": "1.17.94",
        "fetched_at": "2026-12-17T15:40:00+08:00",
    }
    kwargs.update(over)
    return fc.build_financials(
        "600519",
        inc if income is None else income,
        bal if balance is None else balance,
        cfs if cashflow is None else cashflow,
        **kwargs,
    )


def row(frame: pd.DataFrame, period: str, period_type: str) -> pd.Series:
    sub = frame[(frame["report_period"] == period) & (frame["period_type"] == period_type)]
    assert len(sub) == 1, f"{period} {period_type} 应恰有 1 行，实际 {len(sub)}"
    return sub.iloc[0]


# ---------------------------------------------------------------- 结构与常数


def test_output_structure_counts_and_constants():
    res = build()
    f = res.frame
    assert list(f.columns) == fc.FINANCIAL_OUTPUT_COLUMNS
    assert len(f) == 18  # 2019、2020 两年：annual 2 + quarter 8 + ttm 8
    assert res.summary["rows_annual"] == 2 and res.summary["rows_quarter"] == 8 and res.summary["rows_ttm"] == 8
    assert res.summary["report_period_min"] == "2019-03-31"
    assert res.summary["report_period_max"] == "2020-12-31"
    assert res.summary["statement_scope"] == "consolidated"
    assert (f["statement_scope"] == "consolidated").all()
    assert (f["symbol"] == "600519").all()
    assert (f["currency"] == "CNY").all() and (f["unit"] == "yuan").all()
    assert (f["source_batch"] == "TESTBATCH").all()
    assert (f["fetched_at"] == "2026-12-17T15:40:00+08:00").all()
    assert res.summary["balance_sheet_max_imbalance"] == 0.0
    assert res.summary["pre_start_imbalance_periods"] == 0
    # 2018 原始数据被排除在输出之外
    assert (f["report_period"] >= "2019-01-01").all()


def test_annual_rows_use_cumulative_values():
    f = build().frame
    r2019 = row(f, "2019-12-31", "annual")
    assert r2019["revenue"] == 420.0
    assert r2019["gross_profit"] == pytest.approx(420.0 - 168.0)
    assert r2019["net_profit"] == pytest.approx(84.0)
    assert r2019["net_profit_attributable"] == pytest.approx(75.6)
    assert r2019["operating_cash_flow"] == pytest.approx(105.0)
    assert r2019["r_and_d_expense"] == pytest.approx(21.0)  # 累计值 420 × 0.05
    # 年末余额：2019 年是第 7 个季度（index 7）
    assert r2019["total_assets"] == pytest.approx(1000.0 + 50.0 * 7)
    assert r2019["total_liabilities"] == 400.0
    assert r2019["total_equity"] == pytest.approx(r2019["total_assets"] - 400.0)
    assert r2019["equity_attributable"] == pytest.approx(r2019["total_equity"] - 50.0)


def test_single_quarter_flows_are_differenced():
    f = build().frame
    # 2020：累计 [100, 220, 360, 500] -> 单季 [100, 120, 140, 140]
    assert row(f, "2020-03-31", "quarter")["revenue"] == pytest.approx(100.0)
    q2 = row(f, "2020-06-30", "quarter")
    assert q2["revenue"] == pytest.approx(120.0)
    assert q2["gross_profit"] == pytest.approx(120.0 - 48.0)  # 毛利 = 单季营收 − 单季成本
    assert q2["net_profit"] == pytest.approx(24.0)
    assert q2["net_profit_attributable"] == pytest.approx(21.6)
    assert q2["operating_cash_flow"] == pytest.approx(30.0)
    assert q2["r_and_d_expense"] == pytest.approx(6.0)  # 单季 11 − 5（累计差分同其他流量）
    assert row(f, "2020-09-30", "quarter")["revenue"] == pytest.approx(140.0)
    assert row(f, "2020-12-31", "quarter")["revenue"] == pytest.approx(140.0)
    # 四个单季之和 == 全年
    total = sum(row(f, f"2020-{md}", "quarter")["revenue"] for md in ("03-31", "06-30", "09-30", "12-31"))
    assert total == pytest.approx(row(f, "2020-12-31", "annual")["revenue"])


def test_ttm_flows_rolling_four_quarters():
    f = build().frame
    # 2020Q2 TTM = 本季累计 220 + 上年年报 420 − 上年同季累计 180 = 460
    t2 = row(f, "2020-06-30", "ttm")
    assert t2["revenue"] == pytest.approx(460.0)
    assert t2["gross_profit"] == pytest.approx(460.0 - 184.0)
    assert t2["net_profit"] == pytest.approx(92.0)
    assert t2["operating_cash_flow"] == pytest.approx(115.0)
    assert t2["r_and_d_expense"] == pytest.approx(23.0)  # TTM = 11 + 21 − 9
    # 2019Q1 TTM = 80 + 340 − 70 = 350（用到了 2018 原始数据，虽然 2018 不输出）
    assert row(f, "2019-03-31", "ttm")["revenue"] == pytest.approx(350.0)
    # 年末 TTM == 年报
    assert row(f, "2020-12-31", "ttm")["revenue"] == pytest.approx(500.0)
    # TTM 与单季共用期末余额
    assert t2["total_assets"] == pytest.approx(row(f, "2020-06-30", "quarter")["total_assets"])
    assert t2["equity_attributable"] == pytest.approx(row(f, "2020-06-30", "quarter")["equity_attributable"])


def test_start_date_filter_keeps_derivation_from_earlier_raw():
    res = build(start_date="2020-01-01")
    f = res.frame
    assert len(f) == 9  # 2020：annual 1 + quarter 4 + ttm 4
    assert res.summary["rows_before_start_excluded"] == 18  # 2018、2019 两年共 18 行被排除
    assert (f["report_period"] >= "2020-01-01").all()
    # 2020Q1 TTM 仍由 2019 原始累计算出：100 + 420 − 80 = 440
    assert row(f, "2020-03-31", "ttm")["revenue"] == pytest.approx(440.0)


def test_rows_sorted_by_period_then_type_order():
    f = build().frame
    first = f.iloc[0]
    assert (first["report_period"], first["period_type"]) == ("2019-03-31", "quarter")
    idx = f.index[(f["report_period"] == "2019-12-31")].tolist()
    assert list(f.loc[idx, "period_type"]) == ["annual", "quarter", "ttm"]


# ---------------------------------------------------------------- 缺失/异常：不填补、不造假


def test_missing_prior_quarter_leaves_single_quarter_nan():
    inc, bal, cfs = make_statements()
    inc = inc[inc["报告日"] != "20190331"].reset_index(drop=True)  # 删掉 2019Q1 利润表
    res = build(income=inc)
    f = res.frame
    assert pd.isna(row(f, "2019-06-30", "quarter")["revenue"])  # 无法差分 -> NaN，不填补
    # TTM 不依赖上一季度累计：H1 2019(180) + FY2018(340) − H1 2018(150) = 370，仍可计算
    assert row(f, "2019-06-30", "ttm")["revenue"] == pytest.approx(370.0)
    # 缺 2019Q1 只会让 2019Q2 的单季值缺失，后续季度差分恢复正常
    assert row(f, "2019-09-30", "quarter")["revenue"] == pytest.approx(300.0 - 180.0)
    assert row(f, "2019-12-31", "annual")["revenue"] == pytest.approx(420.0)


def test_missing_operating_cost_leaves_gross_profit_nan():
    inc, bal, cfs = make_statements()
    inc.loc[inc["报告日"] == "20201231", "营业成本"] = np.nan
    f = build(income=inc).frame
    assert pd.isna(row(f, "2020-12-31", "annual")["gross_profit"])
    assert row(f, "2020-12-31", "annual")["revenue"] == pytest.approx(500.0)  # 营收仍可用
    assert pd.isna(row(f, "2020-12-31", "ttm")["gross_profit"])  # TTM 毛利用到该期成本 -> NaN


# ---------------------------------------------------------------- 质量闸门


def test_balance_sheet_imbalance_in_scope_raises():
    inc, bal, cfs = make_statements()
    bal.loc[bal["报告日"] == "20200630", "资产总计"] = bal.loc[bal["报告日"] == "20200630", "资产总计"] + 100.0
    with pytest.raises(fc.FinancialsCleaningError, match="资产负债表不平"):
        build(balance=bal)


def test_pre_start_imbalance_recorded_but_not_raising():
    inc, bal, cfs = make_statements()
    bal.loc[bal["报告日"] == "20180630", "资产总计"] = bal.loc[bal["报告日"] == "20180630", "资产总计"] + 100.0
    res = build(balance=bal)
    assert res.summary["pre_start_imbalance_periods"] == 1
    assert res.summary["balance_sheet_max_imbalance"] <= 1e-6


@pytest.mark.parametrize(
    ("changer", "match"),
    [
        (lambda inc, bal, cfs: inc.assign(类型=["母公司报表"] * len(inc)), "非合并报表"),
        (lambda inc, bal, cfs: pd.concat([inc, inc.iloc[[0]]], ignore_index=True), "重复报告日"),
        (lambda inc, bal, cfs: inc.assign(报告日=inc["报告日"].astype(str).str.replace("20200630", "2020-06-30")), "无法解析"),
        (lambda inc, bal, cfs: inc.assign(报告日=inc["报告日"].astype(str).str.replace("20200630", "20200430")), "非季末"),
        (lambda inc, bal, cfs: inc.assign(营业收入=inc["营业收入"].astype(object).where(inc["报告日"] != "20200630", "异常")), "非数字"),
        (lambda inc, bal, cfs: inc.drop(columns=["营业成本"]), "缺少必需列"),
    ],
)
def test_invalid_inputs_raise(changer, match):
    inc, bal, cfs = make_statements()
    changed = changer(inc, bal, cfs)
    if isinstance(changed, tuple):
        inc2, bal2, cfs2 = changed
    else:
        inc2, bal2, cfs2 = changed, bal, cfs
    with pytest.raises(fc.FinancialsCleaningError, match=match):
        build(income=inc2, balance=bal2, cashflow=cfs2)


def test_empty_inputs_and_bad_args_raise():
    inc, bal, cfs = make_statements()
    with pytest.raises(fc.FinancialsCleaningError, match="为空"):
        build(income=inc.iloc[0:0])
    with pytest.raises(fc.FinancialsCleaningError, match="source_batch"):
        build(source_batch="  ")
    with pytest.raises(fc.FinancialsCleaningError, match="start_date"):
        build(start_date="not-a-date")
    with pytest.raises(fc.FinancialsCleaningError, match="没有任何报告期"):
        build(start_date="2030-01-01")


# ---------------------------------------------------------------- 落盘与快照发现


def write_fin_snapshot(root: Path, symbol: str, statement_code: str, batch: str, fetched_at: str, frame: pd.DataFrame, *, tamper: bool = False) -> Path:
    folder = root / symbol
    folder.mkdir(parents=True, exist_ok=True)
    csv_path = folder / f"{symbol}_{statement_code}_{batch}.csv"
    frame.to_csv(csv_path, index=False, encoding="utf-8-sig", lineterminator="\n")
    sha = "0" * 64 if tamper else fc._sha256_of(csv_path)
    meta = {
        "symbol": symbol,
        "statement_code": statement_code,
        "fetched_at": fetched_at,
        "csv_file": csv_path.name,
        "sha256": sha,
        "row_count": len(frame),
        "report_date_min": str(frame["报告日"].min()),
        "report_date_max": str(frame["报告日"].max()),
    }
    (folder / f"{symbol}_{statement_code}_{batch}.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False), encoding="utf-8"
    )
    return csv_path


def test_write_financials_csv(tmp_path: Path):
    res = build()
    out = fc.write_financials_csv(res, tmp_path / "processed", "600519.SH", "TESTBATCH")
    assert out.name == "600519_financials_clean_TESTBATCH.csv"
    back = pd.read_csv(out, encoding="utf-8-sig")
    assert list(back.columns) == fc.FINANCIAL_OUTPUT_COLUMNS
    assert len(back) == 18


def test_find_latest_financial_snapshots_picks_latest(tmp_path: Path):
    inc, bal, cfs = make_statements()
    write_fin_snapshot(tmp_path, "600519", "income", "20261201T000000", "2026-12-01T00:00:00+08:00", inc.head(2))
    write_fin_snapshot(tmp_path, "600519", "income", "20261217T153959", "2026-12-17T15:39:59+08:00", inc)
    write_fin_snapshot(tmp_path, "600519", "balance", "20261217T153959", "2026-12-17T15:39:59+08:00", bal)
    write_fin_snapshot(tmp_path, "600519", "cashflow", "20261217T153959", "2026-12-17T15:39:59+08:00", cfs)

    snaps = fc.find_latest_financial_snapshots(tmp_path, "600519")
    assert set(snaps) == {"income", "balance", "cashflow"}
    assert snaps["income"]["batch"] == "20261217T153959"
    assert len(pd.read_csv(snaps["income"]["csv_path"], encoding="utf-8-sig")) == len(inc)


def test_find_latest_financial_snapshots_shrink_raises_unless_allowed(tmp_path: Path):
    """某张报表最新批次行数变少（短窗口重抓）→ 默认报错；allow_shrink=True 才放行。"""
    inc, bal, cfs = make_statements()
    write_fin_snapshot(tmp_path, "600519", "income", "20261201T000000", "2026-12-01T00:00:00+08:00", inc)
    write_fin_snapshot(tmp_path, "600519", "income", "20261217T153959", "2026-12-17T15:39:59+08:00", inc.head(3))
    write_fin_snapshot(tmp_path, "600519", "balance", "20261217T153959", "2026-12-17T15:39:59+08:00", bal)
    write_fin_snapshot(tmp_path, "600519", "cashflow", "20261217T153959", "2026-12-17T15:39:59+08:00", cfs)

    with pytest.raises(fc.FinancialsCleaningError, match="覆盖缩水"):
        fc.find_latest_financial_snapshots(tmp_path, "600519")

    snaps = fc.find_latest_financial_snapshots(tmp_path, "600519", allow_shrink=True)
    assert snaps["income"]["batch"] == "20261217T153959"
    assert snaps["income"]["meta"]["row_count"] == 3


def test_find_latest_financial_snapshots_missing_or_tampered(tmp_path: Path):
    inc, bal, cfs = make_statements()
    write_fin_snapshot(tmp_path, "600519", "income", "B1", "2026-12-17T15:39:59+08:00", inc, tamper=True)
    write_fin_snapshot(tmp_path, "600519", "balance", "B1", "2026-12-17T15:39:59+08:00", bal)
    with pytest.raises(fc.FinancialsCleaningError, match="sha256"):
        fc.find_latest_financial_snapshots(tmp_path, "600519")

    # 干净快照但缺现金流量表
    tmp2 = tmp_path / "v2"
    write_fin_snapshot(tmp2, "600519", "income", "B1", "2026-12-17T15:39:59+08:00", inc)
    write_fin_snapshot(tmp2, "600519", "balance", "B1", "2026-12-17T15:39:59+08:00", bal)
    with pytest.raises(fc.FinancialsCleaningError, match="缺少财报快照"):
        fc.find_latest_financial_snapshots(tmp2, "600519")

    with pytest.raises(fc.FinancialsCleaningError, match="未找到"):
        fc.find_latest_financial_snapshots(tmp_path / "empty", "600519")
