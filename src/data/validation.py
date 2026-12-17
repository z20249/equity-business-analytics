"""行情数据质量校验（只读）。

原则：
- 只检查、只报告：不修改、不填补、不删除任何记录；
- 每条规则给出严重级别（error / warning / info）、命中条数与样本；
- 输入列名可以是新浪接口返回的规范英文列名，也可以是 AkShare 东方财富接口的中文列名；
- 与网络无关，只用传入的 DataFrame 判断，方便用合成数据做单元测试。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import pandas as pd

# AkShare 原始列名 -> 规范英文列名（仅校验时在内存中映射，不改动传入对象）
COLUMN_MAP: dict[str, str] = {
    "日期": "date",
    "股票代码": "symbol",
    "开盘": "open",
    "收盘": "close",
    "最高": "high",
    "最低": "low",
    "成交量": "volume",
    "成交额": "amount",
    "振幅": "amplitude",
    "涨跌幅": "pct_change",
    "涨跌额": "change",
    "换手率": "turnover_rate",
}

REQUIRED_COLUMNS: tuple[str, ...] = ("date", "open", "high", "low", "close", "volume")
OPTIONAL_COLUMNS: tuple[str, ...] = (
    "symbol",
    "amount",
    "amplitude",
    "pct_change",
    "change",
    "turnover_rate",
    # 新浪 stock_zh_a_daily 的附加列
    "outstanding_share",  # 流通股本（股）
    "turnover",  # 换手率（小数）
)
PRICE_COLUMNS: tuple[str, ...] = ("open", "high", "low", "close")
NUMERIC_COLUMNS: tuple[str, ...] = (
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
    "amplitude",
    "pct_change",
    "change",
    "turnover_rate",
    "outstanding_share",
    "turnover",
)

MAX_SAMPLES = 5
# 相邻两个交易日相隔超过该自然日数 -> 提示可能存在停牌/长假期/缺数据
DEFAULT_MAX_GAP_DAYS = 10

SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}

_CANONICAL_TO_RAW: dict[str, str] = {eng: raw for raw, eng in COLUMN_MAP.items()}


def _col_label(canonical: str) -> str:
    """报告里用「原始中文列名（规范名）」的写法，兼顾可读与可编程核对。"""
    raw = _CANONICAL_TO_RAW.get(canonical)
    return f"{raw}（{canonical}）" if raw else canonical


@dataclass
class Issue:
    """一条校验发现。"""

    code: str
    severity: str  # "error" | "warning" | "info"
    message: str
    count: int
    samples: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ValidationReport:
    """一次校验的结果汇总。"""

    symbol: str
    adjust_label: str
    row_count: int
    actual_start: str | None
    actual_end: str | None
    requested_start: str | None
    requested_end: str | None
    issues: list[Issue] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def error_count(self) -> int:
        return sum(i.count for i in self.issues if i.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(i.count for i in self.issues if i.severity == "warning")

    @property
    def has_errors(self) -> bool:
        return any(i.severity == "error" and i.count > 0 for i in self.issues)

    @property
    def verdict(self) -> str:
        if self.row_count == 0:
            return "无法校验（无数据）"
        if self.has_errors:
            return "未通过（存在 error 级问题，需人工核查后再使用）"
        if self.warning_count > 0:
            return "通过（存在 warning 级提示，请阅读明细）"
        return "通过（未发现问题）"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["error_count"] = self.error_count
        data["warning_count"] = self.warning_count
        data["verdict"] = self.verdict
        return data


def _samples(values: list[object], limit: int = MAX_SAMPLES) -> list[str]:
    return [str(v) for v in values[:limit]]


def _fmt_date(ts: pd.Timestamp) -> str:
    return ts.strftime("%Y-%m-%d")


def _normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    """把中文原始列名映射为英文名（只做列名映射，不改数据值，不修改原对象）。"""
    rename = {raw: eng for raw, eng in COLUMN_MAP.items() if raw in df.columns}
    return df.rename(columns=rename)


def _normalize_calendar(values) -> pd.DatetimeIndex:
    """把交易日历（date / str / datetime / Series 均可）规范为排序去重、零点化的 DatetimeIndex。"""
    idx = pd.DatetimeIndex(pd.to_datetime(list(values), errors="coerce")).dropna()
    return idx.normalize().unique().sort_values()


def validate_daily_bars(
    df: pd.DataFrame,
    *,
    symbol: str = "",
    adjust_label: str = "",
    requested_start: str | None = None,
    requested_end: str | None = None,
    max_gap_days: int = DEFAULT_MAX_GAP_DAYS,
    trading_calendar=None,
) -> ValidationReport:
    """对日线行情做只读质量校验，返回 :class:`ValidationReport`。

    ``requested_start`` / ``requested_end`` 为 ``YYYYMMDD`` 或 ``YYYY-MM-DD``，
    用于核对实际返回区间是否覆盖了请求区间。

    ``trading_calendar``：交易所交易日历（如 ``ak.tool_trade_date_hist_sina()``
    的 ``trade_date`` 列）。提供时按"缺口内是否存在应为交易日的日期"判定真实缺失，
    未提供时退化为自然日间隔启发式提示 ``long_calendar_gap``。
    """
    work = _normalize_columns(df)
    req_start = _parse_optional_date(requested_start)
    req_end = _parse_optional_date(requested_end)

    report = ValidationReport(
        symbol=symbol,
        adjust_label=adjust_label,
        row_count=len(df),
        actual_start=None,
        actual_end=None,
        requested_start=_fmt_date(req_start) if req_start is not None else None,
        requested_end=_fmt_date(req_end) if req_end is not None else None,
    )
    issues: list[Issue] = report.issues

    if len(df) == 0:
        issues.append(Issue("empty_frame", "error", "数据为空，0 行记录", 1))
        return report

    # 1) 列检查
    missing_cols = [c for c in REQUIRED_COLUMNS if c not in work.columns]
    if missing_cols:
        issues.append(
            Issue(
                "missing_column",
                "error",
                f"缺少必需列：{[_col_label(c) for c in missing_cols]}；实际列为 {list(work.columns)}",
                len(missing_cols),
            )
        )
        return report
    _known = set(REQUIRED_COLUMNS) | set(OPTIONAL_COLUMNS) | set(COLUMN_MAP.values())
    extra_cols = [c for c in work.columns if c not in _known]
    if extra_cols:
        issues.append(Issue("unexpected_column", "info", f"存在未登记的额外列：{extra_cols}", len(extra_cols)))

    # 2) 日期解析（原值已是 datetime 类型时直接用；字符串用 mixed 逐元素解析，坏值 -> NaT）
    if pd.api.types.is_datetime64_any_dtype(work["date"]):
        dates = work["date"]
    else:
        dates = pd.to_datetime(work["date"], errors="coerce", format="mixed")
    bad_dates = work.loc[dates.isna(), "date"]
    if len(bad_dates) > 0:
        issues.append(
            Issue(
                "invalid_date",
                "error",
                f"有 {len(bad_dates)} 行日期无法解析为日期",
                len(bad_dates),
                _samples(list(bad_dates)),
            )
        )
    if dates.notna().sum() == 0:
        issues.append(Issue("no_valid_date", "error", "没有任何一行日期有效，无法继续校验", 1))
        return report

    # 3) 数值列可转换性（原始快照里价格/成交量若为字符串数字，也算可解析；非数字才算错）
    numeric: dict[str, pd.Series] = {}
    for col in NUMERIC_COLUMNS:
        if col not in work.columns:
            continue
        converted = pd.to_numeric(work[col], errors="coerce")
        # 原始为缺失（NaN/None/空串）的不算"非数字"，归入缺失值规则
        raw_missing = work[col].isna() | (work[col].astype("string").fillna("").str.strip() == "")
        if col not in REQUIRED_COLUMNS:
            # 可选列（如换手率）存在空值时不算错；仅检查"非空但非数字"
            raw_missing = work[col].isna()
        bad = work.loc[~raw_missing & converted.isna(), col]
        numeric[col] = converted
        if len(bad) > 0:
            issues.append(
                Issue(
                    "non_numeric",
                    "error",
                    f"列 {_col_label(col)} 有 {len(bad)} 个非数字值",
                    len(bad),
                    _samples(list(bad)),
                )
            )

    # 4) 缺失值（必需列逐列统计；不填补）
    for col in REQUIRED_COLUMNS:
        missing_mask = work[col].isna() | (work[col].astype("string").fillna("").str.strip() == "")
        n_missing = int(missing_mask.sum())
        if n_missing > 0:
            sample_dates = [_fmt_date(d) for d in dates[missing_mask].dropna()][:MAX_SAMPLES]
            issues.append(
                Issue(
                    "missing_value",
                    "error",
                    f"必需列 {_col_label(col)} 有 {n_missing} 行缺失（不填补，交由后续清洗层按规则处理）",
                    n_missing,
                    sample_dates,
                )
            )

    # 5) 重复：同一天多行 / 整行完全相同
    dup_date_mask = dates.duplicated(keep=False)
    if dup_date_mask.any():
        dup_dates = dates[dup_date_mask].dt.strftime("%Y-%m-%d").unique().tolist()
        issues.append(
            Issue(
                "duplicate_date",
                "error",
                f"存在 {len(dup_dates)} 个重复交易日（共 {int(dup_date_mask.sum())} 行）",
                int(dup_date_mask.sum()),
                [str(d) for d in dup_dates[:MAX_SAMPLES]],
            )
        )
    dup_row_count = int(work.duplicated(keep=False).sum())
    if dup_row_count > 0:
        issues.append(
            Issue(
                "duplicate_row",
                "error",
                f"存在完全相同的重复行 {dup_row_count} 条",
                dup_row_count,
            )
        )

    # 6) 排序与周末
    valid_order_idx = dates.dropna().index
    if not dates.loc[valid_order_idx].is_monotonic_increasing:
        issues.append(Issue("date_not_sorted", "error", "日期不是升序排列", 1))
    weekend_mask = dates.dt.day_of_week >= 5
    if weekend_mask.any():
        issues.append(
            Issue(
                "weekend_date",
                "error",
                f"有 {int(weekend_mask.sum())} 行落在周六/周日（A 股周末不休市交易）",
                int(weekend_mask.sum()),
                [_fmt_date(d) for d in dates[weekend_mask].head(MAX_SAMPLES)],
            )
        )

    # 7) 价格与成交量取值
    for col in PRICE_COLUMNS:
        series = numeric.get(col)
        if series is None:
            continue
        non_positive = series <= 0
        if non_positive.any():
            issues.append(
                Issue(
                    "non_positive_price",
                    "error",
                    f"列 {col} 有 {int(non_positive.sum())} 行价格 <= 0",
                    int(non_positive.sum()),
                    [_fmt_date(d) for d in dates[non_positive].dropna().head(MAX_SAMPLES)],
                )
            )

    o = numeric.get("open")
    h = numeric.get("high")
    lo = numeric.get("low")
    c = numeric.get("close")
    if h is not None and lo is not None and c is not None and o is not None:
        high, low, close, open_ = h, lo, c, o
        # 最高价必须 >= 开/收/低；最低价必须 <= 开/收/高
        high_bad = high.notna() & low.notna() & close.notna() & open_.notna() & (
            high < pd.concat([open_, close, low], axis=1).max(axis=1)
        )
        low_bad = high.notna() & low.notna() & close.notna() & open_.notna() & (
            low > pd.concat([open_, close, high], axis=1).min(axis=1)
        )
        if high_bad.any():
            issues.append(
                Issue(
                    "ohlc_high_violation",
                    "error",
                    f"最高价 < max(开,收,低) 的行有 {int(high_bad.sum())} 条（OHLC 不自洽）",
                    int(high_bad.sum()),
                    [_fmt_date(d) for d in dates[high_bad].dropna().head(MAX_SAMPLES)],
                )
            )
        if low_bad.any():
            issues.append(
                Issue(
                    "ohlc_low_violation",
                    "error",
                    f"最低价 > min(开,收,高) 的行有 {int(low_bad.sum())} 条（OHLC 不自洽）",
                    int(low_bad.sum()),
                    [_fmt_date(d) for d in dates[low_bad].dropna().head(MAX_SAMPLES)],
                )
            )

    volume = numeric.get("volume")
    if volume is not None:
        neg_vol = volume < 0
        if neg_vol.any():
            issues.append(
                Issue(
                    "negative_volume",
                    "error",
                    f"成交量为负的行有 {int(neg_vol.sum())} 条",
                    int(neg_vol.sum()),
                    [_fmt_date(d) for d in dates[neg_vol].dropna().head(MAX_SAMPLES)],
                )
            )
        zero_vol = volume == 0
        if zero_vol.any():
            issues.append(
                Issue(
                    "zero_volume",
                    "warning",
                    f"成交量为 0 的行有 {int(zero_vol.sum())} 条（可能为停牌日，需结合公告判断，不删除）",
                    int(zero_vol.sum()),
                    [_fmt_date(d) for d in dates[zero_vol].dropna().head(MAX_SAMPLES)],
                )
            )

    amount = numeric.get("amount")
    if amount is not None and (amount < 0).any():
        n_neg = int((amount < 0).sum())
        issues.append(Issue("negative_amount", "error", f"成交额为负的行有 {n_neg} 条", n_neg))

    # 8) 区间覆盖与日期连续性
    valid_dates = dates.dropna().sort_values()
    first, last = valid_dates.iloc[0], valid_dates.iloc[-1]
    report.actual_start = _fmt_date(first)
    report.actual_end = _fmt_date(last)

    calendar_idx = _normalize_calendar(trading_calendar) if trading_calendar is not None else None

    if calendar_idx is not None and len(calendar_idx) > 0:
        # ---------- 有交易日历：精确判定缺失 ----------
        cal_min, cal_max = calendar_idx[0], calendar_idx[-1]
        cal_set = set(calendar_idx)
        report.stats["calendar_checked"] = True

        # 8a) 区间内部：相邻两行之间，日历上是交易日的日期 = 真实缺失（error）
        missing_trading: list[str] = []
        holiday_gaps = 0
        for prev_day, cur_day in zip(valid_dates.iloc[:-1], valid_dates.iloc[1:]):
            if cur_day - prev_day <= pd.Timedelta(days=1):
                continue
            expected = calendar_idx[(calendar_idx > prev_day) & (calendar_idx < cur_day)]
            if len(expected) > 0:
                missing_trading.extend(_fmt_date(d) for d in expected)
                continue
            # 缺口内如果有"工作日但不在日历里"的日子 -> 法定节假日休市（正常缺口）
            span_weekdays = pd.bdate_range(prev_day + pd.Timedelta(days=1), cur_day - pd.Timedelta(days=1))
            if any(d not in cal_set for d in span_weekdays):
                holiday_gaps += 1
        report.stats["holiday_gaps"] = holiday_gaps
        if missing_trading:
            issues.append(
                Issue(
                    "missing_trading_days",
                    "error",
                    f"区间内部缺失 {len(missing_trading)} 个交易日（依据交易日历：应为交易日但数据中没有）",
                    len(missing_trading),
                    missing_trading[:MAX_SAMPLES],
                )
            )

        # 8b) 数据里出现"非交易日"（在日历覆盖范围内但不是交易日）→ error
        non_trading_rows = [
            _fmt_date(d) for d in valid_dates if cal_min <= d <= cal_max and d not in cal_set
        ]
        if non_trading_rows:
            issues.append(
                Issue(
                    "non_trading_day",
                    "error",
                    f"有 {len(non_trading_rows)} 行日期在交易日历中不是交易日",
                    len(non_trading_rows),
                    non_trading_rows[:MAX_SAMPLES],
                )
            )

        # 8c) 请求区间首尾：落在日历上的交易日但数据未覆盖 → warning（可能是当日未发布/上市较晚）
        if req_start is not None:
            leading = calendar_idx[(calendar_idx >= req_start) & (calendar_idx < first)]
            if len(leading) > 0:
                issues.append(
                    Issue(
                        "start_delayed",
                        "warning",
                        f"请求起始日 {report.requested_start} 到实际起始日 {report.actual_start} 之间有 "
                        f"{len(leading)} 个交易日无数据（可能为上市较晚或区间内停牌）",
                        len(leading),
                        [_fmt_date(d) for d in leading[:MAX_SAMPLES]],
                    )
                )
        if req_end is not None:
            trailing = calendar_idx[(calendar_idx > last) & (calendar_idx <= req_end)]
            if len(trailing) > 0:
                issues.append(
                    Issue(
                        "end_truncated",
                        "warning",
                        f"请求结束日 {report.requested_end} 前还有 {len(trailing)} 个交易日未出现在数据中"
                        f"（实际最新 {report.actual_end}；可能为当日行情尚未发布或数据源延迟）",
                        len(trailing),
                        [_fmt_date(d) for d in trailing[:MAX_SAMPLES]],
                    )
                )
        # 日历覆盖不到的数据行（日历过期等）→ 无法判定，给 info
        unverifiable = int(((valid_dates < cal_min) | (valid_dates > cal_max)).sum())
        if unverifiable > 0:
            report.stats["rows_outside_calendar"] = unverifiable
            issues.append(
                Issue(
                    "calendar_range_insufficient",
                    "info",
                    f"有 {unverifiable} 行日期超出交易日历覆盖范围，未做日历判定",
                    unverifiable,
                )
            )
    else:
        # ---------- 无交易日历：退化启发式 ----------
        report.stats["calendar_checked"] = False
        if req_start is not None and first > req_start + pd.Timedelta(days=5):
            issues.append(
                Issue(
                    "start_delayed",
                    "warning",
                    f"实际起始日 {report.actual_start} 晚于请求起始日 {report.requested_start} 超过 5 天"
                    "（可能为区间内无更早数据：上市较晚 / 长期停牌）",
                    1,
                )
            )
        if req_end is not None and last < req_end - pd.Timedelta(days=5):
            issues.append(
                Issue(
                    "end_truncated",
                    "warning",
                    f"实际结束日 {report.actual_end} 早于请求结束日 {report.requested_end} 超过 5 天"
                    "（可能为数据尚未更新到最新交易日）",
                    1,
                )
            )

        gaps = valid_dates.diff().dropna()
        long_gaps = gaps[gaps > pd.Timedelta(days=max_gap_days)]
        if len(long_gaps) > 0:
            gap_samples = []
            for idx in long_gaps.index[:MAX_SAMPLES]:
                pos = valid_dates.index.get_loc(idx)
                prev_day = valid_dates.iloc[pos - 1]
                gap_samples.append(
                    f"{_fmt_date(prev_day)}→{_fmt_date(valid_dates.iloc[pos])}（{int(long_gaps.loc[idx].days)}天）"
                )
            issues.append(
                Issue(
                    "long_calendar_gap",
                    "warning",
                    f"相邻交易日自然日间隔超过 {max_gap_days} 天的情况有 {len(long_gaps)} 处"
                    "（可能为长假/停牌，也可能为缺数据，仅提示不推断）",
                    len(long_gaps),
                    gap_samples,
                )
            )

    # 9) 汇总统计（供数据字典与后续交叉核对）
    stats: dict[str, Any] = report.stats
    stats.update(
        {
            "rows": int(len(work)),
            "distinct_dates": int(valid_dates.nunique()),
            "calendar_days": int((last - first).days) + 1,
            "weekend_rows": int(weekend_mask.sum()),
        }
    )
    if c is not None and c.notna().any():
        stats["close_min"] = float(c.min())
        stats["close_max"] = float(c.max())
        stats["close_first"] = float(c.dropna().iloc[0])
        stats["close_last"] = float(c.dropna().iloc[-1])
    if volume is not None and volume.notna().any():
        stats["volume_min"] = float(volume.min())
        stats["volume_max"] = float(volume.max())
        stats["volume_mean"] = round(float(volume.mean()), 2)
    report.stats = stats

    issues.sort(key=lambda i: SEVERITY_ORDER.get(i.severity, 9))
    return report


def _parse_optional_date(value: str | None) -> pd.Timestamp | None:
    if value is None or value == "":
        return None
    return pd.to_datetime(str(value).strip().replace("-", ""), format="%Y%m%d")


def format_report_markdown(report: ValidationReport) -> str:
    """把校验结果渲染成 Markdown 文本。"""
    lines: list[str] = []
    lines.append("# 行情数据质量校验报告")
    lines.append("")
    lines.append(f"- 股票代码：{report.symbol or '（未知）'}")
    lines.append(f"- 复权口径：{report.adjust_label or '（未标注）'}")
    lines.append(f"- 请求区间：{report.requested_start or '（未提供）'} ~ {report.requested_end or '（未提供）'}")
    lines.append(f"- 实际区间：{report.actual_start or '—'} ~ {report.actual_end or '—'}")
    lines.append(f"- 记录行数：{report.row_count}")
    lines.append(f"- 校验结论：**{report.verdict}**")
    lines.append(f"- error 条数：{report.error_count}；warning 条数：{report.warning_count}")
    lines.append("")
    lines.append("## 校验明细")
    lines.append("")
    if report.issues:
        lines.append("| 级别 | 规则 | 条数 | 说明 | 样本 |")
        lines.append("|---|---|---|---|---|")
        for issue in report.issues:
            samples = "、".join(issue.samples) if issue.samples else "—"
            message = issue.message.replace("|", "\\|")
            lines.append(f"| {issue.severity} | `{issue.code}` | {issue.count} | {message} | {samples} |")
    else:
        lines.append("未触发任何规则。")
    lines.append("")
    lines.append("## 汇总统计")
    lines.append("")
    if report.stats:
        lines.append("| 指标 | 数值 |")
        lines.append("|---|---|")
        for key, value in report.stats.items():
            lines.append(f"| {key} | {value} |")
    else:
        lines.append("无统计值。")
    lines.append("")
    lines.append("> 说明：校验层只读，不修改、不填补、不删除任何记录。结论仅说明数据是否自洽，"
                 "不代表数据适合直接用于计算；清洗规则见第 2 周。")
    lines.append("")
    return "\n".join(lines)
