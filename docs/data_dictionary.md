# 数据字典：A 股行情日线

版本：1.2｜更新日期：2026-12-17｜维护：项目所有者

本文件记录 `data/raw/` 下行情原始快照的字段含义、单位、频率、来源、抓取时间与质量校验结论，
以及第 2 周加入的清洗规则、SQLite 表结构与 SQL 核对结果、第 3 周加入的财务数据（新浪三大报表 → `financials` 表）。
**原始快照保留数据源原样（列名、数值不做任何修改）；清洗与入库规则见第 7、8 节。**

## 1. 数据源与抓取参数

| 项目 | 内容 |
|---|---|
| 标的 | 贵州茅台 `600519.SH`（批次 `20261217T150614`）**与** 同行五粮液 `000858.SZ`（批次 `20261217T152008`） |
| 数据源 | AkShare `1.17.94` → 新浪财经 A 股历史行情接口 `ak.stock_zh_a_daily` |
| 请求区间 | `20211217` ~ `20261217`（约 5 年，闭区间） |
| 实际区间 | 2021-12-17 ~ 2026-12-16（两只股票各 1211 个交易日） |
| 频率 | 日线（每个交易日 1 条） |
| 复权口径 | 每只股票抓两份快照：`none`（不复权）与 `qfq`（前复权）；`hfq`（后复权）脚本支持但本次未抓 |
| 抓取时间 | 600519：`2026-12-17T15:06:17+08:00`（none）/ `15:06:18`（qfq）；000858：`2026-12-17T15:20:11+08:00`（none）/ `15:20:12`（qfq），均见各自 meta.json |
| 批次号 | `20261217T150614`（600519）、`20261217T152008`（000858）；同一标的同批次 none/qfq 共用 |
| 文件编码 | `utf-8-sig`（带 BOM，Excel 直接打开中文/表头不乱码） |
| 存储位置 | `data/raw/<代码>/<代码>_<复权>_<批次>.csv` + 同名 `.meta.json`（**不入 Git**） |
| 校验报告 | `reports/validation/<代码>_<复权>_<批次>.validation.md/.json`（入 Git，作质量留痕） |

### 为什么不用原计划的 yfinance / 东财接口

| 候选 | 实测结果（2026-12-17） | 结论 |
|---|---|---|
| `yfinance` | Yahoo 直接返回 `429 Too Many Requests`（`curl_cffi` 扩展被本机策略拦截后持续限流） | 不用 |
| AkShare `stock_zh_a_hist`（东方财富） | 第 1 次请求成功（1212 行，含当日 12-17 日线）；随后同一出口对 `push2his.eastmoney.com` 连续断连（`ProxyError`），重试 3 次失败 | 不作主路径，保留为备选 |
| AkShare `stock_zh_a_daily`（新浪） | 不复权 0.5 s、前复权 4.6 s，各 1211 行；重试后可重复 | **采用** |

> 两接口差异：东财成交量单位为「手」、换手率为百分数（%）、列名为中文；新浪成交量单位为「股」、换手率为小数、列名为英文。
> 已抽验 2021-12-17 同一天：开/收/高/低价与成交额一致；新浪成交量 4,840,318 股 ÷ 100 = 48,403.18 手 ≈ 东财 48,403 手，换手率 0.003853（新浪小数）= 0.3853% ≈ 东财 0.39%（四舍五入）。单位差异已在本字典登记。

### 为什么锁定 AkShare 1.17.94

AkShare `1.17.95` 起在依赖中引入 `curl_cffi`，其 `curl_cffi/_wrapper.pyd` 被本机 Windows 应用程序控制策略拦截，导致 `import akshare` 直接失败：

```text
ImportError: DLL load failed while importing _wrapper: 应用程序控制策略已阻止此文件。
```

`1.17.94`（2025-12-12）是最后一个不依赖 `curl_cffi` 的版本，已在 `requirements.txt` 锁定。**不尝试绕过系统策略。**

## 2. 字段定义（原始快照列名）

