"""项目级配置：路径常量与公司主数据。

放在这里而不是散落在脚本里，方便第 5 周加同行公司、第 6 周 Streamlit 复用。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"  # 原始快照（不入 Git）
PROCESSED_DIR = DATA_DIR / "processed"  # 清洗后的标准表（不入 Git）
SAMPLE_DIR = DATA_DIR / "sample"  # 公开演示数据（确认许可后才放）

REPORTS_DIR = ROOT / "reports"
VALIDATION_DIR = REPORTS_DIR / "validation"
SQL_CHECKS_DIR = REPORTS_DIR / "sql_checks"

DATABASE_DIR = ROOT / "database"
DB_PATH = DATABASE_DIR / "equity.db"
SCHEMA_PATH = DATABASE_DIR / "schema.sql"
QUERIES_DIR = DATABASE_DIR / "queries"

SCHEMA_VERSION = "1.0"

# 公司主数据（对应 companies 表；来源：第 0 阶段选定的研究标的与同行，第 5 周扩充可比公司）
COMPANIES: dict[str, dict[str, str]] = {
    "600519": {"exchange": "SH", "name": "贵州茅台", "role": "research"},
    "000858": {"exchange": "SZ", "name": "五粮液", "role": "peer"},
    "000568": {"exchange": "SZ", "name": "泸州老窖", "role": "peer"},
    "600809": {"exchange": "SH", "name": "山西汾酒", "role": "peer"},
    "002304": {"exchange": "SZ", "name": "洋河股份", "role": "peer"},
}

# 默认抓取/入库的复权口径（第 1 周约定：不复权可审计，前复权供收益率计算）
DEFAULT_ADJUSTS: tuple[str, ...] = ("none", "qfq")
