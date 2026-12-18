"""财务数据清洗层：新浪三大报表（合并、累计值） -> financials 标准表（长表）。

职责边界与行情清洗层一致：只做**确定性转换**，不填补、不造数。

核心规则
--------
1. 只接受**合并报表**：原始表 ``类型`` 列必须全部包含「合并」（当前新浪接口均为「合并期末」），
   否则报错；输出 ``statement_scope = 'consolidated'``。
2. 日期：``报告日``（``YYYYMMDD``）→ ``YYYY-MM-DD``；必须是季末（03-31 / 06-30 / 09-30 / 12-31）。
3. 金额：统一「元」（float64），非数字/重复报告日/日期非法 → ``FinancialsCleaningError``。
4. 期间口径（``period_type``）：
   - ``annual``：年报**累计值**（报告期 12-31），直接取原始报表值；
   - ``quarter``：**单季度**。流量指标按累计差分：Q1 = Q1 累计；Q2 = 半年 − Q1；
     Q3 = 前三季 − 半年；Q4 = 全年 − 前三季；存量指标（资产/负债/权益）取该季末时点值；
   - ``ttm``：**滚动 4 个季度**。流量 = 本季累计 + 上年年报 − 上年同季累计
     （例：2026-09-30 TTM = 2026 前三季 + 2025 全年 − 2025 前三季）；存量取期末时点值。
   前序数据缺失时，派生值留空（NaN），**不填补**。
5. 字段映射（原始报表列 -> financials 列）：
   - 利润表：营业收入→revenue；营业成本→operating_cost（用于派生 gross_profit = 营业收入 − 营业成本）；
     净利润→net_profit；归属于母公司所有者的净利润→net_profit_attributable；研发费用→r_and_d_expense
   - 资产负债表：资产总计→total_assets；负债合计→total_liabilities；
     所有者权益(或股东权益)合计→total_equity；归属于母公司股东权益合计→equity_attributable
   - 现金流量表：经营活动产生的现金流量净额→operating_cash_flow
6. 质量闸门：资产负债表必须配平：|资产总计 − (负债合计 + 所有者权益合计)| ≤ max(1 元, 资产总计×1e-6)，
   不平则报错。
7. 输出报告期默认自 ``2019-01-01`` 起（2019Q1 起；2020 年的同比与平均余额需要 2019 年基期），
   原始快照仍保留全部历史（1998 年起）。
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

CSV_ENCODING = "utf-8-sig"
DEFAULT_START_DATE = "2019-01-01"

INCOME_FIELDS: dict[str, str] = {
    "revenue": "营业收入",
    "operating_cost": "营业成本",
    "net_profit": "净利润",
    "net_profit_attributable": "归属于母公司所有者的净利润",
    "r_and_d_expense": "研发费用",
}
BALANCE_FIELDS: dict[str, str] = {
    "total_assets": "资产总计",
    "total_liabilities": "负债合计",
    "total_equity": "所有者权益(或股东权益)合计",
    "equity_attributable": "归属于母公司股东权益合计",
}
CASHFLOW_FIELDS: dict[str, str] = {
    "operating_cash_flow": "经营活动产生的现金流量净额",
}

# 与 database/schema.sql 的 financials 表列顺序一致
FINANCIAL_OUTPUT_COLUMNS: list[str] = [
    "symbol",
    "report_period",
    "period_type",
    "statement_scope",
    "currency",
    "unit",
    "revenue",
    "gross_profit",
    "net_profit",
    "net_profit_attributable",
    "total_assets",
    "total_liabilities",
    "total_equity",
    "equity_attributable",
    "operating_cash_flow",
    "r_and_d_expense",
    "source",
    "source_version",
    "fetched_at",
    "source_batch",
]
PERIOD_TYPES: tuple[str, ...] = ("annual", "quarter", "ttm")
_PERIOD_ORDER = {name: i for i, name in enumerate(PERIOD_TYPES)}
_STATEMENT_CODES: tuple[str, ...] = ("income", "balance", "cashflow")


class FinancialsCleaningError(ValueError):
    """财报清洗失败：数据不满足规则。绝不静默修复或填补。"""


@dataclass(frozen=True)
class CleanedFinancials:
    """清洗结果：financials 标准表 + 摘要。"""

    frame: pd.DataFrame
    summary: dict[str, Any]


# ---------------------------------------------------------------- 单表准备


def _prepare_statement(
    raw: pd.DataFrame, fields: dict[str, str], statement: str
) -> pd.DataFrame:
    """校验并映射一张报表：返回以 report_date 为索引、列为规范名的 float64 表。"""
    if not isinstance(raw, pd.DataFrame) or raw.empty:
        raise FinancialsCleaningError(f"{statement} 为空，无法清洗")
    for required in ("报告日", "类型", *fields.values()):
        if required not in raw.columns:
            raise FinancialsCleaningError(f"{statement} 缺少必需列「{required}」")

    types = raw["类型"].astype("string").fillna("").str.strip()
    not_consolidated = ~types.str.contains("合并")
    if not_consolidated.any():
        examples = sorted(types[not_consolidated].unique().tolist())[:5]
        raise FinancialsCleaningError(
            f"{statement} 存在非合并报表记录（类型：{examples}），本层只接受合并报表，需人工核查"
        )

    raw_dates = raw["报告日"].astype("string").fillna("").str.strip()
    parsed = pd.to_datetime(raw_dates, format="%Y%m%d", errors="coerce")
    if parsed.isna().any():
        raise FinancialsCleaningError(f"{statement} 有 {int(parsed.isna().sum())} 行报告日无法解析，示例：{raw_dates[parsed.isna()].head(3).tolist()}")
    if not (parsed.dt.is_month_end & parsed.dt.month.isin([3, 6, 9, 12])).all():
        bad = raw_dates[~(parsed.dt.is_month_end & parsed.dt.month.isin([3, 6, 9, 12]))].head(3).tolist()
        raise FinancialsCleaningError(f"{statement} 存在非季末报告日：{bad}（期间口径要求报告期为季末）")

    out = pd.DataFrame({"report_date": parsed.dt.strftime("%Y-%m-%d")})
    for canonical, raw_col in fields.items():
        col = raw[raw_col]
        blank = col.isna() | (col.astype("string").fillna("").str.strip() == "")
        values = pd.to_numeric(col.where(~blank), errors="coerce")
        junk = (~blank) & values.isna()
        if junk.any():
            raise FinancialsCleaningError(
                f"{statement} 列「{raw_col}」有 {int(junk.sum())} 个非数字值：{col[junk].head(3).tolist()}"
            )
        out[canonical] = values.astype("float64")

    if out["report_date"].duplicated().any():
        dup = sorted(out.loc[out["report_date"].duplicated(keep=False), "report_date"].unique().tolist())[:5]
        raise FinancialsCleaningError(f"{statement} 存在重复报告日：{dup}")
    return out.sort_values("report_date").set_index("report_date")


# ---------------------------------------------------------------- 累计 -> 单季 / TTM


def _single_quarter(cumulative: pd.Series) -> pd.Series:
    """累计值 -> 单季度值（按自然年内的前一个累计报告期差分）；缺前序 -> NaN。"""
    lookup = cumulative.to_dict()
    values: dict[str, float] = {}
    for date_str, value in cumulative.items():
        ts = pd.Timestamp(date_str)
        year, month = ts.year, ts.month
        if month == 3:
            values[date_str] = float(value) if pd.notna(value) else np.nan
            continue
        prev_date = {6: f"{year}-03-31", 9: f"{year}-06-30", 12: f"{year}-09-30"}[month]
        prev_value = lookup.get(prev_date, np.nan)
        if pd.notna(value) and pd.notna(prev_value):
            values[date_str] = float(value) - float(prev_value)
        else:
            values[date_str] = np.nan
    return pd.Series(values, index=cumulative.index, dtype="float64")


def _ttm(cumulative: pd.Series) -> pd.Series:
    """累计值 -> 滚动 4 季值：本季累计 + 上年年报 - 上年同季累计；缺任一项 -> NaN。"""
    lookup = cumulative.to_dict()
    values: dict[str, float] = {}
    for date_str, value in cumulative.items():
        ts = pd.Timestamp(date_str)
        prev_fy = lookup.get(f"{ts.year - 1}-12-31", np.nan)
        prev_same = lookup.get(f"{ts.year - 1}-{ts.month:02d}-{ts.day:02d}", np.nan)
        if pd.notna(value) and pd.notna(prev_fy) and pd.notna(prev_same):
            values[date_str] = float(value) + float(prev_fy) - float(prev_same)
        else:
            values[date_str] = np.nan
    return pd.Series(values, index=cumulative.index, dtype="float64")


# ---------------------------------------------------------------- 主函数


def build_financials(
    symbol: str,
    income: pd.DataFrame,
    balance: pd.DataFrame,
    cashflow: pd.DataFrame,
    *,
    source_batch: str,
    start_date: str = DEFAULT_START_DATE,
    source: str = "akshare",
    source_version: str = "",
    fetched_at: str = "",
) -> CleanedFinancials:
    """把三大报表原始表清洗为 ``financials`` 标准长表（annual / quarter 单季 / ttm）。"""
    code, _exchange = normalize_symbol(symbol)
    if not isinstance(source_batch, str) or not source_batch.strip():
        raise FinancialsCleaningError("source_batch 不能为空（需记录快照批次以便追溯）")
    start = pd.to_datetime(str(start_date), format="mixed", errors="coerce")
    if pd.isna(start):
        raise FinancialsCleaningError(f"start_date 无法解析：{start_date!r}")
    start_str = start.strftime("%Y-%m-%d")

    inc = _prepare_statement(income, INCOME_FIELDS, "利润表")
    bal = _prepare_statement(balance, BALANCE_FIELDS, "资产负债表")
    cfs = _prepare_statement(cashflow, CASHFLOW_FIELDS, "现金流量表")

    # 质量闸门：资产负债表配平（只对要输出的报告期 >= start_date 强制；区间前的历史旧数据
    # 可能因早期披露/重述口径不平，不阻断建库，仅计数记录在摘要里）
    check_all = bal.dropna(subset=["total_assets", "total_liabilities", "total_equity"])
    imbalance_all = (check_all["total_assets"] - (check_all["total_liabilities"] + check_all["total_equity"])).abs()
    tol_all = np.maximum(1.0, check_all["total_assets"].abs() * 1e-6)
    bad_all = imbalance_all > tol_all
    in_scope = check_all.index >= start_str
    bad_in_scope = bad_all & in_scope
    pre_start_imbalance = int((bad_all & ~in_scope).sum())
    imbalance_max = float(imbalance_all[in_scope].max()) if int(in_scope.sum()) else 0.0
    if bad_in_scope.any():
        examples = [f"{d} 差额 {imbalance_all[d]:.2f}" for d in check_all.index[bad_in_scope][:3]]
        raise FinancialsCleaningError(
            f"资产负债表不平（|资产-(负债+权益)| 超过容差）共 {int(bad_in_scope.sum())} 期：{examples}"
        )

    # 统一时间轴：三表报告日的并集（升序）
    all_dates = sorted(set(inc.index) | set(bal.index) | set(cfs.index))
    inc = inc.reindex(all_dates)
    bal = bal.reindex(all_dates)
    cfs = cfs.reindex(all_dates)

    # 流量指标（利润表、现金流量表）：合并口径
    revenue_cum = inc["revenue"]
    cost_cum = inc["operating_cost"]
    net_profit_cum = inc["net_profit"]
    np_attr_cum = inc["net_profit_attributable"]
    rd_cum = inc["r_and_d_expense"]
    ocf_cum = cfs["operating_cash_flow"]
    gross_profit_cum = revenue_cum - cost_cum  # 任一项缺失 -> NaN

    def _flows(kind: str) -> dict[str, pd.Series]:
        """按期间类型给出流量指标（annual=累计原值；quarter=单季；ttm=滚动 4 季）。"""
        transform = {"annual": lambda s: s, "quarter": _single_quarter, "ttm": _ttm}[kind]
        rev = transform(revenue_cum)
        cost = transform(cost_cum)
        return {
            "revenue": rev,
            "gross_profit": rev - cost,  # 单季/TTM 的毛利 = 对应期间营业收入 − 营业成本
            "net_profit": transform(net_profit_cum),
            "net_profit_attributable": transform(np_attr_cum),
            "operating_cash_flow": transform(ocf_cum),
            "r_and_d_expense": transform(rd_cum),
        }

    frames = []
    for period_type in PERIOD_TYPES:
        flows = _flows(period_type)
        block = pd.DataFrame({"report_period": all_dates})
        block["period_type"] = period_type
        for name, series in flows.items():
            block[name] = series.to_numpy()
        # 存量指标：期末时点值（三种期间类型都取同一报告期末的余额）
        block["total_assets"] = bal["total_assets"].to_numpy()
        block["total_liabilities"] = bal["total_liabilities"].to_numpy()
        block["total_equity"] = bal["total_equity"].to_numpy()
        block["equity_attributable"] = bal["equity_attributable"].to_numpy()
        if period_type == "annual":
            block = block[block["report_period"].str.endswith("-12-31")].copy()
        frames.append(block)

    frame = pd.concat(frames, ignore_index=True)
    rows_all = int(len(frame))
    before_filter = frame["report_period"] < start_str
    excluded = int(before_filter.sum())
    frame = frame[~before_filter].copy()
    if frame.empty:
        raise FinancialsCleaningError(f"起始日期 {start_str} 之后没有任何报告期数据")

    frame["symbol"] = code
    frame["statement_scope"] = "consolidated"
    frame["currency"] = "CNY"
    frame["unit"] = "yuan"
    frame["source"] = source
    frame["source_version"] = source_version
    frame["fetched_at"] = fetched_at
    frame["source_batch"] = source_batch.strip()
    frame = frame[FINANCIAL_OUTPUT_COLUMNS]

    frame["_order"] = frame["period_type"].map(_PERIOD_ORDER)
    frame = frame.sort_values(["report_period", "_order"], kind="mergesort").drop(columns="_order").reset_index(drop=True)

    counts = frame["period_type"].value_counts().to_dict()
    summary: dict[str, Any] = {
        "symbol": code,
        "source_batch": source_batch.strip(),
        "statement_scope": "consolidated",
        "start_date": start_str,
        "rows_total": int(len(frame)),
        "rows_annual": int(counts.get("annual", 0)),
        "rows_quarter": int(counts.get("quarter", 0)),
        "rows_ttm": int(counts.get("ttm", 0)),
        "rows_before_start_excluded": excluded,
        "rows_all_periods": rows_all,
        "report_period_min": str(frame["report_period"].min()),
        "report_period_max": str(frame["report_period"].max()),
        "balance_sheet_max_imbalance": imbalance_max,
        "pre_start_imbalance_periods": pre_start_imbalance,
        "columns": FINANCIAL_OUTPUT_COLUMNS,
    }
    return CleanedFinancials(frame=frame, summary=summary)


def write_financials_csv(cleaned: CleanedFinancials, processed_dir: Path, symbol: str, source_batch: str) -> Path:
    """写 ``data/processed/<代码>/<代码>_financials_clean_<批次>.csv``。"""
    code = normalize_symbol(symbol)[0]
    target_dir = Path(processed_dir) / code
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{code}_financials_clean_{source_batch}.csv"
    cleaned.frame.to_csv(path, index=False, encoding=CSV_ENCODING, lineterminator="\n")
    return path


# ---------------------------------------------------------------- 快照发现与完整性


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _snapshot_coverage(meta: dict[str, Any]) -> tuple[int | None, str | None, str | None]:
    """从 meta 提取覆盖范围 ``(行数, 起始报告日, 结束报告日)``；缺字段为 None（比较时跳过该维度）。"""
    rows = meta.get("row_count")
    rows = int(rows) if rows is not None else None
    first = meta.get("report_date_min") or None
    last = meta.get("report_date_max") or None
    return rows, (str(first) if first else None), (str(last) if last else None)


def _coverage_regressions(new: tuple, old: tuple) -> list[str]:
    """new 相对 old 的覆盖缩水维度：行数变少 / 起始更晚 / 结束更早（报告日 YYYYMMDD 字典序即时间序）。"""
    n_rows, n_first, n_last = new
    o_rows, o_first, o_last = old
    reasons: list[str] = []
    if n_rows is not None and o_rows is not None and n_rows < o_rows:
        reasons.append(f"行数 {n_rows} < {o_rows}")
    if n_first is not None and o_first is not None and n_first > o_first:
        reasons.append(f"起始报告日 {n_first} 晚于 {o_first}")
    if n_last is not None and o_last is not None and n_last < o_last:
        reasons.append(f"结束报告日 {n_last} 早于 {o_last}")
    return reasons


def find_latest_financial_snapshots(
    raw_dir: Path, symbol: str, *, allow_shrink: bool = False
) -> dict[str, dict[str, Any]]:
    """在 ``data/raw/financials/<代码>/`` 下找三张报表各自最新的快照，并校验 sha256。

    返回 ``{"income": {...}, "balance": {...}, "cashflow": {...}}``，
    每项含 ``meta / csv_path / meta_path / batch``；缺任一张表 → ``FinancialsCleaningError``。

    防缩水：某张报表的最新批次相对同表任一旧批次覆盖缩水（行数变少 / 报告日跨度变窄）
    时，默认抛 :class:`FinancialsCleaningError`；确认要使用缩水批次传 ``allow_shrink=True``
    （CLI 对应 ``build_database.py --allow-shrink``），仅放行并打警告。
    """
    code = normalize_symbol(symbol)[0]
    folder = Path(raw_dir) / code
    meta_files = sorted(folder.glob("*.meta.json")) if folder.exists() else []
    if not meta_files:
        raise FinancialsCleaningError(
            f"未找到 {code} 的财报快照（{folder}），请先运行 scripts/fetch_financials.py"
        )

    candidates: dict[str, list[dict[str, Any]]] = {}
    for meta_path in meta_files:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        csv_name = meta.get("csv_file") or meta_path.name.replace(".meta.json", ".csv")
        csv_path = meta_path.parent / csv_name
        if not csv_path.exists():
            raise FinancialsCleaningError(f"meta 指向的 CSV 不存在：{csv_path}")
        actual_sha = _sha256_of(csv_path)
        if actual_sha != meta.get("sha256"):
            raise FinancialsCleaningError(
                f"财报快照 sha256 校验失败（文件可能被改动）：{csv_path.name}；"
                f"meta={meta.get('sha256')}，实际={actual_sha}"
            )
        entry = {
            "meta": meta,
            "csv_path": csv_path,
            "meta_path": meta_path,
            "batch": Path(csv_name).stem.split("_", 2)[-1],  # <代码>_<stmt>_<批次>
            "coverage": _snapshot_coverage(meta),
        }
        candidates.setdefault(str(meta["statement_code"]), []).append(entry)

    best: dict[str, dict[str, Any]] = {}
    for statement_code, entries in candidates.items():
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
                f"财报快照覆盖缩水：{code} {statement_code} 最新批次 {chosen['batch']}"
                f"（行数 {n_rows}，{n_first} ~ {n_last}）不如旧批次 {o['batch']}"
                f"（行数 {o_rows}，{o_first} ~ {o_last}）：{'；'.join(regressions)}"
            )
            if not allow_shrink:
                raise FinancialsCleaningError(
                    detail + "。默认拒绝以防误用短窗口重抓覆盖长历史；"
                    "确认要使用缩水批次请加 --allow-shrink（build_database.py）或 allow_shrink=True"
                )
            print(f"警告（已放行）：{detail}", file=sys.stderr)
        best[statement_code] = {k: chosen[k] for k in ("meta", "csv_path", "meta_path", "batch")}

    missing = [code_name for code_name in _STATEMENT_CODES if code_name not in best]
    if missing:
        raise FinancialsCleaningError(
            f"{code} 缺少财报快照：{missing}；请先运行 scripts/fetch_financials.py --symbols {code}"
        )
    return best