| 列名 | 中文名 | 含义 | 存储类型 | 单位 | 频率 | 来源 | 备注 |
|---|---|---|---|---|---|---|---|
| `date` | 交易日期 | 该行对应的交易日 | 字符串 `YYYY-MM-DD` | — | 日 | 新浪 | 无重复、无缺失（见校验） |
| `open` | 开盘价 | 当日集合竞价形成的开盘价 | float64 | 元/股 | 日 | 新浪 | 前复权快照中为复权后价格 |
| `high` | 最高价 | 当日最高成交价 | float64 | 元/股 | 日 | 新浪 | 同上 |
| `low` | 最低价 | 当日最低成交价 | float64 | 元/股 | 日 | 新浪 | 同上 |
| `close` | 收盘价 | 当日收盘价 | float64 | 元/股 | 日 | 新浪 | 同上；计算收益率须用 `qfq` 快照 |
| `volume` | 成交量 | 当日成交股数 | float64 | **股** | 日 | 新浪 | 东财同字段单位为「手」（1 手 = 100 股），**不可与东财数据混用** |
| `amount` | 成交额 | 当日成交金额 | float64 | 元 | 日 | 新浪 | 与东财抽验一致 |
| `outstanding_share` | 流通股本 | 截至该日的流通 A 股股本 | float64 | 股 | 日（阶梯变化） | 新浪 | **流通**股本，非总股本；只宜用于流通市值/换手率交叉核对 |
| `turnover` | 换手率 | 当日成交量 / 流通股本 | float64 | **小数**（0.003853 = 0.3853%） | 日 | 新浪 | 东财同字段为百分数（%），**单位不同** |

### 复权口径说明

| 口径 | 代码值 | 定义 | 用途 | 注意事项 |
|---|---|---|---|---|
| 不复权 | `none` | 交易所原始成交价格，除权除息日价格会自然跳空 | 审计基准、展示"盘面价"、与行情软件核对 | 直接用其计算跨分红日的收益率会失真（茅台分红比例高，缺口明显） |
| 前复权 | `qfq` | 以**最新一根 K 线**为基准，把历史价格向下调整，使最新价等于不复权价 | 第 4 周收益率、波动率、回撤、回测 | 每次分红送转后**历史全序列会重算**——快照必须带批次时间戳，不同批次不可混用；复权价 × 股本 ≠ 真实市值 |
| 后复权 | `hfq` | 以最早一根 K 线为基准向后累乘调整 | 需要长期单调价格序列时 | 本次未抓取，可运行脚本加 `--adjust hfq` 补抓 |

> 复权因子未单独落盘。可用同一批次 `none` 与 `qfq` 的 `close` 之比反推每段复权比例；如需严格复权因子请后续用 `hfq` 快照。

### meta.json 字段

每个 CSV 旁都有一个同名 `*.meta.json`，字段如下：

| 字段 | 含义 |
|---|---|
| `file_schema_version` | 元数据格式版本（当前 `1.0`） |
| `symbol` / `exchange` | 6 位代码 / 交易所（`SH` / `SZ`） |
| `adjust` / `adjust_label` | 复权口径代码（`none`/`qfq`/`hfq`）与中文名 |
| `source` / `source_version` | 数据源库名（`akshare`）与版本号 |
| `interface` | 调用的接口函数名（`stock_zh_a_daily`） |
| `frequency` | 数据频率（`1d`） |
| `start_date_requested` / `end_date_requested` | 脚本请求的起止日期（`YYYYMMDD`） |
| `fetched_at` | 抓取时间（ISO 8601，UTC+8） |
| `attempts` | 实际尝试次数（含重试；`1` 表示一次成功） |
| `csv_file` / `encoding` | 对应 CSV 文件名与编码 |
| `row_count` | 行数 |
| `actual_first_date` / `actual_last_date` | 数据中实际最早/最晚交易日 |
| `columns` / `dtypes` | 列名列表与 pandas dtype 快照 |
| `sha256` | 对应 CSV 文件字节的 SHA-256，用于校验快照未被改动 |
| `notes` | 备注 |

