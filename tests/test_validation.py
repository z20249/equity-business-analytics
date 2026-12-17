"""行情数据只读校验规则单元测试（全部使用合成数据，不访问网络）。"""

from __future__ import annotations

import json

import pandas as pd
import pytest

from src.data import validation as vd


def make_raw(n: int = 5) -> pd.DataFrame:
    """构造一份干净的 AkShare 风格（中文列名）日线数据。"""
    dates = pd.bdate_range("2024-01-02", periods=n)  # 工作日，无周末
    return pd.DataFrame(
        {
            "日期": [d.strftime("%Y-%m-%d") for d in dates],
            "股票代码": ["600519"] * n,
            "开盘": [100.0 + i for i in range(n)],
            "收盘": [101.0 + i for i in range(n)],
            "最高": [102.0 + i for i in range(n)],
            "最低": [99.0 + i for i in range(n)],
            "成交量": [10000 + 100 * i for i in range(n)],
            "成交额": [1_000_000.0 + i for i in range(n)],
            "振幅": [1.0] * n,
            "涨跌幅": [0.5] * n,
            "涨跌额": [0.5] * n,
            "换手率": [0.1] * n,
        }
    )


def codes(report: vd.ValidationReport, severity: str | None = None) -> list[str]:
    return [i.code for i in report.issues if severity is None or i.severity == severity]


def test_clean_frame_passes_without_issues():
    report = vd.validate_daily_bars(make_raw(), symbol="600519", adjust_label="不复权")
    assert report.issues == []
    assert report.has_errors is False
    assert report.verdict.startswith("通过")
    assert report.row_count == 5
    assert report.actual_start == "2024-01-02"
    assert report.actual_end == "2024-01-08"
    assert report.stats["rows"] == 5
    assert report.stats["distinct_dates"] == 5


def test_validation_is_read_only_and_accepts_chinese_columns():
    raw = make_raw()
    before = raw.copy(deep=True)
    vd.validate_daily_bars(raw)
    pd.testing.assert_frame_equal(raw, before)
    assert list(raw.columns)[0] == "日期"  # 传入对象未被重命名


def test_accepts_english_canonical_columns():
    raw = make_raw().rename(columns=vd.COLUMN_MAP)
    report = vd.validate_daily_bars(raw)
    assert not report.has_errors


def test_duplicate_date_detected():
    raw = make_raw()
    raw = pd.concat([raw, raw.iloc[[2]]], ignore_index=True)
    report = vd.validate_daily_bars(raw)
    assert report.has_errors
    dup = [i for i in report.issues if i.code == "duplicate_date"]
    assert len(dup) == 1
    assert dup[0].count == 2
    assert dup[0].samples == ["2024-01-04"]
    assert "duplicate_row" in codes(report)


def test_missing_value_detected_not_filled():
    raw = make_raw()
    raw.loc[1, "收盘"] = float("nan")
    before = raw.copy(deep=True)
    report = vd.validate_daily_bars(raw)
    miss = [i for i in report.issues if i.code == "missing_value"]
    assert len(miss) == 1
    assert "收盘" in miss[0].message and "close" in miss[0].message
    assert miss[0].count == 1
    assert miss[0].samples == ["2024-01-03"]
    pd.testing.assert_frame_equal(raw, before)  # 没有被填补


def test_empty_string_counts_as_missing():
    raw = make_raw()
    raw["成交量"] = raw["成交量"].astype(object)
    raw.loc[0, "成交量"] = ""
    report = vd.validate_daily_bars(raw)
    miss = [i for i in report.issues if i.code == "missing_value"]
    assert len(miss) == 1 and miss[0].count == 1


def test_non_positive_price_detected():
    raw = make_raw()
    raw.loc[0, ["开盘", "收盘", "最高", "最低"]] = 0.0
    report = vd.validate_daily_bars(raw)
    assert "non_positive_price" in codes(report, "error")


def test_ohlc_inconsistency_detected():
    raw = make_raw()
    raw.loc[1, "最高"] = 50.0  # 最高价低于开盘/收盘/最低
    report = vd.validate_daily_bars(raw)
    assert "ohlc_high_violation" in codes(report, "error")
    raw2 = make_raw()
    raw2.loc[1, "最低"] = 500.0  # 最低价高于开盘/收盘/最高
    report2 = vd.validate_daily_bars(raw2)
    assert "ohlc_low_violation" in codes(report2, "error")


