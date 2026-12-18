"""行情数据清洗层：原始快照 -> 标准长表（data/processed）。

与 ``validation.py`` 的分工：
- validation：只读检查、出报告，不改变数据；
- cleaning（本模块）：做**确定性转换**，把 raw 快照变成类型明确、日期/代码统一、
  可重复入库的标准表，并输出 processed CSV。

清洗规则（只做转换，不造数据）：
1. 列名：新浪英文列原样使用；如遇东财中文列，按 validation.COLUMN_MAP 映射为英文；
2. 日期统一为 ``YYYY-MM-DD`` 文本；无法解析 -> 报错；
3. 股票代码统一为 6 位纯数字（由 ``normalize_symbol`` 校验）；
4. 类型：open/high/low/close/amount/turnover -> float64；
   volume/outstanding_share -> Int64（必须为整数，非整数 -> 报错）；
5. 按 trade_date 升序排序；
6. 完全重复行删除并记入摘要；同一交易日出现**不同数值**的多行 -> 报错，交人工核查；
7. 必需列缺失/非数字/非正价格/负成交量 -> 报错 ``CleaningError``；
   **不填补缺失、不填 0、不用前值填充**；
8. 可选列（amount/outstanding_share/turnover）整列缺失时保留为空（NULL），不编造。
"""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.data.market_provider import normalize_symbol
from src.data.validation import COLUMN_MAP

REQUIRED_RAW_COLUMNS: tuple[str, ...] = ("date", "open", "high", "low", "close", "volume")
OPTIONAL_RAW_COLUMNS: tuple[str, ...] = ("amount", "outstanding_share", "turnover")
PRICE_COLUMNS: tuple[str, ...] = ("open", "high", "low", "close")
INTEGER_COLUMNS: tuple[str, ...] = ("volume", "outstanding_share")

# 清洗输出的列顺序（即 prices 表除主键外的全部业务列）
OUTPUT_COLUMNS: list[str] = [
    "symbol",
    "trade_date",
    "adjust",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
    "outstanding_share",
    "turnover",
    "source_batch",
]

ADJUST_VALUES: tuple[str, ...] = ("none", "qfq", "hfq")
CSV_ENCODING = "utf-8-sig"


class CleaningError(ValueError):
    """清洗失败：数据不满足清洗规则。绝不静默修复或填补。"""


@dataclass(frozen=True)
class CleanedPrices:
    """清洗结果：标准表 + 可写入日志/报告的摘要。"""

    frame: pd.DataFrame
    summary: dict[str, Any]


def _blank_mask(series: pd.Series) -> pd.Series:
    """缺失掩码：NaN/None/空串都算缺失。"""
    return series.isna() | (series.astype("string").fillna("").str.strip() == "")


def _parse_int_column(series: pd.Series, col: str, *, allow_missing: bool) -> pd.Series:
    """转整数列（Int64）：非数字/非整数/负数 -> 报错；缺失按 allow_missing 处理。"""
    blank = _blank_mask(series)
    converted = pd.to_numeric(series.where(~blank), errors="coerce")
    bad = (~blank) & converted.isna()
    if bad.any():
        raise CleaningError(f"列 {col} 有 {int(bad.sum())} 个非数字值，示例：{series[bad].head(3).tolist()}")
    if converted.isna().any() and not allow_missing:
        raise CleaningError(f"列 {col} 有 {int(converted.isna().sum())} 个缺失值（不填补，需人工处理）")
    if (converted < 0).any():
        raise CleaningError(f"列 {col} 有 {int((converted < 0).sum())} 个负值")
    # 新浪的 outstanding_share 以 float 存储，存在表示误差（如 3881445239.9999995 = 3881445240 股），
    # 因此"非整数"判定带 1e-3 容差，超过容差才算真正的非整数（如 100.5）。
    non_null = converted.dropna()
    non_int = (non_null - non_null.round()).abs() > 1e-3
    if non_int.any():
        examples = non_null[non_int].head(3).tolist()
        raise CleaningError(f"列 {col} 含非整数（单位应为整数）：{examples}")
    return converted.round().astype("Int64")


