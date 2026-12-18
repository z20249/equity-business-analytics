-- Equity & Business Analytics Workbench — SQLite schema v1.0
-- 用法：由 database/db.py 的 init_db(reset=True) 执行（DROP + CREATE，可重复初始化）
-- SQLite 没有 DATE 类型，日期统一存 ISO 文本 'YYYY-MM-DD'（字典序即时间序）
-- DROP 顺序：先删视图，再删子表，最后删父表
DROP VIEW IF EXISTS v_financials_annual;
DROP VIEW IF EXISTS v_financials_quarter;
DROP VIEW IF EXISTS v_financials_ttm;
DROP VIEW IF EXISTS v_prices_qfq;
DROP VIEW IF EXISTS v_prices_none;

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

-- 财务数据（宽表核心字段；来源：新浪三大报表之合并报表，金额统一「元」unit='yuan'）
-- period_type 口径：annual = 年报累计值（12-31）；quarter = 单季度（流量按累计差分，存量取期末时点）；
--                  ttm = 滚动 4 季（流量 = 本季累计 + 上年年报 − 上年同季累计，存量取期末时点）
-- statement_scope：consolidated = 合并报表；parent = 母公司报表（当前数据源仅提供合并报表，无 parent 行）
-- 指标公式、边界规则见 docs/metric_definitions.md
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
    r_and_d_expense         REAL,
    source                  TEXT,
    source_version          TEXT,
    fetched_at              TEXT,
    source_batch            TEXT,
    PRIMARY KEY (symbol, report_period, period_type, statement_scope),
    FOREIGN KEY (symbol) REFERENCES companies (symbol) ON DELETE CASCADE
);

-- 交易日历（is_open = 1 为交易日；用于缺失交易日检测与后续年化因子）
-- 注意：当前管线只写入交易日（全部 is_open = 1），不存休市日；WHERE is_open = 0 永远为空。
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

-- 只读视图：口径安全入口。
-- 直接查基表而不带口径过滤是危险的：同一 report_period 在 financials 有
-- annual/quarter/ttm 三行（含义不同），同一交易日在 prices 有 none/qfq 两行（价格不同）。
-- 下游查询优先走视图；裸查基表时必须显式 WHERE period_type / adjust。
CREATE VIEW v_financials_annual  AS SELECT * FROM financials WHERE period_type = 'annual';
CREATE VIEW v_financials_quarter AS SELECT * FROM financials WHERE period_type = 'quarter';
CREATE VIEW v_financials_ttm     AS SELECT * FROM financials WHERE period_type = 'ttm';
CREATE VIEW v_prices_qfq         AS SELECT * FROM prices    WHERE adjust = 'qfq';
CREATE VIEW v_prices_none        AS SELECT * FROM prices    WHERE adjust = 'none';