## 3. 如何重新抓取

在项目根目录（PowerShell）：

```powershell
# 默认：600519、近 5 年、不复权+前复权
.\.venv\Scripts\python.exe scripts\fetch_market_data.py --symbol 600519 --years 5

# 指定区间与单一复权口径
.\.venv\Scripts\python.exe scripts\fetch_market_data.py --symbol 600519 --start 20211217 --end 20261217 --adjust qfq

# 补抓后复权
.\.venv\Scripts\python.exe scripts\fetch_market_data.py --symbol 600519 --years 5 --adjust hfq

# 同行五粮液（第 5 周用；脚本已参数化）
.\.venv\Scripts\python.exe scripts\fetch_market_data.py --symbol 000858.SZ --years 5
```

每次运行都会生成**新批次**（新时间戳）的快照与校验报告，不覆盖旧批次；退出码 `0`=通过（可含 warning）、`1`=校验发现 error、`2`=取数/参数失败。

### 指数快照（第 4 周，基准对比用）

```powershell
# 沪深300（默认）；也支持 000001/sh000001 等 INDEX_CATALOG 内指数
.\.venv\Scripts\python.exe scripts\fetch_index_data.py --symbol 000300
```

- 接口：新浪 `ak.stock_zh_index_daily`（全历史，2002 年起；脚本支持 `--start/--end` 过滤）；
- 落盘：`data/raw/index/<代码>/<代码>_<批次>.csv` + `.meta.json`（同款 sha256/来源/抓取时间约定）；
- 字段：`date, open, high, low, close, volume`（**无** amount/turnover/outstanding_share）；日期 `YYYY-MM-DD`，收盘价为**价格指数点位**（不含分红、无需复权）；
- **不进 SQLite**（消费方只有 `scripts/report_market_metrics.py`）；覆盖防缩水规则与行情快照一致；
- 指数代码与个股重叠（如 000001 既是上证指数也是平安银行），取数走独立入口 `normalize_index_symbol`，勿用个股 `normalize_symbol`。

## 4. 数据质量校验

校验层 `src/data/validation.py` **只读**：只报告、不修数据、不填补、不删行。每条规则给出级别、命中条数、样本。

| 规则 `code` | 级别 | 检查内容 |
|---|---|---|
| `empty_frame` | error | 数据为 0 行 |
| `missing_column` | error | 缺少必需列 `date/open/high/low/close/volume` |
| `unexpected_column` | info | 出现未登记的列 |
| `invalid_date` | error | 日期无法解析 |
| `non_numeric` | error | 数值列出现非数字（如 "停牌"） |
| `missing_value` | error | 必需列存在缺失（NaN/空串），**不填补** |
| `duplicate_date` / `duplicate_row` | error | 同一交易日多行 / 完全重复行 |
| `date_not_sorted` | error | 日期非升序 |
| `weekend_date` | error | 行落在周六/周日 |
| `non_positive_price` | error | 开/高/低/收 ≤ 0 |
| `ohlc_high_violation` / `ohlc_low_violation` | error | `high < max(open,close,low)` 或 `low > min(open,close,high)` |
| `negative_volume` / `negative_amount` | error | 成交量 / 成交额为负 |
| `zero_volume` | warning | 成交量为 0（可能停牌，仅提示不删除） |
| `missing_trading_days` | error | **有交易日历时**：相邻两行之间存在"日历上是交易日"的日期 → 真实缺失 |
| `non_trading_day` | error | **有交易日历时**：数据行落在日历的非交易日（如法定节假日） |
| `start_delayed` | warning | **有日历时**：请求起始日到实际起始日之间还有 N 个交易日无数据（可能上市较晚/停牌） |
| `end_truncated` | warning | **有日历时**：请求结束日前还有 N 个交易日不在数据里（可能当日行情未发布/源延迟） |
| `calendar_range_insufficient` | info | 有数据行超出交易日历覆盖范围，未做日历判定 |
| `long_calendar_gap` | warning | **无交易日历时的退化规则**：相邻行自然日间隔 > 10 天（仅提示，可能为长假/停牌/缺数据） |

