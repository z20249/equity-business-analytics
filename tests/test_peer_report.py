"""同行对比脚本的单元测试：可比性闸门 + 研发费用率（合成数据）。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "report_peer_comparison", ROOT / "scripts" / "report_peer_comparison.py"
)
rpc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rpc)


def make_fin(rows: list[dict]) -> pd.DataFrame:
    base = {
        "symbol": "600519",
        "report_period": "2025-12-31",
        "period_type": "annual",
        "statement_scope": "consolidated",
        "currency": "CNY",
        "unit": "yuan",
        "revenue": 1000.0,
        "r_and_d_expense": 5.0,
    }
    records = []
    for over in rows:
        row = dict(base)
        row.update(over)
        records.append(row)
    return pd.DataFrame(records)


def two_company_frame() -> pd.DataFrame:
    rows = []
    for sym in ("600519", "000858"):
        for y in ("2024", "2025"):
            rows.append({"symbol": sym, "report_period": f"{y}-12-31", "period_type": "annual"})
            rows.append({"symbol": sym, "report_period": f"{y}-12-31", "period_type": "ttm"})
    return make_fin(rows)


# ---------------------------------------------------------------- 可比性闸门


def test_comparability_gate_passes_on_consistent_frame():
    rpc.comparability_gate(two_company_frame(), ["600519", "000858"])  # 不抛异常即通过


def test_comparability_gate_rejects_unit_and_scope_mismatch():
    bad_unit = two_company_frame()
    bad_unit.loc[bad_unit.index[0], "unit"] = "percent"
    with pytest.raises(RuntimeError, match="unit"):
        rpc.comparability_gate(bad_unit, ["600519", "000858"])

    bad_scope = two_company_frame()
    bad_scope.loc[bad_scope.index[0], "statement_scope"] = "parent"
    with pytest.raises(RuntimeError, match="statement_scope"):
        rpc.comparability_gate(bad_scope, ["600519", "000858"])


def test_comparability_gate_rejects_period_mismatch():
    frame = two_company_frame()
    # 删掉 000858 的 2024 年记录 → 年度报告期集合不一致
    frame = frame[~((frame["symbol"] == "000858") & (frame["report_period"] == "2024-12-31"))]
    with pytest.raises(RuntimeError, match="年度报告期不一致"):
        rpc.comparability_gate(frame, ["600519", "000858"])


# ---------------------------------------------------------------- 研发费用率


def test_r_and_d_ratio_hand_examples():
    row = pd.Series({"revenue": 1000.0, "r_and_d_expense": 5.0})
    assert rpc.r_and_d_ratio(row) == pytest.approx(0.005)  # 5 / 1000

    assert rpc.r_and_d_ratio(pd.Series({"revenue": 1000.0, "r_and_d_expense": None})) is None
    assert rpc.r_and_d_ratio(pd.Series({"revenue": 1000.0, "r_and_d_expense": float("nan")})) is None
    assert rpc.r_and_d_ratio(pd.Series({"revenue": 0.0, "r_and_d_expense": 5.0})) is None
    assert rpc.r_and_d_ratio(pd.Series({"revenue": -1.0, "r_and_d_expense": 5.0})) is None
    # 研发费用为负不允许出现在清洗层；比率层视为缺失
    assert rpc.r_and_d_ratio(pd.Series({"revenue": 1000.0, "r_and_d_expense": float("nan")})) is None
