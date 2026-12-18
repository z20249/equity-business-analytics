"""A 股行情数据获取适配层（AkShare · 新浪财经日线接口）。

职责边界：
- 只负责从数据源取回**原始**日线数据；
- 不重命名、不改类型、不清洗、不填补缺失值（那是后续清洗层的职责）；
- 网络/接口失败时抛出 :class:`MarketDataError`，绝不返回伪造数据；
- 每次取数的来源、接口、参数、抓取时间都放进 :class:`FetchResult`，
  供落盘时写入 meta.json。

数据源说明（2026-12-17 实测）：
- 原计划主路径 ``ak.stock_zh_a_hist``（东方财富）在本机网络下连续请求会被限流断连；
- 改用 ``ak.stock_zh_a_daily``（新浪财经），同一口径的不复权/前复权/后复权均可取，
  且稳定、无需 Key；
- 两个接口的字段单位不同（如成交量：东财为「手」，新浪为「股」），详见 docs/data_dictionary.md。
"""

from __future__ import annotations

import importlib.metadata
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pandas as pd

# 抓取时间统一记录为北京时间（UTC+8），避免时区歧义
CN_TZ = timezone(timedelta(hours=8))

# 本项目对外暴露的复权口径 -> AkShare stock_zh_a_daily 的 adjust 参数
ADJUST_MAP: dict[str, str] = {"none": "", "qfq": "qfq", "hfq": "hfq"}
ADJUST_LABELS: dict[str, str] = {"none": "不复权", "qfq": "前复权", "hfq": "后复权"}

# AkShare stock_zh_a_daily 返回的原始列名（快照保留原名，不在取数层重命名）
SINA_DAILY_COLUMNS: tuple[str, ...] = (
    "date",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
    "outstanding_share",
    "turnover",
)

# 取数前必须存在的核心列：缺了说明接口变了，直接报错而不是继续写快照
_CORE_COLUMNS: tuple[str, ...] = ("date", "open", "high", "low", "close", "volume")

_SYMBOL_RE = re.compile(
    r"^(?:(?P<prefix>sh|sz|bj)\.?)?(?P<code>\d{6})(?:\.(?P<suffix>sh|ss|sz|bj))?$",
    re.IGNORECASE,
)

_SUFFIX_TO_EXCHANGE = {"sh": "SH", "ss": "SH", "sz": "SZ", "bj": "BJ"}


class MarketDataError(RuntimeError):
    """行情数据获取失败（网络错误、接口变更、空数据等）。"""


@dataclass(frozen=True)
class FetchResult:
    """一次取数的结果：原始 DataFrame + 供 meta.json 使用的元数据。"""

    frame: pd.DataFrame
    symbol: str
    exchange: str
    adjust: str
    adjust_label: str
    source: str
    source_version: str
    interface: str
    frequency: str
    start_date: str
    end_date: str
    fetched_at: str
    attempts: int = 1

    def meta(self) -> dict[str, object]:
        """返回可 JSON 序列化的元数据字典（不含数据本身）。"""
        return {
            "symbol": self.symbol,
            "exchange": self.exchange,
            "adjust": self.adjust,
            "adjust_label": self.adjust_label,
            "source": self.source,
            "source_version": self.source_version,
            "interface": self.interface,
            "frequency": self.frequency,
            "start_date_requested": self.start_date,
            "end_date_requested": self.end_date,
            "fetched_at": self.fetched_at,
            "attempts": self.attempts,
        }


def _infer_exchange(code: str) -> str:
    """根据 6 位代码推断交易所（仅在用户未写后缀时使用）。"""
    if code.startswith(("5", "6", "9")):
        return "SH"
    if code.startswith(("0", "1", "2", "3")):
        return "SZ"
    if code.startswith(("4", "8")):
        return "BJ"
    raise ValueError(f"无法根据代码 {code} 推断交易所，请写成 600519.SH 形式")