交易日历来源：`akshare.tool_trade_date_hist_sina`（1990-12-19 ~ 2026-12-31，8797 个交易日）。日历接口失败时校验自动退回自然日间隔启发式，不阻断主流程。

### 本次校验结论

**贵州茅台 600519（批次 `20261217T150614`，none/qfq 结果相同）**

- 记录行数：**1211**；实际区间 **2021-12-17 ~ 2026-12-16**；`distinct_dates = 1211`（无重复日期）
- **error = 0**，warning = 1，info = 0 → 结论：**通过（存在 warning 级提示）**
- 唯一 warning `end_truncated` ×1：请求结束日 2026-12-17 是交易日，但新浪在 15:06 时尚未发布当日日线（实际最新 2026-12-16）。属数据源发布延迟，**不是代码错误，也不补 0**；如需 12-17 当日数据，需次日重跑或改用东财接口（限流风险自担）
- 关键统计（`qfq` 快照）：`close` 最小 1168.63、最大 1896.41、首 1772.48、末 1514.02 元；`volume` 最小 1,032,104、最大 19,470,947、均值 3,321,973.33 股；周末行 0；节假日休市缺口 33 处（已由交易日历确认为非交易日，非缺失）
- 快照 SHA-256：`none` = `ce9ed3dcc770be11677aed7a282717c77a0dd541f28996dce6724d5d800bf4cf`；`qfq` = `f3743d51798a4891cd76b9355ddf65500371076c5d27a552712e8a216dc5940b`

**同行五粮液 000858（批次 `20261217T152008`，none/qfq 结果相同）**

- 记录行数：**1211**；实际区间 **2021-12-17 ~ 2026-12-16**；无重复日期
- **error = 0**，warning = 1（同样为 `end_truncated`：12-17 当日未发布），节假日缺口 33 处（均为休市）
- 关键统计（`qfq` 快照）：`close` 最小 68.51、最大 202.60 元
- 快照 SHA-256：`none` = `59b43a82e312195571721a94a3a3fa3a29f86cfb6ed1041cf9320a4f7c5d2cef`；`qfq` = `7be62377ccce5d399fe3d59659ebd7f70001112cd9f2d93a67a982059fb8eb99`

## 5. 已知限制与使用注意

1. **时效**：新浪日线在收盘后一段时间才更新当日 K 线（本次 15:06 抓取最新只到 12-16）；T 日盘中/当日收盘后的即时数据不能依赖该接口。
2. **前复权会重算**：`qfq` 历史价格随分红变化，跨批次不可拼接；收益率计算统一在同一批次内取数。
3. **单位陷阱**：`volume` 单位是「股」而非「手」；`turnover` 是小数而非百分数；`outstanding_share` 是流通股本而非总股本。与东财或别的数据源交叉时先统一单位。
4. **数据许可**：行情数据版权归数据提供方（新浪财经/交易所），本项目仅本地学习研究用；原始 CSV 已被 `.gitignore` 排除，不随仓库公开转载，仓库内只保留汇总统计与校验报告。
5. **覆盖范围**：行情覆盖贵州茅台 600519 与五粮液 000858 两只 A 股（各 5 年、none/qfq 两种口径）；`financials` 表已建但为空，待第 3 周接入财报。
6. **北交所**：当前新浪适配器不支持 `BJ` 代码（会明确报错），本项目标的不涉及。
7. **幸存者偏差**：仅覆盖当前仍上市的公司，第 5 周报告需提示该限制。

## 6. 变更记录

