"""财务数据获取适配层（AkShare · 新浪三大报表接口）。

数据源：``ak.stock_financial_report_sina(stock="sh600519", symbol="利润表"/"资产负债表"/"现金流量表")``
- 返回的是**合并报表**、**累计值**（Q1 / 半年 / 前三季 / 全年），按报告期倒序；
- 本单位为「元」；
- 只负责取回原始 DataFrame + 元数据，不重命名、不清洗、不填补；
- 失败抛 :class:`FinancialsDataError`，绝不返回空表或伪造数据。
"""

from __future__ import annotations

import importlib.metadata
import time
from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from src.data.market_provider import CN_TZ, normalize_symbol, sina_symbol

# 中文报表名 -> 内部代码 + 取数前必须存在的列（缺列说明接口变了，直接报错）
STATEMENTS: dict[str, dict[str, object]] = {
    "利润表": {
        "code": "income",
        "required_columns": (
            "报告日",
            "类型",
            "营业收入",
            "营业成本",
            "净利润",
            "归属于母公司所有者的净利润",
        ),
    },
    "资产负债表": {
        "code": "balance",
        "required_columns": (
            "报告日",
            "类型",
            "资产总计",
            "负债合计",
            "所有者权益(或股东权益)合计",
            "归属于母公司股东权益合计",
        ),
    },
    "现金流量表": {
        "code": "cashflow",
        "required_columns": ("报告日", "类型", "经营活动产生的现金流量净额"),
    },
}

STATEMENT_CODES: dict[str, str] = {name: str(cfg["code"]) for name, cfg in STATEMENTS.items()}


class FinancialsDataError(RuntimeError):
    """财务数据获取失败（网络错误、接口变更、空数据、缺列等）。"""


@dataclass(frozen=True)
class StatementResult:
    """一张报表的一次取数结果。"""

    frame: pd.DataFrame
    symbol: str
    exchange: str
    statement: str  # 中文报表名：利润表 / 资产负债表 / 现金流量表
    statement_code: str  # income / balance / cashflow
    source: str
    source_version: str
    interface: str
    fetched_at: str
    attempts: int = 1

    def meta(self) -> dict[str, object]:
        return {
            "symbol": self.symbol,
            "exchange": self.exchange,
            "statement": self.statement,
            "statement_code": self.statement_code,
            "source": self.source,
            "source_version": self.source_version,
            "interface": self.interface,
            "frequency": "report_period_cumulative",  # 累计口径，按报告期
            "currency": "CNY",
            "unit": "yuan",
            "fetched_at": self.fetched_at,
            "attempts": self.attempts,
        }


def _akshare_version() -> str:
    try:
        return importlib.metadata.version("akshare")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _import_akshare():
    try:
        import akshare as ak  # noqa: PLC0415
    except Exception as exc:  # ImportError、DLL 加载失败等
        raise FinancialsDataError(f"导入 AkShare 失败：{type(exc).__name__}: {exc}") from exc
    return ak


def fetch_statement(
    symbol: str,
    statement: str,
    *,
    max_attempts: int = 3,
    retry_delay: float = 2.0,
    fetched_at: datetime | None = None,
) -> StatementResult:
    """获取指定 A 股的一张财务报表原始数据（合并报表、累计值）。"""
    if max_attempts < 1:
        raise ValueError(f"max_attempts 至少为 1，收到 {max_attempts}")
    if statement not in STATEMENTS:
        raise ValueError(f"statement 只能是 {list(STATEMENTS)} 之一，收到 {statement!r}")
    code, exchange = normalize_symbol(symbol)
    ak_symbol = sina_symbol(symbol)  # sh600519 / sz000858；北交所会抛 MarketDataError

    cfg = STATEMENTS[statement]
    statement_code = str(cfg["code"])
    required_columns = tuple(str(c) for c in cfg["required_columns"])  # type: ignore[union-attr]

    ak = _import_akshare()
    frame: pd.DataFrame | None = None
    last_exc: Exception | None = None
    attempts = 0
    for attempt in range(1, max_attempts + 1):
        attempts = attempt
        try:
            frame = ak.stock_financial_report_sina(stock=ak_symbol, symbol=statement)
            last_exc = None
            break
        except Exception as exc:  # 网络异常、接口变更等
            last_exc = exc
            if attempt < max_attempts and retry_delay > 0:
                time.sleep(retry_delay * attempt)

    if last_exc is not None:
        raise FinancialsDataError(
            f"调用 AkShare stock_financial_report_sina 失败（代码={ak_symbol}，报表={statement}，"
            f"已尝试 {attempts} 次）：{type(last_exc).__name__}: {last_exc}。"
            "请检查网络或接口是否变更；取数失败时不会生成任何数据。"
        ) from last_exc

    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise FinancialsDataError(
            f"数据源返回空数据（代码={ak_symbol}，报表={statement}）。请确认代码是否正确或该股是否尚未上市。"
        )
    missing = [col for col in required_columns if col not in frame.columns]
    if missing:
        raise FinancialsDataError(
            f"AkShare 返回的 {statement} 缺少必需列 {missing}；实际共 {len(frame.columns)} 列"
            f"（前 15 列：{list(frame.columns)[:15]}）。接口可能已变更，请先核对 AkShare 文档。"
        )

    now = fetched_at or datetime.now(CN_TZ)
    if now.tzinfo is None:
        now = now.replace(tzinfo=CN_TZ)

    return StatementResult(
        frame=frame.reset_index(drop=True),
        symbol=code,
        exchange=exchange,
        statement=statement,
        statement_code=statement_code,
        source="akshare",
        source_version=_akshare_version(),
        interface="stock_financial_report_sina",
        fetched_at=now.isoformat(timespec="seconds"),
        attempts=attempts,
    )