def normalize_symbol(symbol: str) -> tuple[str, str]:
    """把用户输入的代码规范化为 ``(6位纯数字代码, 交易所)``。

    接受写法：``600519`` / ``600519.SH`` / ``600519.SS`` / ``sh600519`` /
    ``sh.600519`` / ``000858.SZ``。
    """
    if not isinstance(symbol, str):
        raise ValueError(f"股票代码必须是字符串，收到 {type(symbol).__name__}")
    text = symbol.strip()
    match = _SYMBOL_RE.match(text)
    if not match:
        raise ValueError(f"无法识别的股票代码：{symbol!r}。示例：600519、600519.SH、000858.SZ")
    code = match.group("code")
    suffix = (match.group("suffix") or "").lower()
    prefix = (match.group("prefix") or "").lower()
    if suffix:
        exchange = _SUFFIX_TO_EXCHANGE[suffix]
    elif prefix:
        exchange = prefix.upper()
    else:
        exchange = _infer_exchange(code)
    return code, exchange


def sina_symbol(symbol: str) -> str:
    """转为新浪接口需要的带前缀小写代码，如 ``sh600519`` / ``sz000858``。"""
    code, exchange = normalize_symbol(symbol)
    if exchange == "BJ":
        raise MarketDataError("当前新浪日线接口不支持北交所代码（BJ）；如需北交所标的，请改用其他接口。")
    return f"{exchange.lower()}{code}"


# ---------------------------------------------------------------- 指数（第 4 周基准对比）
# 指数代码与个股重叠（如 000001 既是上证指数也是平安银行），因此指数走**独立入口**，
# 不复用 normalize_symbol（裸 6 位代码会按个股规则误判交易所，见 2026-12-17 审计）。

INDEX_CATALOG: dict[str, tuple[str, str, str]] = {
    # 6 位代码: (sina 前缀, 交易所, 名称)
    "000300": ("sh", "SH", "沪深300"),
    "000001": ("sh", "SH", "上证指数"),
    "000905": ("sh", "SH", "中证500"),
    "399001": ("sz", "SZ", "深证成指"),
    "399006": ("sz", "SZ", "创业板指"),
}

_INDEX_RE = re.compile(
    r"^(?:(?P<prefix>sh|sz)\.?)?(?P<code>\d{6})(?:\.(?P<suffix>sh|sz))?$",
    re.IGNORECASE,
)


def normalize_index_symbol(symbol: str) -> tuple[str, str, str, str]:
    """指数代码规范化 -> ``(6 位代码, 交易所, 名称, sina_symbol)``。

    接受写法：``000300`` / ``sh000300`` / ``000300.SH``（裸代码仅限 INDEX_CATALOG 内的指数）。
    """
    if not isinstance(symbol, str):
        raise ValueError(f"指数代码必须是字符串，收到 {type(symbol).__name__}")
    text = symbol.strip()
    match = _INDEX_RE.match(text)
    if not match:
        raise ValueError(f"无法识别的指数代码：{symbol!r}。示例：000300、sh000300、000300.SH")
    code = match.group("code")
    suffix = (match.group("suffix") or "").lower()
    prefix = (match.group("prefix") or "").lower()
    exchange = {"sh": "SH", "sz": "SZ"}[suffix or prefix] if (suffix or prefix) else ""
    catalog = INDEX_CATALOG.get(code)
    if catalog:
        cat_prefix, cat_exchange, name = catalog
        if exchange and exchange != cat_exchange:
            raise ValueError(f"指数 {code} 应为 {cat_exchange} 交易所，收到 {exchange}")
        exchange = cat_exchange
        sina = f"{cat_prefix}{code}"
    else:
        if not exchange:
            raise ValueError(
                f"代码 {code} 不在指数目录 {sorted(INDEX_CATALOG)} 中且未写交易所前缀，"
                "无法判断是指数还是个股；请写成 sh000300 形式或先在 INDEX_CATALOG 登记。"
            )
        name = code
        sina = f"{exchange.lower()}{code}"
    return code, exchange, name, sina