| 日期 | 版本 | 变更 |
|---|---|---|
| 2026-12-17 | 1.0 | 初版：确定新浪 `stock_zh_a_daily` 为行情主路径，登记 9 个原始字段、复权口径、meta 字段、校验规则与本次质量结论 |
| 2026-12-17 | 1.1 | 补入五粮液 000858 快照与校验结论；新增第 7 节：清洗规则、processed 文件规范、SQLite 表结构、可重复初始化与 11 条 SQL 核对结果 |
| 2026-12-17 | 1.2 | 新增第 8 节：财务数据（新浪三大报表快照、字段映射、annual/quarter=单季/ttm 口径、清洗闸门与入库）；`financials` 表增加 `source_batch` 列并填充 138 行；指标口径另见 `docs/metric_definitions.md` |
| 2026-12-17 | 1.3 | 审计修复：① 快照选择增加覆盖防缩水（最新批次行数变少/跨度变窄默认报错，`--allow-shrink` 显式放行）；② `schema.sql` 新增 5 个口径只读视图（`v_prices_*` / `v_financials_*`）防 ad-hoc SQL 混口径 |
| 2026-12-18 | 1.4 | 第 4 周：新增指数快照约定（`data/raw/index/<代码>/`，新浪 `stock_zh_index_daily`，价格指数不含分红、无需复权、**不进 SQLite**）；市场指标口径见 `docs/market_metric_definitions.md` |
| 2026-12-18 | 1.5 | 第 5 周：可比公司扩至 5 家（+泸州老窖/山西汾酒/洋河股份）；`financials` 增加 `r_and_d_expense` 列（映射利润表「研发费用」，单季/TTM 同流量换算）；同行对比见 `reports/peer_comparison/peer_comparison.md` |

## 7. 清洗与入库（第 2 周）

### 7.1 清洗规则（`src/data/cleaning.py`，`clean_prices`）

清洗层只做**确定性转换**，不造数据：同一份 raw 输入两次清洗，结果 DataFrame 与 CSV 字节完全一致。

| 步骤 | 规则 | 违约处理 |
|---|---|---|
| 列名 | 新浪英文列原样；东财中文列按 `validation.COLUMN_MAP` 映射 | — |
| 日期 | 统一 `YYYY-MM-DD` 文本（`trade_date`） | 无法解析 → `CleaningError` |
| 股票代码 | 统一 6 位纯数字（`symbol`），由 `normalize_symbol` 校验 | 非法代码 → `ValueError` |
| 价格 | `open/high/low/close` → float64，必须 > 0 | 缺失 / 非数字 / ≤ 0 → 报错 |
| 成交量 | `volume` → Int64（单位：股），非负 | 缺失 / 非数字 / 负值 / 非整数（容差 1e-3，见下）→ 报错 |
| 可选列 | `amount`(float, 元)、`outstanding_share`(Int64, 股)、`turnover`(float, 小数)；缺失保留为 NULL | 非数字 / 负值 → 报错；**不填补** |
| 复权/批次 | 写入 `adjust`、`source_batch` 两列 | — |
| 去重 | 完全相同的行删除，条数记入 `duplicates_removed` 摘要 | 同一交易日出现**不同数值**多行 → 报错交人工核查，不自动取舍 |
| 排序 | 按 `trade_date` 升序，index 重置 | — |

> **浮点表示误差**：新浪 `outstanding_share` 以 float 存储，实测出现 `3881445239.9999995`（应为 3,881,445,240 股）。
> 整数校验对「非整数」判定带 `1e-3` 容差，超过容差才算真非整数（如 100.5）。四舍五入后存为 Int64。

**processed 输出**：`data/processed/<代码>/<代码>_<复权>_clean_<批次>.csv`（`utf-8-sig`，**不入 Git**），列顺序固定：
`symbol, trade_date, adjust, open, high, low, close, volume, amount, outstanding_share, turnover, source_batch`。
读取 raw 前先由 `find_latest_snapshots` 取每只股票每个口径**最新**的快照并校验 **sha256**，不一致直接报错。
**覆盖防缩水**：最新批次相对任一旧批次行数变少或日期跨度变窄时默认报错（防误用短窗口重抓覆盖长历史），
确认要使用缩水批次时显式传 `--allow-shrink`（`build_database.py`）放行并打警告。

### 7.2 SQLite 表结构（`database/schema.sql`，`database/equity.db` 不入 Git）