def test_negative_volume_is_error_and_zero_volume_is_warning():
    raw = make_raw()
    raw.loc[0, "成交量"] = -1
    report = vd.validate_daily_bars(raw)
    assert "negative_volume" in codes(report, "error")

    raw2 = make_raw()
    raw2.loc[0, "成交量"] = 0
    report2 = vd.validate_daily_bars(raw2)
    assert "zero_volume" in codes(report2, "warning")
    assert report2.has_errors is False
    assert report2.verdict == "通过（存在 warning 级提示，请阅读明细）"


def test_unsorted_dates_detected():
    raw = make_raw()
    raw = raw.iloc[[1, 0, 2, 3, 4]].reset_index(drop=True)
    report = vd.validate_daily_bars(raw)
    assert "date_not_sorted" in codes(report, "error")


def test_weekend_date_detected():
    raw = make_raw()
    weekend = raw.iloc[[0]].copy()
    weekend["日期"] = "2024-01-06"  # 周六
    raw = pd.concat([raw, weekend], ignore_index=True)
    report = vd.validate_daily_bars(raw)
    assert "weekend_date" in codes(report, "error")
    assert report.stats["weekend_rows"] == 1


def test_invalid_date_detected():
    raw = make_raw()
    raw.loc[0, "日期"] = "not-a-date"
    report = vd.validate_daily_bars(raw)
    bad = [i for i in report.issues if i.code == "invalid_date"]
    assert len(bad) == 1 and bad[0].count == 1
    assert report.has_errors


def test_non_numeric_price_detected():
    raw = make_raw()
    raw["收盘"] = raw["收盘"].astype(object)
    raw.loc[0, "收盘"] = "停牌"
    report = vd.validate_daily_bars(raw)
    bad = [i for i in report.issues if i.code == "non_numeric"]
    assert len(bad) == 1 and bad[0].count == 1 and bad[0].samples == ["停牌"]


def test_long_calendar_gap_is_warning_only():
    raw = make_raw(4)
    raw["日期"] = ["2024-01-02", "2024-01-03", "2024-01-25", "2024-01-26"]
    report = vd.validate_daily_bars(raw)
    gap = [i for i in report.issues if i.code == "long_calendar_gap"]
    assert len(gap) == 1 and gap[0].severity == "warning"
    assert gap[0].count == 1
    assert "22天" in gap[0].samples[0]
    assert report.has_errors is False


def test_requested_range_warnings():
    raw = make_raw()
    report = vd.validate_daily_bars(raw, requested_start="20231201", requested_end="20240201")
    assert "start_delayed" in codes(report, "warning")
    assert "end_truncated" in codes(report, "warning")
    assert report.requested_start == "2023-12-01"
    # 仅 warning，不算 error
    assert report.has_errors is False


def test_requested_range_covered_no_warning():
    raw = make_raw()
    report = vd.validate_daily_bars(raw, requested_start="20240102", requested_end="20240108")
    assert "start_delayed" not in codes(report)
    assert "end_truncated" not in codes(report)


def test_missing_required_column_returns_early():
    raw = make_raw().drop(columns=["最高"])
    report = vd.validate_daily_bars(raw)
    assert "missing_column" in codes(report, "error")
    assert "最高" in report.issues[0].message


def test_empty_frame_reports_error():
    empty = make_raw().iloc[0:0]
    report = vd.validate_daily_bars(empty)
    assert report.row_count == 0
    assert "empty_frame" in codes(report, "error")
    assert report.verdict == "无法校验（无数据）"


def test_optional_columns_missing_are_tolerated():
    raw = make_raw().drop(columns=["振幅", "涨跌幅", "涨跌额", "换手率", "成交额"])
    report = vd.validate_daily_bars(raw)
    assert not report.has_errors


