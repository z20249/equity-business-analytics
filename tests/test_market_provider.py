"""取数适配层单元测试（离线：用假的 akshare 模块替代真实网络调用）。"""

from __future__ import annotations

import sys
import types

import pandas as pd
import pytest

from src.data import market_provider as mp


def make_akshare_frame() -> pd.DataFrame:
    """模拟 AkShare stock_zh_a_daily（新浪）的返回结构。"""
    return pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03"],
            "open": [1700.0, 1710.0],
            "high": [1720.0, 1715.0],
            "low": [1698.0, 1701.0],
            "close": [1712.0, 1705.0],
            "volume": [3000000.0, 2800000.0],
            "amount": [5100000000.0, 4800000000.0],
            "outstanding_share": [1256197800.0, 1256197800.0],
            "turnover": [0.0024, 0.0022],
        }
    )


def install_fake_akshare(monkeypatch, *, frame=None, exc: Exception | None = None, exc_times: int = 0):
    """把假的 akshare 塞进 sys.modules，并记录调用参数。

    ``exc`` 与 ``exc_times`` 可模拟"前 exc_times 次抛异常，之后成功"。
    """
    calls: list[dict] = []

    def stock_zh_a_daily(**kwargs):
        calls.append(kwargs)
        if exc is not None and (exc_times == 0 or len(calls) <= exc_times):
            raise exc
        return frame

    fake = types.ModuleType("akshare")
    fake.stock_zh_a_daily = stock_zh_a_daily
    monkeypatch.setitem(sys.modules, "akshare", fake)
    return calls


# ---------------------------------------------------------------- 代码规范化


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("600519", ("600519", "SH")),
        ("600519.SH", ("600519", "SH")),
        ("600519.SS", ("600519", "SH")),
        ("sh600519", ("600519", "SH")),
        ("sh.600519", ("600519", "SH")),
        (" 600519 ", ("600519", "SH")),
        ("000858.SZ", ("000858", "SZ")),
        ("000858", ("000858", "SZ")),
        ("300750", ("300750", "SZ")),
        ("830799", ("830799", "BJ")),
    ],
)
def test_normalize_symbol_valid(raw, expected):
    assert mp.normalize_symbol(raw) == expected


@pytest.mark.parametrize("raw", ["", "abc", "60051", "6005191", "600519.HK", 600519, None])
def test_normalize_symbol_invalid(raw):
    with pytest.raises(ValueError):
        mp.normalize_symbol(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("600519", "sh600519"), ("600519.SH", "sh600519"), ("000858.SZ", "sz000858"), ("000858", "sz000858")],
)
def test_sina_symbol(raw, expected):
    assert mp.sina_symbol(raw) == expected


def test_sina_symbol_rejects_bj():
    with pytest.raises(mp.MarketDataError, match="北交所"):
        mp.sina_symbol("830799")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("20211217", "20211217"), ("2021-12-17", "20211217"), (" 20240101 ", "20240101")],
)
def test_normalize_date_valid(raw, expected):
    assert mp.normalize_date(raw) == expected


@pytest.mark.parametrize("raw", ["20211301", "2024/01/01", "2024011", "", "abcdefgh"])
def test_normalize_date_invalid(raw):
    with pytest.raises(ValueError):
        mp.normalize_date(raw)


# ---------------------------------------------------------------- 取数行为


def test_fetch_passes_expected_params_and_keeps_raw_columns(monkeypatch):
    calls = install_fake_akshare(monkeypatch, frame=make_akshare_frame())
    at = pd.Timestamp("2026-12-17 15:00:00", tz="Asia/Shanghai").to_pydatetime()

    result = mp.fetch_daily_bars("600519.SH", "2021-12-17", "2026-12-17", adjust="none", fetched_at=at)

    assert calls == [
        {"symbol": "sh600519", "start_date": "20211217", "end_date": "20261217", "adjust": ""}
    ]
    # 原始列名原样保留，不重命名
    assert list(result.frame.columns) == list(mp.SINA_DAILY_COLUMNS)
    assert result.symbol == "600519"
    assert result.exchange == "SH"
    assert result.adjust == "none"
    assert result.adjust_label == "不复权"
    assert result.source == "akshare"
    assert result.interface == "stock_zh_a_daily"
    assert result.frequency == "1d"
    assert result.start_date == "20211217"
    assert result.end_date == "20261217"
    assert result.attempts == 1
    assert result.fetched_at == "2026-12-17T15:00:00+08:00"


@pytest.mark.parametrize(("adjust", "expected"), [("qfq", "qfq"), ("hfq", "hfq")])
def test_fetch_adjust_mapping(monkeypatch, adjust, expected):
    calls = install_fake_akshare(monkeypatch, frame=make_akshare_frame())
    result = mp.fetch_daily_bars("600519", "20240101", "20240131", adjust=adjust)
    assert calls[0]["adjust"] == expected
    assert result.adjust == adjust