| 表 | 主键 | 字段与约束 | 用途 |
|---|---|---|---|
| `companies` | `symbol` | `exchange`(SH/SZ/BJ)、`name`、`role`(research/peer/other)、`currency`、`updated_at`；symbol 必须 6 位数字 | 公司主数据：600519 贵州茅台 research、000858 五粮液 peer |
| `prices` | `(symbol, trade_date, adjust)` | `open/high/low/close`(>0)、`volume`(≥0, 股)、`amount`(元)、`outstanding_share`(股)、`turnover`(小数)、`source_batch`；外键 → `companies`；索引 `(symbol, adjust, trade_date)` | 行情长表：**不复权与前复权各占一行**，用 `adjust` 区分 |
| `financials` | `(symbol, report_period, period_type, statement_scope)` | `period_type`(annual/quarter=单季/ttm)、`statement_scope`(consolidated/parent)、`currency`/`unit`(默认 CNY/yuan)、`revenue/gross_profit/net_profit/net_profit_attributable/total_assets/total_liabilities/total_equity/equity_attributable/operating_cash_flow/r_and_d_expense`、`source/source_version/fetched_at/source_batch` | 财务宽表，金额统一「元」；第 5 周起 5 家公司 345 行（每股 69，见第 8 节） |
| `trade_calendar` | `cal_date` | `is_open`(0/1) | 交易日历（8797 个交易日，1990-12-19 ~ 2026-12-31）；支撑缺失交易日检测、第 4 周年化因子 |
| `schema_meta` | `key` | `value` | 构建元数据：`schema_version`、`built_at`、`snapshot_batches`、`prices_rows`、`calendar_days` 等 |

**口径只读视图**（`schema.sql` 同时创建，防止 ad-hoc SQL 混口径）：
同一交易日 `prices` 有 `none`/`qfq` 两行（价格不同），同一报告期 `financials` 有
`annual`/`quarter`（单季）/`ttm` 三行（含义不同），裸查基表不带口径过滤会静默混口径。
下游查询优先走视图；裸查基表必须显式 `WHERE adjust` / `WHERE period_type`（测试里有 lint 强制）。

| 视图 | 过滤条件 |
|---|---|
| `v_prices_none` / `v_prices_qfq` | `prices.adjust = 'none'` / `'qfq'` |
| `v_financials_annual` / `v_financials_quarter` / `v_financials_ttm` | `financials.period_type = 'annual'` / `'quarter'` / `'ttm'` |

**一键重建**：`python scripts/build_database.py --reset`（清洗 raw → 写 processed CSV → `DROP+CREATE` 建表 → 加载 → 打印摘要）；
`--no-reset` 保留其他数据、按标的删除旧行情后重载。交易日历优先在线取新浪，失败退回缓存 `data/processed/trade_calendar.csv`。

**本次构建结果**（2026-12-17，连续两次 `--reset` 行数与内容摘要完全一致，验证可重复初始化）：

- `companies=2`，`prices=4844`（2 只 × 2 口径 × 1211 行；去重 0），`financials=0`（第 2 周建表时为空表；第 3 周已填充 138 行，见第 8 节），`trade_calendar=8797`
- 每只股票每口径：1211 行，2021-12-17 ~ 2026-12-16，`distinct_dates=1211`
- 快照批次：`600519 → 20261217T150614`，`000858 → 20261217T152008`（写入 `prices.source_batch` 与 `schema_meta`）

### 7.3 11 条练习 SQL 与 pandas 核对（`database/queries/week2_practice.sql`）

