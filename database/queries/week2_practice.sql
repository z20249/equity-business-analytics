-- ============================================================================
-- 第 2 周 SQL 练习：11 条查询（计划书要求至少 8 条）
-- 用法：每个查询以 "-- name: <查询名>" 开头，可整段复制到 sqlite 工具 / VS Code SQLite 插件执行；
--       scripts/verify_sql.py 会按名字逐条执行，并与 pandas 结果核对。
-- 口径约定：
--   * 价格/收益率类查询用前复权 adjust = 'qfq'；成交量/成交额用不复权 adjust = 'none'（量额不随复权变）
--   * 区间示例 = 2025-01-02 ~ 2025-12-31（2025 年完整年度）
--   * "最近 30 个交易日" 按每只股票自身最新交易日向前数 30 个
-- ============================================================================

-- name: latest_30_trading_days
-- desc: 每只股票最近 30 个交易日（qfq 收盘价 + 成交量）
WITH ranked AS (
    SELECT symbol,
           trade_date,
           close,
           volume,
           ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY trade_date DESC) AS rn
    FROM prices
    WHERE adjust = 'qfq'
)
SELECT symbol, trade_date, close, volume
FROM ranked
WHERE rn <= 30
ORDER BY symbol, trade_date;

-- name: monthly_avg_close
-- desc: 月均价（qfq 收盘价的月均值、最小值、最大值与交易日数）
SELECT symbol,
       substr(trade_date, 1, 7) AS month,
       COUNT(*)                 AS trading_days,
       AVG(close)               AS avg_close,
       MIN(close)               AS min_close,
       MAX(close)               AS max_close
FROM prices
WHERE adjust = 'qfq'
GROUP BY symbol, substr(trade_date, 1, 7)
ORDER BY symbol, month;

-- name: monthly_volume
-- desc: 月成交量与月成交额（不复权口径，单位：股、元）
SELECT symbol,
       substr(trade_date, 1, 7) AS month,
       COUNT(*)                 AS trading_days,
       SUM(volume)              AS total_volume,
       SUM(amount)              AS total_amount
FROM prices
WHERE adjust = 'none'
GROUP BY symbol, substr(trade_date, 1, 7)
ORDER BY symbol, month;

-- name: period_high_low
-- desc: 区间高低价（2025 年度 qfq 最高价 / 最低价）
SELECT symbol,
       MIN(trade_date) AS first_date,
       MAX(trade_date) AS last_date,
       MAX(high)       AS period_high,
       MIN(low)        AS period_low
FROM prices
WHERE adjust = 'qfq'
  AND trade_date BETWEEN '2025-01-01' AND '2025-12-31'
GROUP BY symbol
ORDER BY symbol;

-- name: yearly_summary
-- desc: 年度汇总（交易日数、年均收盘、年度最高/最低、年成交量、年成交额）
SELECT symbol,
       substr(trade_date, 1, 4) AS year,
       COUNT(*)                 AS trading_days,
       AVG(close)               AS avg_close,
       MAX(high)                AS year_high,
       MIN(low)                 AS year_low,
       SUM(volume)              AS total_volume,
       SUM(amount)              AS total_amount
FROM prices
WHERE adjust = 'qfq'
GROUP BY symbol, substr(trade_date, 1, 4)
ORDER BY symbol, year;

-- name: missing_field_records
-- desc: 缺失记录（任一字段为 NULL 的行；预期 0 行）
SELECT symbol,
       trade_date,
       adjust,
       (open IS NULL) + (high IS NULL) + (low IS NULL) + (close IS NULL) + (volume IS NULL) AS core_nulls,
       (amount IS NULL) + (outstanding_share IS NULL) + (turnover IS NULL)                   AS optional_nulls
FROM prices
WHERE open IS NULL OR high IS NULL OR low IS NULL OR close IS NULL OR volume IS NULL
   OR amount IS NULL OR outstanding_share IS NULL OR turnover IS NULL
ORDER BY symbol, adjust, trade_date;

-- name: missing_trading_days
-- desc: 缺失交易日（每只股票数据区间内，交易日历上是交易日但 prices 没有的日期；预期 0 行）
WITH span AS (
    SELECT symbol,
           MIN(trade_date) AS first_date,
           MAX(trade_date) AS last_date
    FROM prices
    WHERE adjust = 'qfq'
    GROUP BY symbol
)
SELECT s.symbol,
       c.cal_date AS missing_date
FROM span AS s
JOIN trade_calendar AS c
  ON c.is_open = 1
 AND c.cal_date BETWEEN s.first_date AND s.last_date
LEFT JOIN prices AS p
  ON p.symbol = s.symbol
 AND p.adjust = 'qfq'
 AND p.trade_date = c.cal_date
WHERE p.trade_date IS NULL
ORDER BY s.symbol, c.cal_date;

-- name: duplicate_records
-- desc: 重复记录（同一 symbol + trade_date + adjust 出现多行；预期 0 行，主键已保证）
SELECT symbol,
       trade_date,
       adjust,
       COUNT(*) AS row_count
FROM prices
GROUP BY symbol, trade_date, adjust
HAVING COUNT(*) > 1
ORDER BY symbol, trade_date, adjust;

-- name: two_company_period_return
-- desc: 两家公司区间收益（2025 年度，qfq 收盘价：首日收盘、末日收盘、区间收益率 %）
WITH bounds AS (
    SELECT '2025-01-02' AS start_date,
           '2025-12-31' AS end_date
),
picked AS (
    SELECT p.symbol,
           p.trade_date,
           p.close,
           ROW_NUMBER() OVER (PARTITION BY p.symbol ORDER BY p.trade_date ASC)  AS rn_first,
           ROW_NUMBER() OVER (PARTITION BY p.symbol ORDER BY p.trade_date DESC) AS rn_last,
           COUNT(*)     OVER (PARTITION BY p.symbol)                            AS trading_days
    FROM prices AS p
    JOIN bounds AS b
      ON p.trade_date BETWEEN b.start_date AND b.end_date
    WHERE p.adjust = 'qfq'
)
SELECT k.symbol,
       c.name,
       k.trade_date AS first_date,
       k.close      AS first_close,
       l.trade_date AS last_date,
       l.close      AS last_close,
       k.trading_days,
       (l.close / k.close - 1) * 100.0 AS return_pct
FROM picked AS k
JOIN picked AS l
  ON l.symbol = k.symbol
 AND l.rn_last = 1
JOIN companies AS c
  ON c.symbol = k.symbol
WHERE k.rn_first = 1
ORDER BY k.symbol;

-- name: latest_close_by_adjust
-- desc: 各复权口径最新收盘价对照（qfq 最新价应等于不复权最新价，可核对复权基准）
WITH latest AS (
    SELECT symbol,
           adjust,
           MAX(trade_date) AS max_date
    FROM prices
    GROUP BY symbol, adjust
)
SELECT p.symbol,
       p.adjust,
       p.trade_date,
       p.close
FROM prices AS p
JOIN latest AS l
  ON l.symbol = p.symbol
 AND l.adjust = p.adjust
 AND p.trade_date = l.max_date
ORDER BY p.symbol, p.adjust;

-- name: data_coverage
-- desc: 数据覆盖情况（每只股票每个复权口径的行数、起止日期、去重日期数、快照批次）
SELECT symbol,
       adjust,
       COUNT(*)                   AS row_count,
       MIN(trade_date)            AS first_date,
       MAX(trade_date)            AS last_date,
       COUNT(DISTINCT trade_date) AS distinct_dates,
       MIN(source_batch)          AS source_batch
FROM prices
GROUP BY symbol, adjust
ORDER BY symbol, adjust;
