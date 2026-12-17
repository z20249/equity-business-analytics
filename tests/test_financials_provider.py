"""财务取数适配层单元测试（离线：用假的 akshare 模块替代真实网络调用）。"""

from __future__ import annotations

import sys
import types

import pandas as pd
import pytest

from src.data import financials_provider as fp
from src.data.market_provider import MarketDataError


def make_income() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "报告日": ["20251231", "20250930"],
            "营业总收入": [1720.54e8, 1332.84e8],
            "营业收入": [1688.38e8, 1309.71e8],
            "营业成本": [148.92e8, 110.0e8],
            "净利润": [853.10e8, 667.17e8],
            "归属于母公司所有者的净利润": [823.20e8, 644.67e8],
            "类型": ["合并期末", "合并期末"],
        }
    )


def make_balance() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "报告日": ["20251231", "20250930"],
            "资产总计": [3038.35e8, 3183.05e8],
            "负债合计": [498.76e8, 378.83e8],
            "所有者权益(或股东权益)合计": [2539.59e8, 2804.22e8],
            "归属于母公司股东权益合计": [2446.38e8, 2712.05e8],
            "类型": ["合并期末", "合并期末"],
        }
    )


def make_cashflow() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "报告日": ["20251231", "20250930"],
            "经营活动产生的现金流量净额": [615.22e8, 840.59e8],
            "类型": ["合并期末", "合并期末"],
        }
    )


def install_fake_akshare(monkeypatch, *, frame=None, exc: Exception | None = None, exc_times: int = 0):
    calls: list[dict] = []

    def stock_financial_report_sina(**kwargs):
        calls.append(kwargs)
        if exc is not None and (exc_times == 0 or len(calls) <= exc_times):
            raise exc
        return frame

    fake = types.ModuleType("akshare")
    fake.stock_financial_report_sina = stock_financial_report_sina
    monkeypatch.setitem(sys.modules, "akshare", fake)
    return calls


def test_fetch_income_passes_expected_args_and_keeps_raw_frame(monkeypatch):
    calls = install_fake_akshare(monkeypatch, frame=make_income())
    at = pd.Timestamp("2026-12-17 15:40:00", tz="Asia/Shanghai").to_pydatetime()

    result = fp.fetch_statement("600519.SH", "利润表", fetched_at=at)

    assert calls == [{"stock": "sh600519", "symbol": "利润表"}]
    assert list(result.frame.columns) == list(make_income().columns)  # 原始列原样保留
    assert result.statement == "利润表" and result.statement_code == "income"
    assert result.symbol == "600519" and result.exchange == "SH"
    assert result.source == "akshare" and result.interface == "stock_financial_report_sina"
    assert result.attempts == 1
    assert result.fetched_at == "2026-12-17T15:40:00+08:00"
    meta = result.meta()
    assert "frame" not in meta
    assert meta["statement_code"] == "income"
    assert meta["frequency"] == "report_period_cumulative"
    assert meta["unit"] == "yuan"


@pytest.mark.parametrize(
    ("statement", "frame", "code"),
    [("资产负债表", make_balance(), "balance"), ("现金流量表", make_cashflow(), "cashflow")],
)
def test_fetch_balance_and_cashflow_codes(monkeypatch, statement, frame, code):
    calls = install_fake_akshare(monkeypatch, frame=frame)
    result = fp.fetch_statement("000858.SZ", statement)
    assert calls[0] == {"stock": "sz000858", "symbol": statement}
    assert result.statement_code == code
    assert result.symbol == "000858" and result.exchange == "SZ"


def test_fetch_missing_required_column_raises(monkeypatch):
    bad = make_income().drop(columns=["营业成本"])
    install_fake_akshare(monkeypatch, frame=bad)
    with pytest.raises(fp.FinancialsDataError, match="缺少必需列"):
        fp.fetch_statement("600519", "利润表", retry_delay=0)


def test_fetch_missing_type_column_raises(monkeypatch):
    bad = make_income().drop(columns=["类型"])
    install_fake_akshare(monkeypatch, frame=bad)
    with pytest.raises(fp.FinancialsDataError, match="类型"):
        fp.fetch_statement("600519", "利润表", retry_delay=0)


def test_fetch_retries_then_succeeds(monkeypatch):
    calls = install_fake_akshare(monkeypatch, frame=make_income(), exc=TimeoutError("read timed out"), exc_times=1)
    result = fp.fetch_statement("600519", "利润表", max_attempts=3, retry_delay=0)
    assert len(calls) == 2
    assert result.attempts == 2


def test_fetch_failure_wraps_error_with_context(monkeypatch):
    calls = install_fake_akshare(monkeypatch, exc=ConnectionError("Remote end closed"))
    with pytest.raises(fp.FinancialsDataError) as excinfo:
        fp.fetch_statement("600519", "利润表", max_attempts=2, retry_delay=0)
    message = str(excinfo.value)
    assert "ConnectionError" in message and "利润表" in message and "sh600519" in message
    assert "已尝试 2 次" in message
    assert len(calls) == 2


def test_fetch_empty_or_none_frame_raises(monkeypatch):
    install_fake_akshare(monkeypatch, frame=pd.DataFrame())
    with pytest.raises(fp.FinancialsDataError, match="空数据"):
        fp.fetch_statement("600519", "利润表", retry_delay=0)
    install_fake_akshare(monkeypatch, frame=None)
    with pytest.raises(fp.FinancialsDataError):
        fp.fetch_statement("600519", "利润表", retry_delay=0)


def test_fetch_invalid_statement_raises_value_error():
    with pytest.raises(ValueError):
        fp.fetch_statement("600519", "股东权益变动表")


def test_import_failure_becomes_financials_data_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "akshare", None)
    with pytest.raises(fp.FinancialsDataError, match="导入 AkShare 失败"):
        fp.fetch_statement("600519", "利润表", retry_delay=0)


def test_bj_symbol_rejected_by_sina_adapter():
    with pytest.raises(MarketDataError, match="北交所"):
        fp.fetch_statement("830799", "利润表", retry_delay=0)