| # | 查询名 | 内容 | 关键口径 |
|---|---|---|---|
| 1 | `latest_30_trading_days` | 每只股票最近 30 个交易日 | `qfq`；`ROW_NUMBER()` 按各股最新交易日回数 |
| 2 | `monthly_avg_close` | 月均价（均值/最小/最大/交易日数） | `qfq` |
| 3 | `monthly_volume` | 月成交量、月成交额 | `none`（量额不随复权变） |
| 4 | `period_high_low` | 区间高低价（2025 年度） | `qfq` |
| 5 | `yearly_summary` | 年度汇总（交易日数、年均收盘、年度高低、年量额） | `qfq` |
| 6 | `missing_field_records` | 缺失记录：任一字段 NULL 的行 | 预期 0 行 |
| 7 | `missing_trading_days` | 缺失交易日：日历是交易日但无行情 | 预期 0 行 |
| 8 | `duplicate_records` | 重复记录：同 (symbol, trade_date, adjust) 多行 | 预期 0 行（主键已保证） |
| 9 | `two_company_period_return` | 两家公司 2025 年区间收益 | `qfq`，`(末/初-1)×100` |
| 10 | `latest_close_by_adjust` | 各复权口径最新收盘价对照 | `qfq` 最新价应 == `none` 最新价 |
| 11 | `data_coverage` | 覆盖情况：行数、起止日期、去重日期数、批次 | 审计用 |

**核对方式**：`scripts/verify_sql.py` 逐条执行 SQL，并用 pandas **独立实现**同口径计算，按主键对齐逐列比较（rtol=1e-6, atol=1e-6），
输出报告 `reports/sql_checks/week2_sql_checks.md`（入 Git）。**结果：11 / 11 一致**（含 3 条预期 0 行的质量检查）。

本次样例结果（2025 年度，qfq）：

| 股票 | 首个交易日 | 首日收盘 | 末日收盘 | 交易日数 | 区间收益 |
|---|---|---|---|---|---|
| 五粮液 000858 | 2025-01-02 | 123.61 | 102.37 | 243 | **-17.1831%** |
| 贵州茅台 600519 | 2025-01-02 | 1401.79 | 1345.34 | 243 | **-4.0270%** |

最新收盘价（2026-12-16）：000858 为 76.60 元、600519 为 1514.02 元，`none` 与 `qfq` 一致（验证前复权以最新价为基准）。

## 8. 财务数据（第 3 周）

### 8.1 数据源与原始快照

| 项目 | 内容 |
|---|---|
| 数据源 | AkShare `1.17.94` → 新浪财经三大报表 `ak.stock_financial_report_sina`（`stock="sh600519"` / `"sz000858"`，`symbol="利润表"/"资产负债表"/"现金流量表"`） |
| 覆盖标的 | 贵州茅台 `600519`、五粮液 `000858` |
| 批次号 | `20261217T153959`（两只股票三张表同一批次） |
| 抓取时间 | 600519：`2026-12-17T15:40:02+08:00`；000858：`2026-12-17T15:40:06+08:00` |
| 数据形态 | **累计报告期值**（Q1 / 半年 / 前三季 / 全年），金额单位「元」，报告期倒序 |
| 报表范围 | 原始 `类型` 列全部为「合并期末」→ `statement_scope = 'consolidated'`；**新浪接口不提供母公司报表** |
| 存储位置 | `data/raw/financials/<代码>/<代码>_<income|balance|cashflow>_<批次>.csv` + `.meta.json`（sha256、来源、接口、抓取时间、行数、dtypes），`utf-8-sig`，**不入 Git** |

原始快照行数（全历史）：

| 代码 | 利润表 income | 资产负债表 balance | 现金流量表 cashflow |
|---|---|---|---|
| 600519 | 104 行（1998-12-31 ~ 2026-09-30） | 104 行（同区间） | 100 行（2000-12-31 ~ 2026-09-30） |
| 000858 | 112 行（1995-12-31 ~ 2026-09-30） | 112 行（同区间） | 104 行（1998-12-31 ~ 2026-09-30） |

### 8.2 字段映射（原始报表列 → `financials` 列）