def clean_prices(
    raw: pd.DataFrame,
    *,
    symbol: str,
    adjust: str,
    source_batch: str,
) -> CleanedPrices:
    """把一份 raw 行情快照清洗为 ``prices`` 标准长表。

    参数
    ----
    raw:
        原始快照 DataFrame（来自 ``pd.read_csv(snapshot, encoding="utf-8-sig")``）。
    symbol:
        6 位代码或带后缀代码，统一成 6 位。
    adjust:
        ``none`` / ``qfq`` / ``hfq``。
    source_batch:
        快照批次号（如 ``20261217T150614``），写入 ``source_batch`` 列便于追溯。
    """
    code, _exchange = normalize_symbol(symbol)
    if adjust not in ADJUST_VALUES:
        raise CleaningError(f"adjust 只能是 {ADJUST_VALUES} 之一，收到 {adjust!r}")
    if not isinstance(source_batch, str) or not source_batch.strip():
        raise CleaningError("source_batch 不能为空（需记录快照批次以便追溯）")
    if not isinstance(raw, pd.DataFrame) or raw.empty:
        raise CleaningError("原始数据为空，无法清洗")

    rows_in = int(len(raw))
    work = raw.rename(columns={raw_name: eng for raw_name, eng in COLUMN_MAP.items() if raw_name in raw.columns})

    missing_cols = [c for c in REQUIRED_RAW_COLUMNS if c not in work.columns]
    if missing_cols:
        raise CleaningError(f"缺少必需列 {missing_cols}；实际列为 {list(work.columns)}")

    # 1) 日期
    parsed_dates = pd.to_datetime(work["date"], errors="coerce", format="mixed")
    bad_dates = work.loc[parsed_dates.isna(), "date"]
    if len(bad_dates) > 0:
        raise CleaningError(f"有 {len(bad_dates)} 行日期无法解析，示例：{bad_dates.head(3).tolist()}")
    trade_date = parsed_dates.dt.strftime("%Y-%m-%d")

    out = pd.DataFrame(index=work.index)

    # 2) 价格列
    for col in PRICE_COLUMNS:
        blank = _blank_mask(work[col])
        values = pd.to_numeric(work[col].where(~blank), errors="coerce")
        bad = (~blank) & values.isna()
        if bad.any():
            raise CleaningError(f"列 {col} 有 {int(bad.sum())} 个非数字值，示例：{work.loc[bad, col].head(3).tolist()}")
        if values.isna().any():
            raise CleaningError(f"列 {col} 有 {int(values.isna().sum())} 个缺失值（不填补，需人工处理）")
        if (values <= 0).any():
            raise CleaningError(f"列 {col} 有 {int((values <= 0).sum())} 个 <= 0 的价格")
        out[col] = values.astype("float64")

    # 3) 成交量（必需，整数，非负）
    out["volume"] = _parse_int_column(work["volume"], "volume", allow_missing=False)

    # 4) 可选列：存在则校验（缺失留空，不填），整列不存在则补空列
    if "amount" in work.columns:
        blank = _blank_mask(work["amount"])
        values = pd.to_numeric(work["amount"].where(~blank), errors="coerce")
        bad = (~blank) & values.isna()
        if bad.any():
            raise CleaningError(f"列 amount 有 {int(bad.sum())} 个非数字值")
        if (values < 0).any():
            raise CleaningError(f"列 amount 有 {int((values < 0).sum())} 个负值")
        out["amount"] = values.astype("float64")
    else:
        out["amount"] = np.nan

    if "outstanding_share" in work.columns:
        out["outstanding_share"] = _parse_int_column(work["outstanding_share"], "outstanding_share", allow_missing=True)
    else:
        out["outstanding_share"] = pd.array([pd.NA] * len(work), dtype="Int64")

    if "turnover" in work.columns:
        blank = _blank_mask(work["turnover"])
        values = pd.to_numeric(work["turnover"].where(~blank), errors="coerce")
        bad = (~blank) & values.isna()
        if bad.any():
            raise CleaningError(f"列 turnover 有 {int(bad.sum())} 个非数字值")
        if (values < 0).any():
            raise CleaningError(f"列 turnover 有 {int((values < 0).sum())} 个负值")
        out["turnover"] = values.astype("float64")
    else:
        out["turnover"] = np.nan

    # 5) 统一代码、复权、批次、日期列
    out["symbol"] = code
    out["trade_date"] = trade_date.to_numpy()
    out["adjust"] = adjust
    out["source_batch"] = source_batch.strip()
    frame = out[OUTPUT_COLUMNS]

    # 6) 去重：完全重复行删除并计数；同一天不同数值 -> 报错
    rows_before_dedup = len(frame)
    frame = frame.drop_duplicates(keep="first")
    duplicates_removed = rows_before_dedup - len(frame)
    dup_dates = frame["trade_date"].duplicated(keep=False)
    if dup_dates.any():
        examples = sorted(frame.loc[dup_dates, "trade_date"].unique().tolist())[:5]
        raise CleaningError(f"同一交易日出现多条不同记录：{examples}，需人工核查，清洗层不自动取舍")

    # 7) 排序 + 类型收口
    frame = frame.sort_values("trade_date", kind="mergesort").reset_index(drop=True)
    for col in ("volume", "outstanding_share"):
        frame[col] = frame[col].astype("Int64")
    for col in ("open", "high", "low", "close", "amount", "turnover"):
        frame[col] = frame[col].astype("float64")

    summary: dict[str, Any] = {
        "symbol": code,
        "adjust": adjust,
        "source_batch": source_batch.strip(),
        "rows_in": rows_in,
        "rows_out": int(len(frame)),
        "duplicates_removed": int(duplicates_removed),
        "trade_date_min": str(frame["trade_date"].iloc[0]),
        "trade_date_max": str(frame["trade_date"].iloc[-1]),
        "columns": list(frame.columns),
        "dtypes": {c: str(t) for c, t in frame.dtypes.items()},
    }
    return CleanedPrices(frame=frame, summary=summary)