def fetch_index_daily(
    symbol: str,
    start_date: str | None = None,
    end_date: str | None = None,
    *,
    max_attempts: int = 3,
    retry_delay: float = 2.0,
    fetched_at: datetime | None = None,
) -> FetchResult:
    """获取指数日线（新浪 ``ak.stock_zh_index_daily``，价格指数、无需复权）。

    接口返回全历史（不支持区间参数），本函数按 ``start_date``/``end_date`` 过滤（闭区间）。
    失败抛 :class:`MarketDataError`，不返回空表或伪造数据。
    """
    if max_attempts < 1:
        raise ValueError(f"max_attempts 至少为 1，收到 {max_attempts}")
    code, exchange, name, ak_symbol = normalize_index_symbol(symbol)
    start = normalize_date(start_date, "start_date") if start_date else None
    end = normalize_date(end_date, "end_date") if end_date else None
    if start and end and start > end:
        raise ValueError(f"开始日期 {start} 晚于结束日期 {end}")

    ak = _import_akshare()
    frame: pd.DataFrame | None = None
    last_exc: Exception | None = None
    attempts = 0
    for attempt in range(1, max_attempts + 1):
        attempts = attempt
        try:
            frame = ak.stock_zh_index_daily(symbol=ak_symbol)
            last_exc = None
            break
        except Exception as exc:
            last_exc = exc
            if attempt < max_attempts and retry_delay > 0:
                time.sleep(retry_delay * attempt)

    if last_exc is not None:
        raise MarketDataError(
            f"调用 AkShare stock_zh_index_daily 失败（代码={ak_symbol}，已尝试 {attempts} 次）："
            f"{type(last_exc).__name__}: {last_exc}。请检查网络或接口是否变更；取数失败时不会生成任何数据。"
        ) from last_exc

    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise MarketDataError(f"指数数据源返回空数据（代码={ak_symbol}）。请确认指数代码是否正确。")
    missing = [col for col in _CORE_COLUMNS if col not in frame.columns]
    if missing:
        raise MarketDataError(
            f"AkShare 指数接口返回的列与预期不符，缺少核心列 {missing}；实际列为 {list(frame.columns)}。"
        )

    work = frame.reset_index(drop=True)
    if start:
        work = work[work["date"].astype(str).str.replace("-", "", regex=False) >= start]
    if end:
        work = work[work["date"].astype(str).str.replace("-", "", regex=False) <= end]
    if work.empty:
        raise MarketDataError(f"指数 {ak_symbol} 在区间 {start}~{end} 内没有任何数据。")
    work = work.reset_index(drop=True)

    now = fetched_at or datetime.now(CN_TZ)
    if now.tzinfo is None:
        now = now.replace(tzinfo=CN_TZ)

    return FetchResult(
        frame=work,
        symbol=code,
        exchange=exchange,
        adjust="none",
        adjust_label=f"价格指数（{name}）",
        source="akshare",
        source_version=_akshare_version(),
        interface="stock_zh_index_daily",
        frequency="1d",
        start_date=start or "",
        end_date=end or "",
        fetched_at=now.isoformat(timespec="seconds"),
        attempts=attempts,
    )


def normalize_date(value: str, name: str = "date") -> str:
    """校验日期字符串（``YYYYMMDD`` 或 ``YYYY-MM-DD``），返回 ``YYYYMMDD``。"""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-?\d{2}-?\d{2}", value.strip()):
        raise ValueError(f"{name} 格式应为 YYYYMMDD 或 YYYY-MM-DD，收到 {value!r}")
    digits = value.strip().replace("-", "")
    try:
        datetime.strptime(digits, "%Y%m%d")
    except ValueError as exc:
        raise ValueError(f"{name} 不是有效日期：{value!r}") from exc
    return digits


def fetch_trade_calendar() -> list:
    """获取 A 股交易日历（新浪，``ak.tool_trade_date_hist_sina``），返回 ``datetime.date`` 列表。"""
    ak = _import_akshare()
    try:
        frame = ak.tool_trade_date_hist_sina()
    except Exception as exc:
        raise MarketDataError(
            f"调用 AkShare tool_trade_date_hist_sina 失败：{type(exc).__name__}: {exc}"
        ) from exc
    if not isinstance(frame, pd.DataFrame) or frame.empty or "trade_date" not in frame.columns:
        raise MarketDataError("交易日历接口返回空数据或缺少 trade_date 列，接口可能已变更。")
    return list(pd.to_datetime(frame["trade_date"]).dt.date)


