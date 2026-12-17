-- Equity & Business Analytics Workbench — SQLite schema v1.0
-- 用法：由 database/db.py 的 init_db(reset=True) 执行（DROP + CREATE，可重复初始化）
-- SQLite 没有 DATE 类型，日期统一存 ISO 文本 'YYYY-MM-DD'（字典序即时间序）
-- DROP 顺序：先删子表，再删父表

DROP TABLE IF EXISTS prices;
DROP TABLE IF EXISTS financials;
DROP TABLE IF EXISTS companies;
DROP TABLE IF EXISTS trade_calendar;
DROP TABLE IF EXISTS schema_meta;

-- 公司主数据
CREATE TABLE companies (
    symbol     TEXT PRIMARY KEY
               CHECK (length(symbol) = 6 AND symbol GLOB '[0-9][0-9][0-9][0-9][0-9][0-9]'),
    exchange   TEXT NOT NULL CHECK (exchange IN ('SH', 'SZ', 'BJ')),
    name       TEXT NOT NULL,
    role       TEXT NOT NULL CHECK (role IN ('research', 'peer', 'other')),
    currency   TEXT NOT NULL DEFAULT 'CNY',
    updated_at TEXT NOT NULL
);

-- 行情日线（长表：复权口径作为维度；主键 = symbol + trade_date + adjust）
-- 价格单位：元/股；volume 单位：股；amount 单位：元；outstanding_share 单位：股；turnover 为小数
CREATE TABLE prices (
    symbol            TEXT NOT NULL,
    trade_date        TEXT NOT NULL
                      CHECK (trade_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    adjust            TEXT NOT NULL CHECK (adjust IN ('none', 'qfq', 'hfq')),
    open              REAL NOT NULL CHECK (open > 0),
    high              REAL NOT NULL CHECK (high > 0),
    low               REAL NOT NULL CHECK (low > 0),
    close             REAL NOT NULL CHECK (close > 0),
    volume            INTEGER NOT NULL CHECK (volume >= 0),
    amount            REAL,
    outstanding_share INTEGER,
    turnover          REAL,
    source_batch      TEXT NOT NULL,
    PRIMARY KEY (symbol, trade_date, adjust),
    FOREIGN KEY (symbol) REFERENCES companies (symbol) ON DELETE CASCADE
);
CREATE INDEX idx_prices_symbol_adjust_date ON prices (symbol, adjust, trade_date);

-- 财务数据（宽表核心字段；第 2 周只建空表，第 3 周接入 AkShare 财报后填充）
-- 金额单位统一为 元（unit = 'yuan'）；合并报表 = consolidated，母公司报表 = parent
CREATE TABLE financials (
    symbol                  TEXT NOT NULL,
    report_period           TEXT NOT NULL
                            CHECK (report_period GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    period_type             TEXT NOT NULL CHECK (period_type IN ('annual', 'quarter', 'ttm')),
    statement_scope         TEXT NOT NULL CHECK (statement_scope IN ('consolidated', 'parent')),
    currency                TEXT NOT NULL DEFAULT 'CNY',
    unit                    TEXT NOT NULL DEFAULT 'yuan',
    revenue                 REAL,
    gross_profit            REAL,
    net_profit              REAL,
    net_profit_attributable REAL,
    total_assets            REAL,
    total_liabilities       REAL,
    total_equity            REAL,
    equity_attributable     REAL,
    operating_cash_flow     REAL,
    source                  TEXT,
    source_version          TEXT,
    fetched_at              TEXT,
    PRIMARY KEY (symbol, report_period, period_type, statement_scope),
    FOREIGN KEY (symbol) REFERENCES companies (symbol) ON DELETE CASCADE
);

-- 交易日历（is_open = 1 为交易日；用于缺失交易日检测与后续年化因子）
CREATE TABLE trade_calendar (
    cal_date TEXT PRIMARY KEY
             CHECK (cal_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    is_open  INTEGER NOT NULL CHECK (is_open IN (0, 1))
);

-- 元数据（schema 版本、构建时间、所用快照批次等，便于审计与复现）
CREATE TABLE schema_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