def write_clean_csv(cleaned: CleanedPrices, processed_dir: Path, symbol: str, adjust: str, source_batch: str) -> Path:
    """把清洗后的标准表写入 ``data/processed/<代码>/<代码>_<复权>_clean_<批次>.csv``。"""
    target_dir = Path(processed_dir) / normalize_symbol(symbol)[0]
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{normalize_symbol(symbol)[0]}_{adjust}_clean_{source_batch}.csv"
    cleaned.frame.to_csv(path, index=False, encoding=CSV_ENCODING, lineterminator="\n")
    return path


def sha256_of_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _snapshot_coverage(meta: dict[str, Any]) -> tuple[int | None, str | None, str | None]:
    """从 meta 提取覆盖范围 ``(行数, 起始日期, 结束日期)``；缺字段为 None（比较时跳过该维度）。"""
    rows = meta.get("row_count")
    rows = int(rows) if rows is not None else None
    first = meta.get("actual_first_date") or None
    last = meta.get("actual_last_date") or None
    return rows, (str(first) if first else None), (str(last) if last else None)


def _coverage_regressions(new: tuple, old: tuple) -> list[str]:
    """new 相对 old 的覆盖缩水维度：行数变少 / 起始更晚 / 结束更早（日期按字典序即时间序）。"""
    n_rows, n_first, n_last = new
    o_rows, o_first, o_last = old
    reasons: list[str] = []
    if n_rows is not None and o_rows is not None and n_rows < o_rows:
        reasons.append(f"行数 {n_rows} < {o_rows}")
    if n_first is not None and o_first is not None and n_first > o_first:
        reasons.append(f"起始日期 {n_first} 晚于 {o_first}")
    if n_last is not None and o_last is not None and n_last < o_last:
        reasons.append(f"结束日期 {n_last} 早于 {o_last}")
    return reasons


def find_latest_snapshots(
    raw_dir: Path, symbol: str, *, allow_shrink: bool = False
) -> dict[str, dict[str, Any]]:
    """在 ``data/raw/<代码>/`` 下找每个复权口径**最新**的快照，并校验 sha256 完整性。

    返回 ``{adjust: {"meta": dict, "csv_path": Path, "meta_path": Path, "batch": str}}``。
    优先按 meta 里的 ``fetched_at`` 选最新；sha256 不匹配直接报错（快照可能被改动）。

    防缩水：若最新批次相对同口径任一旧批次出现覆盖缩水（行数变少 / 日期跨度变窄），
    默认抛 :class:`CleaningError`（防止误用短窗口重抓覆盖掉长历史）；
    确认要使用缩水批次时传 ``allow_shrink=True``（CLI 对应 ``build_database.py --allow-shrink``），
    仅放行并打警告，不改变选择结果。
    """
    code, _exchange = normalize_symbol(symbol)
    symbol_dir = Path(raw_dir) / code
    meta_files = sorted(symbol_dir.glob("*.meta.json"))
    if not meta_files:
        raise CleaningError(f"未找到 {code} 的原始快照（{symbol_dir}），请先运行 scripts/fetch_market_data.py")

    candidates: dict[str, list[dict[str, Any]]] = {}
    for meta_path in meta_files:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        csv_name = meta.get("csv_file") or meta_path.name.replace(".meta.json", ".csv")
        csv_path = meta_path.parent / csv_name
        if not csv_path.exists():
            raise CleaningError(f"meta 指向的 CSV 不存在：{csv_path}")
        actual_sha = sha256_of_file(csv_path)
        if actual_sha != meta.get("sha256"):
            raise CleaningError(
                f"快照 sha256 校验失败（文件可能被改动）：{csv_path.name}；"
                f"meta={meta.get('sha256')}，实际={actual_sha}"
            )
        stem = Path(csv_name).stem  # <代码>_<复权>_<批次>
        entry = {
            "meta": meta,
            "csv_path": csv_path,
            "meta_path": meta_path,
            "batch": stem.split("_", 2)[-1],
            "coverage": _snapshot_coverage(meta),
        }
        candidates.setdefault(str(meta["adjust"]), []).append(entry)

    best: dict[str, dict[str, Any]] = {}
    for adjust, entries in candidates.items():
        chosen = max(entries, key=lambda e: str(e["meta"]["fetched_at"]))
        regressions: list[str] = []
        for other in entries:
            if other is chosen:
                continue
            for reason in _coverage_regressions(chosen["coverage"], other["coverage"]):
                regressions.append(f"较批次 {other['batch']}：{reason}")
        if regressions:
            n_rows, n_first, n_last = chosen["coverage"]
            o = max(
                (e for e in entries if e is not chosen),
                key=lambda e: str(e["meta"]["fetched_at"]),
            )
            o_rows, o_first, o_last = o["coverage"]
            detail = (
                f"快照覆盖缩水：{code} {adjust} 最新批次 {chosen['batch']}"
                f"（行数 {n_rows}，{n_first} ~ {n_last}）不如旧批次 {o['batch']}"
                f"（行数 {o_rows}，{o_first} ~ {o_last}）：{'；'.join(regressions)}"
            )
            if not allow_shrink:
                raise CleaningError(
                    detail + "。默认拒绝以防误用短窗口重抓覆盖长历史；"
                    "确认要使用缩水批次请加 --allow-shrink（build_database.py）或 allow_shrink=True"
                )
            print(f"警告（已放行）：{detail}", file=sys.stderr)
        best[adjust] = {k: chosen[k] for k in ("meta", "csv_path", "meta_path", "batch")}
    return best