def test_markdown_and_dict_serializable():
    raw = make_raw()
    raw.loc[1, "收盘"] = float("nan")
    report = vd.validate_daily_bars(
        raw, symbol="600519", adjust_label="前复权", requested_start="20240102", requested_end="20240108"
    )
    md = vd.format_report_markdown(report)
    assert "# 行情数据质量校验报告" in md
    assert "校验结论" in md
    assert "missing_value" in md
    assert "600519" in md
    payload = json.loads(json.dumps(report.to_dict(), ensure_ascii=False))
    assert payload["symbol"] == "600519"
    assert payload["error_count"] == report.error_count
    assert payload["verdict"] == report.verdict
    assert payload["issues"][0]["code"] == "missing_value"


# ---------------------------------------------------------------- 交易日历校验


def make_calendar(start: str = "2024-01-02", periods: int = 40, exclude: tuple[str, ...] = ()):
    days = [d for d in pd.bdate_range(start, periods=periods) if d.strftime("%Y-%m-%d") not in exclude]
    return [d.date() for d in days]


def test_calendar_clean_data_passes_without_heuristic_warning():
    report = vd.validate_daily_bars(
        make_raw(),
        trading_calendar=make_calendar(),
        requested_start="20240102",
        requested_end="20240108",
    )
    assert not report.has_errors
    assert report.issues == []
    assert report.stats["calendar_checked"] is True
    assert report.stats["holiday_gaps"] == 0
    assert "long_calendar_gap" not in codes(report)


def test_calendar_internal_missing_trading_day_is_error():
    raw = make_raw().drop(index=[2]).reset_index(drop=True)  # 删掉 2024-01-04（周四，交易日）
    report = vd.validate_daily_bars(raw, trading_calendar=make_calendar())
    missing = [i for i in report.issues if i.code == "missing_trading_days"]
    assert len(missing) == 1
    assert missing[0].severity == "error"
    assert missing[0].count == 1
    assert missing[0].samples == ["2024-01-04"]
    assert "long_calendar_gap" not in codes(report)


def test_calendar_holiday_gap_is_not_flagged_as_missing():
    # 2024-01-04 在日历里被剔除（模拟法定节假日），数据里也自然没有这一天
    raw = make_raw(5)
    raw["日期"] = ["2024-01-02", "2024-01-03", "2024-01-05", "2024-01-08", "2024-01-09"]
    cal = make_calendar(periods=10, exclude=("2024-01-04",))
    report = vd.validate_daily_bars(raw, trading_calendar=cal)
    assert not report.has_errors
    assert "missing_trading_days" not in codes(report)
    assert report.stats["holiday_gaps"] == 1  # 仅 01-03 → 01-05 这一处节假日缺口；01-05→01-08 是普通周末不算


def test_calendar_non_trading_day_in_data_is_error():
    raw = make_raw()  # 含 2024-01-04
    cal = make_calendar(exclude=("2024-01-04",))  # 日历里 01-04 不是交易日
    report = vd.validate_daily_bars(raw, trading_calendar=cal)
    bad = [i for i in report.issues if i.code == "non_trading_day"]
    assert len(bad) == 1 and bad[0].severity == "error"
    assert bad[0].samples == ["2024-01-04"]


def test_calendar_leading_and_trailing_warnings():
    cal = make_calendar(start="2023-12-25", periods=30, exclude=("2024-01-01",))  # 剔除元旦
    raw = make_raw()  # 2024-01-02 ~ 2024-01-08
    report = vd.validate_daily_bars(
        raw, trading_calendar=cal, requested_start="20231228", requested_end="20240110"
    )
    assert report.has_errors is False
    start_w = [i for i in report.issues if i.code == "start_delayed"]
    end_w = [i for i in report.issues if i.code == "end_truncated"]
    assert len(start_w) == 1 and start_w[0].count == 2  # 12-28、12-29
    assert len(end_w) == 1 and end_w[0].count == 2  # 01-09、01-10
    assert "missing_trading_days" not in codes(report)


def test_calendar_range_insufficient_is_info_only():
    cal = make_calendar(periods=3)  # 只覆盖 01-02 ~ 01-04
    report = vd.validate_daily_bars(make_raw(), trading_calendar=cal)
    assert "calendar_range_insufficient" in codes(report, "info")
    assert report.has_errors is False
    assert report.stats["rows_outside_calendar"] == 2  # 01-05、01-08
