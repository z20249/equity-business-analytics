"""清洗层单元测试（合成数据，不访问网络、不读取 data/raw）。"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from src.data import cleaning as cl


def make_raw(n: int = 4) -> pd.DataFrame:
    """模拟新浪 stock_zh_a_daily 读入后的原始表（英文列，浮点存储）。"""
    dates = pd.bdate_range("2024-01-02", periods=n)
    return pd.DataFrame(
        {
            "date": [d.strftime("%Y-%m-%d") for d in dates],
            "open": [100.0 + i for i in range(n)],
            "high": [102.0 + i for i in range(n)],
            "low": [99.0 + i for i in range(n)],
            "close": [101.0 + i for i in range(n)],
            "volume": [10000.0 + 100 * i for i in range(n)],
            "amount": [1_000_000.0 + i for i in range(n)],
            "outstanding_share": [1_250_000_000.0] * n,
            "turnover": [0.001 * (i + 1) for i in range(n)],
        }
    )


def clean(raw: pd.DataFrame | None = None, **over):
    kwargs = {"symbol": "600519", "adjust": "qfq", "source_batch": "20261217T150614"}
    kwargs.update(over)
    return cl.clean_prices(make_raw() if raw is None else raw, **kwargs)


# ---------------------------------------------------------------- 基本转换


def test_clean_output_columns_and_types():
    res = clean()
    frame = res.frame
    assert list(frame.columns) == cl.OUTPUT_COLUMNS
    assert list(frame["symbol"]) == ["600519"] * 4
    assert list(frame["adjust"]) == ["qfq"] * 4
    assert list(frame["source_batch"]) == ["20261217T150614"] * 4
    assert list(frame["trade_date"]) == ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
    assert str(frame["close"].dtype) == "float64"
    assert str(frame["open"].dtype) == "float64"
    assert str(frame["volume"].dtype) == "Int64"
    assert str(frame["outstanding_share"].dtype) == "Int64"
    assert frame["volume"].iloc[0] == 10000
    assert res.summary["rows_in"] == 4 and res.summary["rows_out"] == 4
    assert res.summary["duplicates_removed"] == 0
    assert res.summary["trade_date_min"] == "2024-01-02"
    assert res.summary["trade_date_max"] == "2024-01-05"


def test_clean_sorts_by_date():
    raw = make_raw().iloc[[3, 1, 0, 2]].reset_index(drop=True)
    res = clean(raw)
    assert list(res.frame["trade_date"]) == ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
    assert list(res.frame["close"]) == [101.0, 102.0, 103.0, 104.0]


def test_chinese_column_names_supported():
    raw = make_raw().rename(
        columns={
            "date": "日期", "open": "开盘", "high": "最高", "low": "最低", "close": "收盘",
            "volume": "成交量", "amount": "成交额", "turnover": "换手率",
        }
    ).drop(columns=["outstanding_share"])
    res = clean(raw)
    assert len(res.frame) == 4
    assert res.frame["close"].iloc[0] == 101.0
    assert res.frame["outstanding_share"].isna().all()


def test_clean_accepts_six_digit_or_suffixed_symbol():
    res = clean(symbol="600519.SH")
    assert res.frame["symbol"].iloc[0] == "600519"


# ---------------------------------------------------------------- 去重规则


def test_exact_duplicate_rows_removed_and_counted():
    raw = make_raw()
    raw = pd.concat([raw, raw.iloc[[1]]], ignore_index=True)
    res = clean(raw)
    assert res.summary["rows_in"] == 5
    assert res.summary["rows_out"] == 4
    assert res.summary["duplicates_removed"] == 1
    assert res.frame["trade_date"].is_unique


def test_conflicting_duplicate_date_raises():
    raw = make_raw()
    conflict = raw.iloc[[1]].copy()
    conflict["close"] = 999.0  # 同一日期不同数值
    raw = pd.concat([raw, conflict], ignore_index=True)
    with pytest.raises(cl.CleaningError, match="同一交易日出现多条不同记录"):
        clean(raw)


# ---------------------------------------------------------------- 拒绝脏数据（不填补）


def test_missing_required_value_raises_not_filled():
    raw = make_raw()
    raw.loc[1, "close"] = float("nan")
    with pytest.raises(cl.CleaningError, match="缺失值"):
        clean(raw)


def test_empty_string_volume_counts_as_missing():
    raw = make_raw()
    raw["volume"] = raw["volume"].astype(object)
    raw.loc[0, "volume"] = ""
    with pytest.raises(cl.CleaningError, match="volume"):
        clean(raw)


def test_non_numeric_price_raises():
    raw = make_raw()
    raw["close"] = raw["close"].astype(object)
    raw.loc[0, "close"] = "停牌"
    with pytest.raises(cl.CleaningError, match="非数字"):
        clean(raw)


def test_invalid_date_raises():
    raw = make_raw()
    raw.loc[0, "date"] = "not-a-date"
    with pytest.raises(cl.CleaningError, match="日期无法解析"):
        clean(raw)


def test_non_positive_price_raises():
    raw = make_raw()
    raw.loc[0, "low"] = 0.0
    with pytest.raises(cl.CleaningError, match="<= 0"):
        clean(raw)


def test_negative_volume_raises():
    raw = make_raw()
    raw.loc[0, "volume"] = -1.0
    with pytest.raises(cl.CleaningError, match="负值"):
        clean(raw)


def test_true_non_integer_volume_raises():
    raw = make_raw()
    raw.loc[0, "volume"] = 100.5
    with pytest.raises(cl.CleaningError, match="非整数"):
        clean(raw)


def test_float_representation_noise_is_accepted_and_rounded():
    # 新浪 outstanding_share 实际出现过的浮点表示误差：3881445239.9999995 应为 3881445240
    raw = make_raw()
    raw["outstanding_share"] = 3881445239.9999995
    res = clean(raw)
    assert int(res.frame["outstanding_share"].iloc[0]) == 3881445240
    assert str(res.frame["outstanding_share"].dtype) == "Int64"


def test_optional_columns_absent_are_null_not_fabricated():
    raw = make_raw().drop(columns=["amount", "outstanding_share", "turnover"])
    res = clean(raw)
    assert res.frame["amount"].isna().all()
    assert res.frame["outstanding_share"].isna().all()
    assert res.frame["turnover"].isna().all()
    assert len(res.frame) == 4


def test_optional_column_with_some_missing_kept_null():
    raw = make_raw()
    raw.loc[1, "turnover"] = float("nan")
    res = clean(raw)
    assert pd.isna(res.frame["turnover"].iloc[1])
    assert pd.notna(res.frame["turnover"].iloc[0])


@pytest.mark.parametrize("adjust", ["bad", "QFQ", ""])
def test_invalid_adjust_raises(adjust):
    with pytest.raises(cl.CleaningError):
        clean(adjust=adjust)


def test_empty_batch_or_empty_frame_raises():
    with pytest.raises(cl.CleaningError, match="source_batch"):
        clean(source_batch="   ")
    with pytest.raises(cl.CleaningError, match="为空"):
        clean(make_raw().iloc[0:0])


def test_missing_required_column_raises():
    raw = make_raw().drop(columns=["high"])
    with pytest.raises(cl.CleaningError, match="缺少必需列"):
        clean(raw)


# ---------------------------------------------------------------- 幂等与落盘


def test_clean_is_deterministic_and_csv_bytes_stable(tmp_path: Path):
    raw = make_raw()
    res1 = clean(raw)
    res2 = clean(raw)
    pd.testing.assert_frame_equal(res1.frame, res2.frame)

    p1 = cl.write_clean_csv(res1, tmp_path / "a", "600519", "qfq", "BATCH1")
    p2 = cl.write_clean_csv(res2, tmp_path / "b", "600519", "qfq", "BATCH1")
    assert p1.name == "600519_qfq_clean_BATCH1.csv"
    assert p1.read_bytes() == p2.read_bytes()

    back = pd.read_csv(p1, encoding="utf-8-sig")
    assert list(back.columns) == cl.OUTPUT_COLUMNS
    assert len(back) == 4


# ---------------------------------------------------------------- 快照发现与完整性


def write_snapshot(root: Path, symbol: str, adjust: str, batch: str, fetched_at: str, frame: pd.DataFrame, *, tamper: bool = False):
    folder = root / symbol
    folder.mkdir(parents=True, exist_ok=True)
    csv_path = folder / f"{symbol}_{adjust}_{batch}.csv"
    frame.to_csv(csv_path, index=False, encoding="utf-8-sig", lineterminator="\n")
    sha = "0" * 64 if tamper else cl.sha256_of_file(csv_path)
    meta = {
        "symbol": symbol,
        "adjust": adjust,
        "fetched_at": fetched_at,
        "csv_file": csv_path.name,
        "sha256": sha,
        "row_count": len(frame),
        "actual_first_date": str(frame["date"].min()),
        "actual_last_date": str(frame["date"].max()),
    }
    (folder / f"{symbol}_{adjust}_{batch}.meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return csv_path


def test_find_latest_snapshots_picks_latest_and_parses_batch(tmp_path: Path):
    old = make_raw().head(2)  # 旧行情批次：覆盖较窄
    new = make_raw()          # 新批次：覆盖不变或更宽，按 fetched_at 取新
    write_snapshot(tmp_path, "600519", "none", "20261215T100000", "2026-12-15T10:00:00+08:00", old)
    write_snapshot(tmp_path, "600519", "none", "20261217T150614", "2026-12-17T15:06:17+08:00", new)
    write_snapshot(tmp_path, "600519", "qfq", "20261217T150614", "2026-12-17T15:06:18+08:00", old)

    snaps = cl.find_latest_snapshots(tmp_path, "600519")
    assert set(snaps) == {"none", "qfq"}
    assert snaps["none"]["batch"] == "20261217T150614"
    assert snaps["none"]["meta"]["row_count"] == 4
    assert snaps["qfq"]["batch"] == "20261217T150614"


def test_find_latest_snapshots_shrink_in_rows_raises_unless_allowed(tmp_path: Path):
    """最新批次行数比旧批次少（短窗口重抓）→ 默认报错；allow_shrink=True 才放行。"""
    wide = make_raw()          # 4 行，2024-01-02 ~ 2024-01-05
    narrow = make_raw().head(2)  # 2 行，2024-01-02 ~ 2024-01-03
    write_snapshot(tmp_path, "600519", "none", "20261215T100000", "2026-12-15T10:00:00+08:00", wide)
    write_snapshot(tmp_path, "600519", "none", "20261217T150614", "2026-12-17T15:06:17+08:00", narrow)

    with pytest.raises(cl.CleaningError, match="覆盖缩水"):
        cl.find_latest_snapshots(tmp_path, "600519")

    snaps = cl.find_latest_snapshots(tmp_path, "600519", allow_shrink=True)
    assert snaps["none"]["batch"] == "20261217T150614"
    assert snaps["none"]["meta"]["row_count"] == 2


def test_find_latest_snapshots_shrink_in_span_raises(tmp_path: Path):
    """行数相同但日期跨度变窄（起始更晚、结束更早）→ 同样判缩水。"""

    def frame_with_dates(dates: list[str]) -> pd.DataFrame:
        n = len(dates)
        return pd.DataFrame(
            {
                "date": dates,
                "open": [100.0] * n,
                "high": [102.0] * n,
                "low": [99.0] * n,
                "close": [101.0] * n,
                "volume": [10000.0] * n,
                "amount": [1_000_000.0] * n,
                "outstanding_share": [1_250_000_000.0] * n,
                "turnover": [0.001] * n,
            }
        )

    wide_span = frame_with_dates(["2024-01-02", "2024-01-05"])    # 2 行，2024-01-02 ~ 2024-01-05
    narrow_span = frame_with_dates(["2024-01-03", "2024-01-04"])  # 2 行，2024-01-03 ~ 2024-01-04
    write_snapshot(tmp_path, "600519", "none", "20261215T100000", "2026-12-15T10:00:00+08:00", wide_span)
    write_snapshot(tmp_path, "600519", "none", "20261217T150614", "2026-12-17T15:06:17+08:00", narrow_span)

    with pytest.raises(cl.CleaningError, match="覆盖缩水"):
        cl.find_latest_snapshots(tmp_path, "600519")

    snaps = cl.find_latest_snapshots(tmp_path, "600519", allow_shrink=True)
    assert snaps["none"]["batch"] == "20261217T150614"


def test_find_latest_snapshots_tampered_file_raises(tmp_path: Path):
    write_snapshot(tmp_path, "600519", "qfq", "20261217T150614", "2026-12-17T15:06:18+08:00", make_raw(), tamper=True)
    with pytest.raises(cl.CleaningError, match="sha256"):
        cl.find_latest_snapshots(tmp_path, "600519")


def test_find_latest_snapshots_missing_dir_raises(tmp_path: Path):
    with pytest.raises(cl.CleaningError, match="未找到"):
        cl.find_latest_snapshots(tmp_path, "600519")
