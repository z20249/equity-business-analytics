"""Streamlit 页面冒烟测试（AppTest）：页面能跑通、不抛异常。

依赖真实 database/equity.db 与指数快照（本地数据，不入 Git）——缺失时跳过，
保证纯克隆环境下全量测试仍可通过。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from config import settings

pytest.importorskip("streamlit.testing.v1")
from streamlit.testing.v1 import AppTest  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HAS_DATA = (settings.DB_PATH.exists()) and (settings.RAW_DIR / "index" / "000300").exists()

pytestmark = pytest.mark.skipif(not HAS_DATA, reason="本地无 database/equity.db 或指数快照（数据不入 Git）")

PAGES = [
    "app.py",
    "pages/1_公司概览.py",
    "pages/2_财务分析.py",
    "pages/3_同行对比.py",
    "pages/4_市场表现.py",
    "pages/5_策略研究.py",
]


@pytest.mark.parametrize("rel_path", PAGES)
def test_page_boots_without_exception(rel_path: str):
    at = AppTest.from_file(str(ROOT / rel_path), default_timeout=60)
    at.run()
    assert not at.exception, f"{rel_path} 抛出异常：{at.exception}"
