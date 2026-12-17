"""真实网络集成测试（默认跳过，避免 CI / 离线环境因限流误报失败）。

运行方式（PowerShell）：
    $env:RUN_NETWORK_TESTS = "1"
    .\\.venv\\Scripts\\python.exe -m pytest tests\\test_integration_akshare.py -v
"""

from __future__ import annotations

import os

import pytest

from src.data.market_provider import fetch_daily_bars

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_NETWORK_TESTS") != "1",
    reason="需要真实网络的集成测试，设置环境变量 RUN_NETWORK_TESTS=1 后才运行",
)


def test_fetch_real_maotai_daily():
    result = fetch_daily_bars("600519", "20240102", "20240131", adjust="none")
    assert len(result.frame) >= 15
    assert {"date", "open", "high", "low", "close", "volume"}.issubset(result.frame.columns)
    dates = result.frame["date"].astype(str).tolist()
    assert dates == sorted(dates)
    assert dates[0] >= "2024-01-02" and dates[-1] <= "2024-01-31"