def find_latest_index_snapshot(
    raw_dir: Path, code: str, *, allow_shrink: bool = False
) -> dict[str, Any]:
    """在 ``data/raw/index/<代码>/`` 下找指数**最新**快照并校验 sha256（第 4 周基准用）。

    与 :func:`find_latest_snapshots` 同一套防缩水规则：最新批次覆盖缩水默认报错，
    ``allow_shrink=True`` 放行并打警告。返回 ``{meta, csv_path, meta_path, batch}``。
    """
    index_dir = Path(raw_dir) / str(code)
    meta_files = sorted(index_dir.glob("*.meta.json"))
    if not meta_files:
        raise CleaningError(f"未找到指数 {code} 的快照（{index_dir}），请先运行 scripts/fetch_index_data.py")

    entries: list[dict[str, Any]] = []
    for meta_path in meta_files:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        csv_name = meta.get("csv_file") or meta_path.name.replace(".meta.json", ".csv")
        csv_path = meta_path.parent / csv_name
        if not csv_path.exists():
            raise CleaningError(f"meta 指向的 CSV 不存在：{csv_path}")
        actual_sha = sha256_of_file(csv_path)
        if actual_sha != meta.get("sha256"):
            raise CleaningError(
                f"指数快照 sha256 校验失败（文件可能被改动）：{csv_path.name}；"
                f"meta={meta.get('sha256')}，实际={actual_sha}"
            )
        entries.append(
            {
                "meta": meta,
                "csv_path": csv_path,
                "meta_path": meta_path,
                "batch": Path(csv_name).stem.split("_")[-1],
                "coverage": _snapshot_coverage(meta),
            }
        )

    chosen = max(entries, key=lambda e: str(e["meta"]["fetched_at"]))
    regressions: list[str] = []
    for other in entries:
        if other is chosen:
            continue
        for reason in _coverage_regressions(chosen["coverage"], other["coverage"]):
            regressions.append(f"较批次 {other['batch']}：{reason}")
    if regressions:
        n_rows, n_first, n_last = chosen["coverage"]
        o = max((e for e in entries if e is not chosen), key=lambda e: str(e["meta"]["fetched_at"]))
        o_rows, o_first, o_last = o["coverage"]
        detail = (
            f"指数快照覆盖缩水：{code} 最新批次 {chosen['batch']}"
            f"（行数 {n_rows}，{n_first} ~ {n_last}）不如旧批次 {o['batch']}"
            f"（行数 {o_rows}，{o_first} ~ {o_last}）：{'；'.join(regressions)}"
        )
        if not allow_shrink:
            raise CleaningError(
                detail + "。默认拒绝；确认要使用缩水批次请加 --allow-shrink 或 allow_shrink=True"
            )
        print(f"警告（已放行）：{detail}", file=sys.stderr)
    return {k: chosen[k] for k in ("meta", "csv_path", "meta_path", "batch")}