| `financials` 列 | 原始报表列 | 说明 |
|---|---|---|
| `revenue` | 利润表「营业收入」 | **不是**「营业总收入」（后者含财务公司利息收入等；茅台 2025 年 1720.54 亿 vs 1688.38 亿） |
| `gross_profit` | 利润表「营业收入」−「营业成本」 | **派生字段**；营业成本缺失则为空 |
| `net_profit` | 利润表「净利润」 | 合并口径，含少数股东损益 |
| `net_profit_attributable` | 利润表「归属于母公司所有者的净利润」 | 归母口径 |
| `r_and_d_expense` | 利润表「研发费用」 | 第 5 周新增；历史早期未单独披露的期间为空，不填补；研发费用率在报告层计算（÷ 营业收入） |
| `total_assets` | 资产负债表「资产总计」 | 期末时点 |
| `total_liabilities` | 资产负债表「负债合计」 | 期末时点 |
| `total_equity` | 资产负债表「所有者权益(或股东权益)合计」 | 期末时点 |
| `equity_attributable` | 资产负债表「归属于母公司股东权益合计」 | 期末时点 |
| `operating_cash_flow` | 现金流量表「经营活动产生的现金流量净额」 | 原始为累计值，单季/TTM 由清洗层换算 |
| `source` / `source_version` / `fetched_at` / `source_batch` | meta.json | `akshare` / `1.17.94` / 抓取时间 / 批次号 |

### 8.3 清洗规则与期间口径（`src/data/financials_cleaning.py`）

- **校验**：报告日 `YYYYMMDD` → `YYYY-MM-DD` 且必须是季末（03-31/06-30/09-30/12-31）；同一报表报告日不得重复；金额列必须是数字（空值保留为空）；`类型` 必须全部包含「合并」；**资产负债表在输出区间内必须配平**：|资产总计 −（负债合计 + 所有者权益合计）| ≤ max(1 元, 资产总计×1e-6)，否则抛 `FinancialsCleaningError`。
- **期间口径**（`financials.period_type`）：
  - `annual`：年报**累计值**（报告期 12-31），直接取原始报表值；
  - `quarter`：**单季度**。流量指标（营收、毛利、净利润、归母净利润、经营现金流）按累计差分：Q1 = Q1 累计；Q2 = 半年 − Q1；Q3 = 前三季 − 半年；Q4 = 全年 − 前三季；存量指标（资产/负债/权益）取季末时点值；
  - `ttm`：**滚动 4 个季度**。流量 = 本季累计 + 上年年报 − 上年同季累计（例：2026-09-30 TTM = 2026 前三季 + 2025 全年 − 2025 前三季）；存量取期末时点值；
  - 前序数据缺失 → 派生值留空（NaN），**不填补**；单季指标不年化（指标层面）。
- **输出**：`data/processed/<代码>/<代码>_financials_clean_<批次>.csv`（`utf-8-sig`，19 列），默认 `start_date = 2019-01-01`（更早的原始数据仍参与 2019 年 TTM 的计算，但不输出）。每只股票 **69 行 = annual 7（2019–2025）+ quarter 31（2019Q1–2026Q3）+ ttm 31**；两只共 **138 行**。
- **质量闸门记录**：输出区间内 600519 最大配平差 0.00006 元、000858 最大配平差 0.00003 元（浮点舍入，属正常）；输出区间之前 600519 有 1 期不平（2001-06-30，差额约 1042 万元，历史旧数据，仅计数 `pre_start_imbalance_periods=1`，不阻断建库）；000858 区间前无不平。
- **入库**：`scripts/build_database.py --reset` 一并重建 `financials`（`financials` 新增 `source_batch` 列记录批次）；`schema_meta` 新增 `financials_rows`、`financials_batches`、`financials_start`。

### 8.4 与行情数据的口径差异（使用注意）

- `prices` 是**交易日频率、复权价（元/股）**；`financials` 是**报告期频率、报表原值（元，未复权、未年化）**，两者不能直接按日期等值 join。
- `financials` 只有报告期末 `report_period`，**没有公告日期**：用于回测/事件研究时不能把报告期末当作信息可得日（前视偏差），必须滞后对齐。
- 财务指标（毛利率、净利率、ROE、资产负债率、总资产周转率、营收同比、净利润同比、经营现金流净额、经营现金流/净利润）的公式、单位、限制、边界规则见 [docs/metric_definitions.md](metric_definitions.md)；真实数据计算结果见 `reports/financial_metrics/financial_metrics.md`。