def test_fetch_meta_contains_no_dataframe(monkeypatch):
    install_fake_akshare(monkeypatch, frame=make_akshare_frame())
    result = mp.fetch_daily_bars("600519", "20240101", "20240131")
    meta = result.meta()
    assert "frame" not in meta
    assert meta["symbol"] == "600519"
    assert meta["adjust"] == "none"
    assert meta["attempts"] == 1


def test_fetch_network_error_wrapped_with_clear_message(monkeypatch):
    calls = install_fake_akshare(monkeypatch, exc=ConnectionError("Remote end closed connection"))
    with pytest.raises(mp.MarketDataError) as excinfo:
        mp.fetch_daily_bars("600519", "20240101", "20240131", max_attempts=2, retry_delay=0)
    message = str(excinfo.value)
    assert "ConnectionError" in message
    assert "stock_zh_a_daily" in message
    assert "sh600519" in message
    assert "已尝试 2 次" in message
    assert len(calls) == 2  # 确实重试了


def test_fetch_retries_then_succeeds(monkeypatch):
    calls = install_fake_akshare(
        monkeypatch, frame=make_akshare_frame(), exc=TimeoutError("read timed out"), exc_times=2
    )
    result = mp.fetch_daily_bars("600519", "20240101", "20240131", max_attempts=3, retry_delay=0)
    assert len(calls) == 3
    assert result.attempts == 3
    assert len(result.frame) == 2


def test_fetch_empty_frame_raises(monkeypatch):
    install_fake_akshare(monkeypatch, frame=pd.DataFrame())
    with pytest.raises(mp.MarketDataError, match="空数据"):
        mp.fetch_daily_bars("600519", "20240101", "20240131", retry_delay=0)


def test_fetch_none_frame_raises(monkeypatch):
    calls = install_fake_akshare(monkeypatch, frame=None)
    with pytest.raises(mp.MarketDataError):
        mp.fetch_daily_bars("600519", "20240101", "20240131", retry_delay=0)
    assert len(calls) == 1  # 返回 None 不算异常，不重试，直接报空数据


def test_fetch_missing_core_columns_raises(monkeypatch):
    frame = make_akshare_frame().drop(columns=["high"])
    install_fake_akshare(monkeypatch, frame=frame)
    with pytest.raises(mp.MarketDataError, match="缺少核心列"):
        mp.fetch_daily_bars("600519", "20240101", "20240131", retry_delay=0)


def test_fetch_invalid_args_raise_before_network(monkeypatch):
    calls = install_fake_akshare(monkeypatch, frame=make_akshare_frame())
    with pytest.raises(ValueError):
        mp.fetch_daily_bars("600519", "20240101", "20240131", adjust="bad")
    with pytest.raises(ValueError, match="晚于"):
        mp.fetch_daily_bars("600519", "20240201", "20240101")
    with pytest.raises(ValueError):
        mp.fetch_daily_bars("600519", "20241301", "20240131")
    with pytest.raises(ValueError):
        mp.fetch_daily_bars("600519", "20240101", "20240131", max_attempts=0)
    assert calls == []  # 参数不合法时不会发起任何取数调用


def test_import_failure_becomes_market_data_error(monkeypatch):
    # 让 import akshare 失败（模拟被环境拦截 / 未安装）
    monkeypatch.setitem(sys.modules, "akshare", None)
    with pytest.raises(mp.MarketDataError, match="导入 AkShare 失败"):
        mp.fetch_daily_bars("600519", "20240101", "20240131", retry_delay=0)


def test_fetched_frame_is_index_reset(monkeypatch):
    frame = make_akshare_frame()
    frame.index = [10, 11]
    install_fake_akshare(monkeypatch, frame=frame)
    result = mp.fetch_daily_bars("600519", "20240101", "20240131")
    assert list(result.frame.index) == [0, 1]


def test_fetch_trade_calendar(monkeypatch):
    import datetime as _dt

    fake = types.ModuleType("akshare")
    fake.tool_trade_date_hist_sina = lambda: pd.DataFrame(
        {"trade_date": [_dt.date(2024, 1, 2), _dt.date(2024, 1, 3), _dt.date(2024, 1, 4)]}
    )
    monkeypatch.setitem(sys.modules, "akshare", fake)
    cal = mp.fetch_trade_calendar()
    assert [str(d) for d in cal] == ["2024-01-02", "2024-01-03", "2024-01-04"]


def test_fetch_trade_calendar_failure_raises(monkeypatch):
    fake = types.ModuleType("akshare")

    def boom():
        raise ConnectionError("reset")

    fake.tool_trade_date_hist_sina = boom
    monkeypatch.setitem(sys.modules, "akshare", fake)
    with pytest.raises(mp.MarketDataError, match="tool_trade_date_hist_sina"):
        mp.fetch_trade_calendar()