def _akshare_version() -> str:
    try:
        return importlib.metadata.version("akshare")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _import_akshare():
    """延迟导入 AkShare，把导入失败（如被系统策略拦截）转成可读错误。"""
    try:
        import akshare as ak  # noqa: PLC0415
    except Exception as exc:  # ImportError、DLL 加载失败等
        raise MarketDataError(f"导入 AkShare 失败：{type(exc).__name__}: {exc}") from exc
    return ak


def fetch_daily_bars(
    symbol: str,
    start_date: str,
    end_date: str,
    adjust: str = "none",
    *,
    max_attempts: int = 3,
    retry_delay: float = 2.0,
    fetched_at: datetime | None = None,
) -> FetchResult:
    """获取指定 A 股的日线原始数据（不复权 / 前复权 / 后复权）。

    参数
    ----
    symbol:
        6 位代码或带交易所后缀的代码（见 :func:`normalize_symbol`）。
    start_date / end_date:
        ``YYYYMMDD`` 或 ``YYYY-MM-DD``，闭区间。
    adjust:
        ``"none"``（不复权）/ ``"qfq"``（前复权）/ ``"hfq"``（后复权）。
    max_attempts / retry_delay:
        失败重试次数与退避基数（第 n 次失败后等待 ``retry_delay * n`` 秒）。
    fetched_at:
        仅测试注入用；默认取当前北京时间。

    失败时抛出 :class:`MarketDataError`，不返回空表或伪造数据。
    """
    if max_attempts < 1:
        raise ValueError(f"max_attempts 至少为 1，收到 {max_attempts}")
    code, exchange = normalize_symbol(symbol)
    if adjust not in ADJUST_MAP:
        raise ValueError(f"adjust 只能是 {sorted(ADJUST_MAP)} 之一，收到 {adjust!r}")
    start = normalize_date(start_date, "start_date")
    end = normalize_date(end_date, "end_date")
    if start > end:
        raise ValueError(f"开始日期 {start} 晚于结束日期 {end}")
    ak_symbol = sina_symbol(symbol)

    ak = _import_akshare()
    label = ADJUST_LABELS[adjust]

    frame: pd.DataFrame | None = None
    last_exc: Exception | None = None
    attempts = 0
    for attempt in range(1, max_attempts + 1):
        attempts = attempt
        try:
            frame = ak.stock_zh_a_daily(
                symbol=ak_symbol,
                start_date=start,
                end_date=end,
                adjust=ADJUST_MAP[adjust],
            )
            last_exc = None
            break
        except Exception as exc:  # 网络异常、接口变更等
            last_exc = exc
            if attempt < max_attempts and retry_delay > 0:
                time.sleep(retry_delay * attempt)

    if last_exc is not None:
        raise MarketDataError(
            f"调用 AkShare stock_zh_a_daily 失败（代码={ak_symbol}，区间={start}~{end}，复权={label}，"
            f"已尝试 {attempts} 次）：{type(last_exc).__name__}: {last_exc}。"
            "请检查网络或接口是否变更；取数失败时不会生成任何数据。"
        ) from last_exc

    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise MarketDataError(
            f"数据源返回空数据（代码={ak_symbol}，区间={start}~{end}，复权={label}）。"
            "请确认代码与区间是否正确，或该股票在该区间是否尚未上市/已退市。"
        )
    missing = [col for col in _CORE_COLUMNS if col not in frame.columns]
    if missing:
        raise MarketDataError(
            f"AkShare 返回的列与预期不符，缺少核心列 {missing}；实际列为 {list(frame.columns)}。"
            "接口可能已变更，请先核对 AkShare 文档。"
        )

    now = fetched_at or datetime.now(CN_TZ)
    if now.tzinfo is None:
        now = now.replace(tzinfo=CN_TZ)

    return FetchResult(
        frame=frame.reset_index(drop=True),
        symbol=code,
        exchange=exchange,
        adjust=adjust,
        adjust_label=label,
        source="akshare",
        source_version=_akshare_version(),
        interface="stock_zh_a_daily",
        frequency="1d",
        start_date=start,
        end_date=end,
        fetched_at=now.isoformat(timespec="seconds"),
        attempts=attempts,
    )
