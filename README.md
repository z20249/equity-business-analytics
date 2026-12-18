# Equity & Business Analytics Workbench

上市公司经营分析与量化研究平台。输入一家上市公司代码，完成行情与财务数据的导入、清洗、存储、财务指标计算、同行比较、市场风险分析、基础历史回测，并通过 Streamlit 展示结果。

> **项目性质**：这是数据分析和经营研究项目，用于 MBA 学习和求职作品集。
> **不是**专业量化交易系统。第一版不连接真实证券账户、不接实盘接口、不做高频交易、不承诺任何策略收益。回测仅用于学习。
>
> **维护约定（新任务前必读）**：每次开始新任务前，先完整阅读本文件 [任务记录](#任务记录) 一节与 [docs/data_dictionary.md](docs/data_dictionary.md)，沿用已确认的口径、决策与限制；任务完成后按「任务记录」里的模板追加一条记录并提交 Git。

## 研究标的

| 角色 | 公司 | 代码 |
|---|---|---|
| 研究公司 | 贵州茅台 | 600519.SH（yfinance 写法 600519.SS） |
| 同行公司 | 五粮液 | 000858.SZ |

选择 A 股标的意味着数据方案与原计划不同，详见下方「数据源决策」。

## 数据源决策

原计划是「先用 yfinance 跑通一家海外上市公司，再增加 AkShare 作为 A 股适配器」。实际选择 A 股标的后，经第 1 周实测（2026-12-17）调整为：

| 需求 | 数据源 | 状态 |
|---|---|---|
| 行情日线（不复权/前复权/后复权） | AkShare `stock_zh_a_daily`（新浪财经） | **采用**，已抓取贵州茅台 5 年日线并校验通过 |
| 交易日历 | AkShare `tool_trade_date_hist_sina` | **采用**，用于区分"长假缺口"与"真实缺失" |
| 行情（备选） | AkShare `stock_zh_a_hist`（东方财富） | 本机出口请求一次后持续被限流断连，暂不作主路径 |
| yfinance | — | Yahoo 持续 `429`，不用 |
| 财务数据 | AkShare `stock_financial_report_sina`（新浪财经三大报表） | **采用**（第 3 周），合并报表、累计值、单位元 |

| 排除项 | 原因 |
|---|---|
| yfinance | `curl_cffi` 扩展被系统策略拦截后持续限流，返回 `YFRateLimitError` / HTTP 429 |
| 东财 `stock_zh_a_hist` | 首次可成功，后续请求被远端断连（`ProxyError`），无法支撑"脚本可重复运行" |

原始数据一律保留带时间戳的快照，记录来源、接口、抓取时间、sha256，不静默填充缺失值。字段口径见 [docs/data_dictionary.md](docs/data_dictionary.md)。

## 技术栈

| 环节 | 工具 |
|---|---|
| 开发 | Windows + VS Code |
| 版本管理 | Git + GitHub |
| 数据处理 | Python 3.12、pandas、NumPy |
| 数据库 | SQLite（标准库 sqlite3 + pandas.read_sql；SQLAlchemy 2.0 已装，暂未使用） |
| 行情数据 | AkShare 1.17.94（新浪日线 + 交易日历）；yfinance 仅保留依赖不启用 |
| 可视化 | Plotly |
| Web | Streamlit |
| 测试 | pytest |

## 环境搭建

需要 Python 3.12（本项目用 3.12.14）和 Git。

```powershell
# 1. 创建并激活虚拟环境
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. 安装依赖
python -m pip install --upgrade pip
pip install -r requirements.txt
```

若 `py -3.12` 不可用，直接指定解释器路径：

```powershell
C:\Users\<用户名>\AppData\Roaming\uv\python\cpython-3.12.14-windows-x86_64-none\python.exe -m venv .venv
```

### 验证安装

```powershell
python -c "import pandas, numpy, streamlit, plotly, yfinance, sqlalchemy, pytest; print('OK')"
streamlit hello
```

`streamlit hello` 应在浏览器打开 Streamlit 示例应用。

## 已知环境问题

> **安全原则**：本机启用了 Windows 应用程序控制策略（AppLocker / WDAC），会拦截部分第三方 `.pyd` 动态库。
> **不要尝试绕过**——不修改系统策略、不加白名单、不关闭防护。遇到被拦的组件，一律换等效方案或换版本。

### 被拦截的组件与影响

扫描虚拟环境内 116 个 `.pyd`，其中 12 个被系统策略拦截。实际影响如下：

| 组件 | 影响 | 处理 |
|---|---|---|
| `sqlalchemy/sql/_cache_key_cy.pyd`（2.1.x） | **致命**，SQLAlchemy 无法导入 | 锁定 `SQLAlchemy==2.0.59`（该版本无此扩展） |
| `curl_cffi/_wrapper.pyd` | **重要**，yfinance 退化为普通 requests，Yahoo 频繁限流 | 见下方「yfinance 限流」 |
| `pyarrow` 的 7 个可选模块（`_acero`/`_csv`/`_flight`/`_gcsfs`/`_parquet_encryption`/`_s3fs`/`_substrait`） | **无影响**，核心与 parquet 读写正常 | 无需处理 |
| `pandas/_libs/sas.pyd`、`lxml/sax.pyd` | **无影响**，本项目用不到 | 无需处理 |

### SQLAlchemy 版本锁定

SQLAlchemy 2.1.x 的 C 扩展 `_cache_key_cy.pyd` 被拦截，报错：

```text
ImportError: DLL load failed while importing _cache_key_cy: 应用程序控制策略已阻止此文件
```

SQLAlchemy 2.1 已移除 `DISABLE_SQLALCHEMY_CEXT` 开关，且无纯 Python 回退路径（同目录的 `_cache_key_cy.py` 是 Cython 源码，不是可用的纯 Python 实现）。
**解决方案**：锁定 `SQLAlchemy==2.0.59`，该版本不含此扩展，已验证 SQLite 读写正常。

### 版本锁定一览

| 包 | 锁定版本 | 原因 |
|---|---|---|
| `SQLAlchemy` | `2.0.59` | 2.1.x 的 `sqlalchemy/sql/_cache_key_cy.pyd` 被拦截，无法导入 |
| `akshare` | `1.17.94` | `1.17.95` 起依赖 `curl_cffi`，其 `_wrapper.pyd` 被拦截，`import akshare` 直接失败；`1.17.94` 是最后一个不依赖 `curl_cffi` 的版本 |

### yfinance 限流

`curl_cffi` 的 C 扩展被拦截后，yfinance 退化为普通 requests，Yahoo 返回：

```text
YFRateLimitError: Too Many Requests. Rate limited. Try after a while.
```

连续重试 3 次（间隔 8 秒）仍全部失败。**这不是偶发抖动，是当前配置的稳定状态。**

本项目已改用 AkShare 新浪接口（见 `docs/data_dictionary.md`），**不要**为了用 yfinance 而去解除 `curl_cffi` 的拦截。

### 东方财富接口限流

AkShare `stock_zh_a_hist`（东方财富 `push2his.eastmoney.com`）在本机代理出口下正常请求 **1 次后即被断连**（`ProxyError: Remote end disconnected`），重试 3 次仍失败，故不作主路径。仅当后续需要其「含当日 K 线」特性时再评估。

### pandas 3.x

本项目使用 pandas 3.1.2。pandas 3 相对 2.x 有破坏性变更（如 Copy-on-Write 强制生效、字符串 dtype 变化），参考网上 2.x 教程时需注意差异。

## 目录结构

```text
equity-business-analytics/
├─ README.md
├─ app.py                      # 第 6 周：Streamlit 入口（数据与口径摘要）
├─ pages/                      # 第 6 周：1 公司概览 / 2 财务分析 / 3 同行对比 / 4 市场表现 / 5 策略研究（占位）
├─ requirements.txt
├─ pytest.ini
├─ .gitignore
├─ .env.example
├─ config/
│  └─ settings.py              # 路径常量 + 公司主数据（600519 research / 000858 peer）
├─ scripts/
│  ├─ fetch_market_data.py     # 第 1 周：抓行情原始快照 + 只读校验
│  ├─ fetch_financials.py      # 第 3 周：抓新浪三大报表原始快照（合并报表、累计值）
│  ├─ fetch_index_data.py      # 第 4 周：抓指数日线快照（沪深300 等，基准对比用）
│  ├─ build_database.py        # 第 2/3 周：清洗 raw → processed CSV → 重建 SQLite（prices + financials）
│  ├─ verify_sql.py            # 第 2 周：11 条 SQL vs pandas 独立实现逐条核对
│  ├─ report_financial_metrics.py  # 第 3 周：读库算 9 个财务指标 → 真实数据报告
│  ├─ report_market_metrics.py # 第 4 周：市场表现与风险报告（含 SQL 交叉核对）
│  ├─ report_peer_comparison.py # 第 5 周：可比性闸门 + 同行比较 + 经营分析报告
│  └─ report_backtest.py      # 第 7 周：双均线回测报告（样本内外 + 参数/成本敏感性）
├─ src/
│  ├─ data/
│  │  ├─ market_provider.py    # AkShare 新浪日线/交易日历适配，失败重试、不造假数据
│  │  ├─ validation.py         # 行情只读校验（含交易日历判定）
│  │  ├─ cleaning.py           # 第 2 周：行情确定性清洗（统一日期/代码/类型、去重、不填补）
│  │  ├─ financials_provider.py   # 第 3 周：新浪三大报表适配
│  │  └─ financials_cleaning.py   # 第 3 周：财报清洗（映射、累计→单季差分、TTM、配平闸门）
│  └─ analysis/
│     ├─ financial_metrics.py  # 第 3 周：9 个财务指标纯函数 + 表级 compute_financial_metrics
│     ├─ market_metrics.py     # 第 4 周：收益/波动/回撤/超额 纯函数 + 表级 compute_market_metrics
│     └─ backtest.py           # 第 7 周：双均线回测（T+1 开盘成交、乘法收益分解、绩效汇总）
│  └─ ui/                      # 第 6 周：Streamlit 支撑层
│     ├─ data.py               # 读库装载（st.cache_data，db_path 可注入）
│     ├─ filters.py            # 侧边栏公司/日期筛选（session_state 跨页）
│     └─ charts.py             # Plotly 构建（单位/来源注脚、涨红跌绿）
├─ database/
│  ├─ schema.sql               # 5 张表：companies / prices / financials / trade_calendar / schema_meta
│  ├─ db.py                    # 连接、init_db(reset)、批量加载、query_df、命名 SQL 解析
│  ├─ queries/
│  │  └─ week2_practice.sql    # 11 条练习 SQL（-- name: 分隔）
│  └─ equity.db                # 生成物，不入 Git
├─ tests/
│  ├─ test_market_provider.py / test_validation.py      # 第 1 周离线单测
│  ├─ test_cleaning.py / test_database.py / test_sql_queries.py   # 第 2 周
│  ├─ test_financials_provider.py / test_financials_cleaning.py / test_financial_metrics.py  # 第 3 周
│  ├─ test_market_metrics.py   # 第 4 周：小样本手工核对
│  ├─ test_peer_report.py      # 第 5 周：可比性闸门 + 研发费用率
│  ├─ test_ui_data.py          # 第 6 周：UI 数据装载 + 图表构建
│  ├─ test_ui_pages.py         # 第 6 周：Streamlit AppTest 页面冒烟（缺本地数据自动跳过）
│  ├─ test_backtest.py         # 第 7 周：回测手算 + 防未来函数硬断言
│  └─ test_integration_akshare.py  # 真实网络测试，默认跳过
├─ docs/
│  ├─ data_dictionary.md       # 数据字典（行情 + 清洗 + 表结构 + 财务数据 + 指数快照）
│  ├─ metric_definitions.md    # 第 3 周：财务指标公式、单位、期间、来源、限制、原因码
│  └─ market_metric_definitions.md  # 第 4 周：市场指标公式、年化因子、复权与基准口径
├─ reports/
│  ├─ validation/              # 行情校验报告（入 Git）
│  ├─ sql_checks/              # SQL vs pandas 核对报告（入 Git）
│  ├─ financial_metrics/       # 财务指标真实数据报告（入 Git）
│  ├─ market_metrics/          # 第 4 周市场表现与风险报告（入 Git）
│  ├─ peer_comparison/         # 第 5 周同行比较与经营分析报告（入 Git）
│  ├─ backtest/                # 第 7 周双均线回测报告（入 Git）
│  └─ figures/                 # 仪表盘截图（入 Git）
├─ data/                       # 不入 Git
│  ├─ raw/<代码>/              # 行情快照 CSV + meta.json
│  ├─ raw/financials/<代码>/   # 财报三大报表快照 CSV + meta.json
│  ├─ raw/index/<代码>/        # 第 4 周指数快照 CSV + meta.json（基准，不进库）
│  ├─ processed/<代码>/        # 清洗后的标准长表 CSV（行情 + 财报）+ trade_calendar.csv
│  └─ sample/                  # 公开演示数据（确认许可后才放）
└─ .venv/                      # 不提交
```

## 架构总览

```mermaid
flowchart LR
    AK["AkShare / 新浪财经<br/>（行情 · 财报 · 指数）"] --> RAW["data/raw/ 快照层<br/>CSV + meta.json + sha256<br/>（不入 Git）"]
    RAW --> CLN["src/data/cleaning.py<br/>确定性清洗 · 不填补"]
    RAW --> FCLN["src/data/financials_cleaning.py<br/>累计→单季/TTM · 配平闸门"]
    CLN --> DB[("database/equity.db<br/>5 表 + v_* 口径视图")]
    FCLN --> DB
    DB --> FM["src/analysis/financial_metrics.py<br/>9 个财务指标"]
    DB --> MM["src/analysis/market_metrics.py<br/>收益 / 波动 / 回撤 / 超额"]
    IDX["指数快照 000300"] --> MM
    DB --> BT["src/analysis/backtest.py<br/>双均线回测（T+1 开盘成交）"]
    FM --> RPT["reports/ 报告与核对产物"]
    MM --> RPT
    BT --> RPT
    FM --> APP["Streamlit 仪表盘<br/>app.py + pages/ 5 页面"]
    MM --> APP
    BT --> APP
```

**分层原则**：`src/analysis/` 只做纯计算（可单测）；`src/ui/` 与 `pages/` 只做编排展示（不写公式）；
快照层只读、可审计（sha256 + 批次）；`build_database.py --reset` 一条命令从快照重建全部数据库。

## 快速开始（环境已就绪时）

```powershell
cd equity-business-analytics
.\.venv\Scripts\python.exe scripts\build_database.py --reset   # 快照 → SQLite（可重复执行）
.\.venv\Scripts\python.exe -m pytest                            # 全量测试
.\.venv\Scripts\python.exe -m streamlit run app.py              # 打开仪表盘
```

> **干净克隆首次运行**：`database/equity.db` 与 `data/raw/` 都不入 Git。克隆后直接 `streamlit run app.py`，页面会显示「本地数据未就绪」的缺失清单与构建命令（不会再抛原始 SQL 报错）。按指引先抓取原始快照（`fetch_market_data.py` / `fetch_financials.py` / `fetch_index_data.py`），再执行 `build_database.py --reset` 即可。

## 仪表盘截图

**公司概览**（主数据、最新行情、前复权走势）：

![公司概览](reports/figures/overview.png)

**同行对比**（可比性闸门 + 5 家指标与市场表现，涨红跌绿）：

![同行对比](reports/figures/peer_comparison.png)

**市场表现**（累计收益 vs 沪深300、回撤、滚动波动率）：

![市场表现](reports/figures/market_performance.png)

## 任务记录

> **用途**：可长期保存和复用的工作记录。每次开始新任务前先完整阅读本节，沿用已确认的口径与有效经验，避免重复踩坑；每完成一项任务，在末尾**追加**一条新记录，不覆盖旧记录。
>
> **追加模板**：任务与目标 → 完成步骤 → 关键决策（结论 + 理由）→ 遇到的问题与处理（现象/定位/处理/教训）→ 验收结果 → 下次注意。
>
> 口径细节以 [docs/data_dictionary.md](docs/data_dictionary.md) 为准；环境限制见「已知环境问题」。本节与其它章节冲突时，以更新更晚的一方为准并立即修正另一方。

### 2026-12-17｜第 1 周：获取行情数据（已完成，提交 `5a645b4`）

**目标**：为贵州茅台 600519 获取 3–5 年真实日线，检查日期 / OHLC / 成交量 / 重复值 / 缺失值，原始数据落 `data/raw/`，建立数据字典；验收要求脚本可重复运行、不随意把缺失值填 0、原始与清洗分开。

**完成步骤**

1. 读计划书与第 0 阶段现状（README、`git log`、venv 依赖），确认标的与环境遗留项（GitHub 无推送凭据）。
2. 实测数据源可用性：yfinance → Yahoo `429`；东财 `push2his.eastmoney.com` 直连 200；AkShare 可安装（`pip install --dry-run` 只新增小包）。
3. 安装并验证 AkShare。1.20.81 导入被 `curl_cffi` 拦截 → 查 PyPI 各版本 `requires_dist` 定位到 1.17.95 起引入该依赖 → 降级锁定 **1.17.94**，`import akshare` 成功。
4. 写 `src/data/market_provider.py`（代码/日期规范化、取数、3 次重试退避、失败抛 `MarketDataError` 绝不造假数据、交易日历）。
5. 写 `src/data/validation.py`（20+ 条只读校验规则：重复、缺失、OHLC、周末、非交易日、交易日历缺口、首尾覆盖等 + Markdown 报告渲染）。
6. 写 `scripts/fetch_market_data.py`：取数 → 原样落盘 CSV（`utf-8-sig`）+ 同名 `meta.json`（来源/接口/参数/复权/抓取时间/行数/列/dtypes/sha256）→ 读回 CSV 做只读校验 → 输出报告；退出码 0/1/2。
7. 写离线单测（假 akshare + 合成数据）与真实网络集成测试（默认跳过，`RUN_NETWORK_TESTS=1` 才跑）。
8. 实跑：东财 `stock_zh_a_hist` 第 1 次成功后持续被断连 → 改用新浪 `stock_zh_a_daily`，不复权 + 前复权各 1211 行；删除失败/旧批次后重跑，只保留一个样本批次 `20261217T150614`。
9. 写 `docs/data_dictionary.md`，更新 README、`requirements.txt`、实施进度；`pytest` 全绿；本地 `git commit`。

**关键决策**

| 决策 | 结论 | 理由 |
|---|---|---|
| 数据源 | AkShare → **新浪 `stock_zh_a_daily`**（备选东财 `stock_zh_a_hist`） | 东财接口在本机出口一次请求后即被限流断连，撑不起"可重复运行"；新浪稳定、免 Key，同一口径支持不复权/前复权/后复权 |
| 复权口径 | 同时落 `none` 不复权 + `qfq` 前复权**两份快照**，meta 标 `adjust` | 不复权可审计、对应盘面价；前复权供第 4 周收益率计算（茅台分红高，不复权除权跳空会失真；前复权每次分红会重算，必须带批次时间戳、跨批次不可混用） |
| 范围 | 仅 600519，5 年（20211217~20261217） | 按计划书最小验收；3 年样本太短不利于第 7 周样本外切分；脚本已参数化，五粮液 `--symbol 000858.SZ` 随时补抓 |
| 落盘 | `data/raw/<代码>/<代码>_<复权>_<批次>.csv` + `.meta.json`，**不入 Git** | 快照可审计（sha256 可校验未被改动）；行情数据有许可限制不随仓库转载 |
| 校验 | **只读**，输出 `reports/validation/*.validation.md/.json`（入 Git）；清洗留第 2 周 | 发现质量问题与修复分离，便于核对；不填补缺失、不删行 |
| 代码结构 | `src/data/market_provider.py` + `src/data/validation.py` + `scripts/fetch_market_data.py` + `tests/` | 对齐计划书目录；校验规则可离线单测 |
| 数据字典 | `docs/data_dictionary.md`，raw CSV 保留原列名不动 | 字典做映射；原始快照不改源数据 |

**遇到的问题与处理**

| 问题 | 现象 / 定位 | 处理 | 教训 |
|---|---|---|---|
| AkShare 新版导入失败 | `import akshare` → `ImportError: DLL load failed while importing _wrapper: 应用程序控制策略已阻止此文件`（来自 `curl_cffi`，1.20.81 顶层链 `akshare/__init__.py → utils/http.py → curl_cffi`） | 查 PyPI 各版本 `requires_dist`：`1.17.95` 起依赖 `curl_cffi`；降级锁定最后一个不依赖它的 **1.17.94**，导入与取数均正常 | 本机装库前先查是否引入被拦截 `.pyd` 的依赖；**不绕过**系统策略，只换等效版本 |
| 东财行情接口限流 | `stock_zh_a_hist` 首次 200 返回 1212 行，紧接着前复权请求 `ProxyError: Remote end disconnected`；重试 3 次、curl 直连 `http=000` 均失败 | 换 AkShare 新浪 `stock_zh_a_daily`（同库、换上游接口），一次成功 | 免费接口主路径必须能连续请求；主路径要有可替换的备选，并共用同一套快照/meta/校验机制 |
| 新浪与东财字段口径不同 | 新浪：成交量单位「股」、换手率小数、英文列、最新到 12-16；东财：成交量「手」、换手率 %、中文列、含 12-17 当日。抽验 2021-12-17：开/收/高/低/成交额一致，48,403 手 ≈ 4,840,318 股 | 以新浪为准，在数据字典登记全部单位差异 | 跨源核对先统一单位；「股 vs 手」「小数 vs %」「流通股本 vs 总股本」是易错点 |
| 长假缺口被误报 | 自然日阈值 10 天把国庆/春节 3 处 11 天缺口报 `long_calendar_gap` warning | 接入 `ak.tool_trade_date_hist_sina` 交易日历：缺口内无"应为交易日"→ 节假日休市；区间内部缺交易日才 `error`；请求首尾缺口为 `warning`；无日历时退回启发式 | 能用权威日历精确判定，就不要用阈值猜 |
| 新浪当日 K 线未发布 | 15:06 抓取，请求结束日 2026-12-17 是交易日但数据最新只到 12-16 → `end_truncated` warning ×1 | 如实保留 warning，不补 0、不改请求区间 | 数据源延迟是正常现象；报告保留痕迹而不是抹掉 |
| 管道缓冲 + 大包下载慢 | `mini_racer` 15.5 MB 经沙箱代理下载约 9 分钟；pip 输出接管道 `tail` 被缓冲，长时间零输出，一度误判卡死 | 改为后台执行 + 写日志文件，并查看 pip 临时下载文件大小确认在推进 | 大包安装用后台 + 日志文件观察进度，不凭"无输出"判断卡死 |
| 首版单测 4 条失败 | 校验消息用规范列名（`close`）而测试断言中文「收盘」；自然日差算错（21 vs 22）；元组与列表比较 | 报告消息统一写成「原列名（规范名）」；修正测试期望与测试日历（剔除元旦） | 报告文字要同时对人可读、对程序可核对；测试数据本身也要符合真实交易日历 |

**验收结果**

- 快照：`data/raw/600519/600519_none_20261217T150614.csv`、`600519_qfq_20261217T150614.csv`，各 **1211 行**，区间 **2021-12-17 ~ 2026-12-16**；sha256：`none = ce9ed3dc…f4cf`，`qfq = f3743d51…940b`
- 校验：**error = 0，warning = 1**（`end_truncated`：12-17 当日新浪未发布）；重复日期 0、缺失值 0、OHLC 违例 0、零成交量 0、周末行 0、区间内缺失交易日 0、节假日缺口 33 处（日历确认为休市，非缺失）
- 测试：离线 `pytest` → **70 passed, 1 skipped**；网络 `RUN_NETWORK_TESTS=1 pytest tests/test_integration_akshare.py` → **1 passed**
- 提交：`5a645b4 Add market data ingestion, validation and data dictionary (week 1)`；**未 push**（本地无推送凭据）

**复现命令**（项目根目录，PowerShell）

```powershell
# 抓取贵州茅台近 5 年日线（不复权 + 前复权各一份快照）并自动校验
.\.venv\Scripts\python.exe scripts\fetch_market_data.py --symbol 600519 --years 5

# 离线测试（网络测试默认跳过）
.\.venv\Scripts\python.exe -m pytest

# 单独跑真实网络集成测试
$env:RUN_NETWORK_TESTS = "1"; .\.venv\Scripts\python.exe -m pytest tests\test_integration_akshare.py
```

**下次注意**

1. **不要升级 AkShare 超过 1.17.94**，不要解除 `curl_cffi` 拦截；新增依赖前先 `pip install --dry-run` 核对是否引入被拦的 `.pyd`（拦截清单见「已知环境问题」）。
2. 行情主路径用 `stock_zh_a_daily`，symbol 必须带交易所前缀（`sh600519` / `sz000858`，适配器 `sina_symbol()` 已处理）；**不支持北交所**（会明确报错）。东财 `stock_zh_a_hist` 只在需要"含当日 K 线"时评估，且要接受限流风险。
3. 每次重跑生成**新批次**（新时间戳），不覆盖旧快照；不同批次 `qfq` 不可拼接；收益率/波动率/回撤/回测一律用 `qfq`，展示盘面价用 `none`。
4. 单位牢记：`volume` 股、`amount` 元、`turnover` 小数（0.003853 = 0.3853%）、`outstanding_share` 是**流通股本**（非总股本）。
5. 第 2 周清洗/入库读快照时：`date` 是字符串 `YYYY-MM-DD`；编码是 `utf-8-sig`，pandas 必须 `pd.read_csv(path, encoding="utf-8-sig")`，否则首列名会带 BOM；**原始文件只读**，清洗结果写 `data/processed/` 或 SQLite，不回写 `data/raw/`。
6. 校验层保持只读：缺数据只能记录/报错，**禁止填 0、禁止用前值填充冒充真实数据**；warning 要写进报告和说明，不能悄悄消除。
7. 五粮液 000858.SZ 用同一脚本 `--symbol 000858.SZ --years 5` 抓取，接口、口径、校验完全一致，无需改代码。
8. GitHub push 仍未打通（无 GCM / token / gh）：需要用户先配 PAT 或装 gh；`.env`、`data/raw/` 已被 `.gitignore` 排除，不要提交。
9. 每完成一个任务：按本节模板追加记录 → 更新「实施进度」→ `git commit` → 在 `.workbuddy/memory/YYYY-MM-DD.md` 记当日要点。

### 2026-12-17｜第 2 周：清洗、SQLite 和 SQL（已完成，代码提交 `7b0bc4b`）

**目标**：统一日期与股票代码，把 raw 快照清洗成标准表；建 `companies` / `prices` / `financials` 表；写入并读取 SQLite；练习至少 8 条 SQL（最近 30 个交易日、月均价、月成交量、区间高低价、年度汇总、缺失记录、重复记录、两家公司区间收益）。验收：SQL 与 pandas 抽样核对一致、数据库可重复初始化。

**完成步骤**

1. 先抓同行五粮液 000858.SZ（复用第 1 周脚本，批次 `20261217T152008`，none/qfq 各 1211 行，error 0 / warning 1 同 `end_truncated`），让“两家公司区间收益”SQL 跑在真实第二家公司上。
2. 建 `config/settings.py`：路径常量 + `COMPANIES`（600519 research、000858 peer），不把公司信息散落硬编码在脚本里。
3. 写 `src/data/cleaning.py`：`clean_prices` 纯函数（列名映射 → 日期 `YYYY-MM-DD` → 类型转换 → 去重计数 → 排序 → 类型收口），异常一律 `CleaningError`；`find_latest_snapshots` 取每口径最新快照并校验 sha256；`write_clean_csv` 写 `data/processed/<代码>/<代码>_<复权>_clean_<批次>.csv`。
4. 写 `database/schema.sql`（5 张表：`companies`、`prices`、`financials`、`trade_calendar`、`schema_meta`，含主键 / 外键 / CHECK / 索引）与 `database/db.py`（stdlib sqlite3、`init_db(reset)` DROP+CREATE、参数化 `executemany`、`query_df`、`load_named_queries`）。
5. 写 `scripts/build_database.py`：`--reset` 一键（读最新快照 → 清洗并写 processed → 建表 → 加载 companies / prices / trade_calendar / meta → 打印摘要）；交易日历在线取新浪，失败回退 `data/processed/trade_calendar.csv` 缓存。
6. 写 `database/queries/week2_practice.sql`：11 条命名查询（计划书 8 条 + 复权价对照、数据覆盖、字段缺失 3 条补充）。
7. 写 `scripts/verify_sql.py`：每条 SQL 与 pandas 独立实现按主键对齐比较（rtol=atol=1e-6），输出 `reports/sql_checks/week2_sql_checks.md`。
8. 写 `tests/test_cleaning.py` / `test_database.py` / `test_sql_queries.py`：合成数据 + 临时库 / 内存库，不依赖 `data/raw` 与真实 db。
9. 实跑验证：`--reset` 连续两次与 `--no-reset` 的行数、内容摘要完全一致；`verify_sql` 11/11 一致；全量 `pytest` 127 passed / 1 skipped；更新数据字典 v1.1、README，提交。

**关键决策**

| 决策 | 结论 | 理由 |
|---|---|---|
| 清洗层 | 独立 `cleaning.py` + `data/processed` CSV + 入库；只做确定性转换，缺失 / 冲突一律报错不填补 | 与只读校验分离；原始 → 清洗 → 入库可分段核对；同一输入两次清洗字节一致 |
| 表结构 | `prices` 长表 PK `(symbol, trade_date, adjust)` + `source_batch`；`financials` 宽表核心字段（本周空表）；`trade_calendar(cal_date, is_open)`；`schema_meta` | 复权作维度显式过滤、不混价；宽表便于第 3 周公式与 SQL；日历表支撑缺失检测与第 4 周年化；meta 记批次可审计 |
| 五粮液 | 本周即抓 `000858.SZ` | “两家公司区间收益”需真实第二家公司；脚本已参数化，第 5 周同行对比直接用 |
| SQL 交付 | `week2_practice.sql`（`-- name:` 分隔）+ `verify_sql.py`（SQL vs pandas）+ pytest 内存库语义测试 | 直接可跑、自动验收、可回归 |
| 初始化 | `schema.sql` + `db.py` + `scripts/build_database.py --reset` 一键 | 一条命令可重复初始化；`--no-reset` 支持增量重载 |

**遇到的问题与处理**

| 问题 | 现象 / 定位 | 处理 | 教训 |
|---|---|---|---|
| 新浪流通股本浮点误差 | `outstanding_share` 出现 `3881445239.9999995`（真实值 3,881,445,240 股），被“非整数即报错”拦下 | 整数判定加 `1e-3` 容差后再 round 转 Int64 | 浮点存储的整数列不能直接 `% 1` 判整；容差要小到不放过 100.5 这类真非整数 |
| pandas 3 Index 行为差异 | `DatetimeIndex.strftime()`、`DatetimeIndex.year == 2024` 在 pandas 3 返回 ndarray，测试里 `.to_numpy()` 报 `AttributeError` | 去掉测试中的 `.to_numpy()` | pandas 3 与 2.x 教程差异再遇一次；写测试以实际返回类型为准 |
| pandas 包装 sqlite 异常 | `pandas.read_sql_query` 查不存在的表时抛 `pandas.errors.DatabaseError`，不是 `sqlite3.OperationalError` | 测试断言两者都接受 | 跨层的异常类型会变，测试别把底层异常类型写死 |
| `find` 命令被 Windows 版劫持 | Git Bash 下 `find data/processed -type f` 报 `FIND: 参数格式不正确`（走到系统 `find.exe`） | 改用 `ls` / Python `Path.glob` 列文件 | 该沙箱 PATH 里 `find` 不稳定，列文件用 Glob 工具或 Python |

**验收结果**

- 数据库 `database/equity.db`（不入 Git）：`companies=2`、`prices=4844`（2 股 × 2 口径 × 1211 行，去重 0）、`financials=0`（故意空表）、`trade_calendar=8797`、`schema_meta=9`；`--reset` 连跑两次 + `--no-reset` 一次，行数与摘要（`SUM(close)=4040328.86`、`SUM(volume)=59347306874`、`MAX(trade_date)=2026-12-16`）完全一致 → **可重复初始化**
- processed：4 份 `<代码>_<复权>_clean_<批次>.csv` + `trade_calendar.csv`；清洗摘要：各 1211→1211 行，去重 0，区间 2021-12-17 ~ 2026-12-16
- SQL：`verify_sql.py` → **11/11 一致**（含 3 条预期 0 行的质量检查）；2025 年区间收益：五粮液 **-17.1831%**、贵州茅台 **-4.0270%**（各 243 个交易日）；最新收盘价（2026-12-16）none 与 qfq 一致：000858 76.60 元、600519 1514.02 元
- 测试：`pytest` → **127 passed, 1 skipped**（网络集成测试照旧默认跳过）
- 提交：`7b0bc4b Add cleaning layer, SQLite schema, database builder and SQL/pandas cross-checks (week 2)`

**复现命令**（项目根目录，PowerShell）

```powershell
# 第 2 周完整流水线：清洗 raw → processed → 重建 SQLite（可反复执行）
.\.venv\Scripts\python.exe scripts\build_database.py --reset

# 11 条 SQL vs pandas 核对（生成 reports/sql_checks/week2_sql_checks.md）
.\.venv\Scripts\python.exe scripts\verify_sql.py

# 全量离线测试
.\.venv\Scripts\python.exe -m pytest
```

**下次注意**

1. 价格 / 收益率类查询一律写 `WHERE adjust = 'qfq'`；成交量 / 成交额用 `adjust = 'none'`（两者量额相同，但口径显式写出）。不要 `SELECT AVG(close) FROM prices` 不写 adjust——会把两种复权价混在一起算。
2. `financials` 表 0 行是**故意的**（不放假数据）；第 3 周接 AkShare 财报后填充，`period_type`（annual/quarter/ttm）与 `statement_scope`（consolidated/parent）两个维度必须如实标注，金额统一「元」。
3. 清洗层不要改成“顺手填补缺失”：脏数据就让 `CleaningError` 冒出来。整数列的 `1e-3` 容差只用于判整，不用于修价格。
4. `prices` 主键已保证无重复，SQL 的 `duplicate_records` 永远 0 行——别为演示非零结果去掉主键。
5. 交易日历在线取失败会退回 `data/processed/trade_calendar.csv` 缓存；缓存被删则建库依赖网络。
6. 新标的入库只需三步：`fetch_market_data.py --symbol <代码> --years 5` → 在 `config/settings.py` 的 `COMPANIES` 登记 → `build_database.py --reset`。
7. `database/equity.db`、`data/processed/` 均被 `.gitignore` 排除，换机器先跑 `build_database.py --reset`；仓库只保留 DDL、SQL、测试、核对报告。
8. 第 4 周年化因子可用 `trade_calendar` 统计：数据里 2025 年 243 个交易日、2022–2024 年各 242 个，口径要写清（例如用 242 或滚动窗口均值）。
9. 本机 `find` 命令在 Git Bash 下不可靠（会走到 Windows `find.exe`），列文件用 Glob 工具或 Python `Path.glob`。

### 2026-12-17｜第 3 周：财务指标（已完成，代码提交 `e09aa4a`）

**目标**：实现毛利率、净利率、ROE、资产负债率、总资产周转率、营收同比、净利润同比、经营现金流净额、经营现金流/净利润 9 个指标；区分年度/季度/TTM，明确合并/母公司报表，统一单位，处理零分母、负值和缺失，平均余额不得随意用期末余额替代；每个指标写公式、单位、来源、限制，并用 pytest 测试。

**完成步骤**

1. 探查财务数据源：实测新浪三大报表 `ak.stock_financial_report_sina`（利润表/资产负债表/现金流量表）可用且快（1–5 秒），`类型` 列全为「合并期末」，**仅合并报表、累计值、单位元**；东财/ yfinance 不作选型。
2. 写 `src/data/financials_provider.py` + `scripts/fetch_financials.py`：两只股票 × 3 张表原样落快照 `data/raw/financials/<代码>/<代码>_{income,balance,cashflow}_<批次>.csv` + `.meta.json`（sha256/来源/接口/抓取时间/行数/dtypes），批次 `20261217T153959`。
3. 写 `src/data/financials_cleaning.py`：字段映射（营业收入/营业成本/净利润/归母净利润/资产总计/负债合计/所有者权益合计/归母权益/经营现金流净额）、累计→单季差分、TTM = 本季累计 + 上年年报 − 上年同季累计、合并报表/季末/重复/非数字校验、资产负债表配平闸门（只对输出区间强制，区间前仅计数）。
4. 扩展 `database/schema.sql`（financials 口径注释 + 新增 `source_batch` 列）、`database/db.py`（`insert_financials` / `replace_financials_for_symbol`）、`scripts/build_database.py`（`--reset` 一并清洗并加载 financials；`--financials-start` 默认 2019-01-01；`--no-reset` 按标的替换）。
5. 写 `src/analysis/financial_metrics.py`：9 个指标纯函数（返回 `float | None`）+ 表级 `compute_financial_metrics()`（按 symbol 分组；期初余额与去年同期从同表查找；`notes` 输出 `指标:原因码`）。
6. 写 `scripts/report_financial_metrics.py`：读库计算并输出 `reports/financial_metrics/financial_metrics.md`（年度指标表、最新 TTM、最近 4 个单季、手工核对样例、空值核对）。
7. 写 `docs/metric_definitions.md`：共同口径、9 个指标的公式/单位/期间/来源/限制、原因码、真实数据演算例、已知限制。
8. 写 `tests/test_financials_provider.py`、`test_financials_cleaning.py`、`test_financial_metrics.py`；全量 `pytest` → 186 passed, 1 skipped。
9. 实跑：`build_database.py --reset` 连跑两次行数/摘要一致；`report_financial_metrics.py` 生成真实报告（138 行指标，18 行因 2018 基期不在表内留空）；更新数据字典 v1.2、README，提交。

**关键决策**

| 决策 | 结论 | 理由 |
|---|---|---|
| 财报数据源 | 新浪三大报表 `stock_financial_report_sina`（仅合并报表、累计值、单位元） | 实测稳定快速、无 Key；东财接口有限流前科；yfinance 对 A 股财报不可用；新浪 `类型` 列可确认合并范围 |
| 落盘与入库 | 快照 CSV+meta(sha256) → processed CSV → 并入 `build_database.py --reset` 加载 financials | 与行情同一套「raw → processed → SQLite」可审计流水线；一条命令全量重建仍成立 |
| 期间口径 | `annual`=年报累计；`quarter`=**单季度**（累计差分）；`ttm`=**滚动 4 季**；输出自 2019-01-01（annual 7 + quarter 31 + ttm 31 = 69 行/股，两只 138 行） | 新浪原始是累计值，直接当季度用会错；差分与 TTM 公式可手算复核；2019 起让 2020 同比/平均余额有基期，更早原始数据仍用于 TTM 计算 |
| 利润/权益口径 | ROE 与净利润同比用**归母**；净利率、经营现金流/净利润用**合并净利润**；毛利率 =（营业收入 − 营业成本）/ 营业收入 | ROE 通行口径是归母净利润/平均归母权益；经营现金流不归属少数股东，对合并净利润；用「营业收入」不用「营业总收入」（茅台 2025 年总营收 1720.54 亿 vs 营业收入 1688.38 亿，差额是财务公司利息收入等） |
| 单位与展示 | 比率一律**小数**（0.9118 = 91.18%），经营现金流为元原值；报告显示亿元/百分比 | 与 `turnover` 小数口径一致，避免「% vs 小数」混用 |
| 边界处理 | 分母 ≤ 0 / 缺失 / 非有限 → `None` + 原因码；分子为负照常算；平均余额 =（期初 + 期末）÷ 2，**期初缺失 → None 绝不退化**；单季不年化 | 满足计划书「处理零分母、负值和缺失；平均余额不能随意用期末替代」；空值可解释（`notes`），不伪装成 0 |
| 交付物 | 纯函数 + 表级函数 + CLI 报告 + 口径文档 + 3 个测试文件 | 指标可被第 5 周同行对比 / 第 6 周 Streamlit 复用；口径有文档、结果有报告、行为有测试 |

**遇到的问题与处理**

| 问题 | 现象 / 定位 | 处理 | 教训 |
|---|---|---|---|
| 历史财报资产负债表不平 | 建库首次失败：`资产负债表不平` 共 1 期（差额约 1042 万元） | 排查是不在输出区间的 2001-06-30 旧数据；配平闸门改为只对 `report_period >= start_date` 强制，区间前不平仅计数 `pre_start_imbalance_periods` | 校验闸门作用域要与输出口径一致；历史旧数据不一棍子打死，但也不悄悄放过，要留痕 |
| Q2 单季 ROE/周转率为空（真实 bug） | 报告里 2026-06-30 等所有 6 月末单季 ROE 显示 `—`，`notes` 为 `missing_beginning_equity` | `_beginning_period` 用 `Timestamp - DateOffset(months=3)`，6 月 30 日得到 3 月 30 日而非 3 月 31 日；改为 `_previous_quarter_end` 按季度末显式取 3/6/9/12 月末；含空指标行数 32 → 18 | 季末日期别用"减几个月"；要显式定位上一季度末，并补 Q2 回归测试 |
| financials 缺少批次追溯列 | 测试发现清洗输出里没有 `source_batch` | 给 `financials` 表新增 `source_batch` 列（可空），纳入清洗输出与 `FINANCIAL_COLUMNS`，与 `prices.source_batch` 对齐 | 审计字段两表要一致；schema 变更后必须重跑 `--reset` 重建 |
| TTM 依赖关系写错测试断言 | 单测断言"删掉 2019Q1 利润表 → 2019-06-30 TTM 为空"，实际返回 370 | 推导公式：TTM = H1 2019 + FY2018 − H1 2018，**不依赖 Q1**；单季差分才依赖 Q1；修正断言并保留"Q2 单季缺失"断言 | 写测试先推导公式依赖，别凭直觉断言 |
| 极端输入可能返回 inf | 1e300 ÷ 1e-300 这类组合会让比率溢出 | `_ratio_value` / `yoy_growth` 增加 `math.isfinite` 判断，非有限返回 None | 「不返回 inf」要显式守卫，不能只靠分母非零 |

**验收结果**

- 财报原始快照（不入 Git）：`data/raw/financials/{600519,000858}/` 各 3 张表，批次 `20261217T153959`；600519 利润表/资产负债表 104 行、现金流量表 100 行；000858 为 112/112/104 行；历史覆盖 1995/1998 起 ~ 2026-09-30
- `financials` 表：**138 行** = 2 股 × 69（annual 7 + quarter 31 + ttm 31），2019-03-31 ~ 2026-09-30，全部 `consolidated`，`source_batch` 均为 `20261217T153959`；`--reset` 连跑两次行数与摘要一致（138 行、SUM(revenue)=8,848,809,725,199.88、SUM(归母净利)=3,940,948,736,949.63）
- 数值核对：600519 2025 年营收 1688.38 亿 = 四单季之和（506.01 + 387.88 + 390.64 + 403.84）；TTM 2026-09-30：600519 营收 1713.55 亿、归母 821.61 亿；000858 营收 427.49 亿、归母 121.90 亿；6 月末单季 ROE/周转率已恢复正常（Q2 bug 修复验证）
- 指标报告 `reports/financial_metrics/financial_metrics.md`：138 行指标，含空指标 18 行（全部为 2019 年缺 2018 基期：`missing_beginning_assets` ×28、`missing_beginning_equity` ×28、`missing_prior_period` ×36），其余行全有值；手工核对 600519 2025 年度：毛利率 0.911796、ROE 0.344620、营收同比 -0.012060、经营现金流/净利润 0.721158、资产负债率 0.164154、总资产周转率 0.560199、净利润同比 -0.045323 —— 与手算全部一致
- 测试：`pytest` → **186 passed, 1 skipped**
- 提交：`e09aa4a Add financial statements ingestion, financials loading and metric calculations (week 3)`

**复现命令**（项目根目录，PowerShell）

```powershell
# 抓财报三大报表原始快照（新浪，合并报表、累计值）
.\.venv\Scripts\python.exe scripts\fetch_financials.py

# 一键清洗 + 重建整个库（prices + financials，可重复执行）
.\.venv\Scripts\python.exe scripts\build_database.py --reset

# 计算 9 个指标并生成真实数据报告
.\.venv\Scripts\python.exe scripts\report_financial_metrics.py

# 全量离线测试
.\.venv\Scripts\python.exe -m pytest
```

**下次注意**

1. **`quarter` 是单季度、`ttm` 是滚动 4 季、`annual` 才是年报累计**——写第 5 周同行对比 / 第 6 周图表先看 `period_type`，别把单季营收当年度营收。单季指标不年化，跨期比较用 TTM 或年度。
2. 口径不可混：ROE、净利润同比用**归母**（`net_profit_attributable`、`equity_attributable`）；净利率、经营现金流/净利润用**合并净利润**（`net_profit`）；毛利率用「营业收入」而非「营业总收入」；比率是小数，展示再 ×100。
3. 平均余额 =（期初 + 期末）÷ 2：annual→上年末、quarter→上一季末、ttm→上年同季末；**期初缺失就返回 None（看 `notes`），不要为了"有数"改成期末余额**。2019 年是输出第一年、2018 基期不在表内，所以 2019 的 ROE/周转率/同比为空是预期行为；要补就提前 `--financials-start` 或输出 2018 数据。
4. 财报**只有合并报表，没有母公司报表、没有公告日期**：第 7 周回测/任何事件研究不能把报告期末当信息可得日（前视偏差），要滞后对齐（统一滞后数月或按公告日）。
5. 所有「空」都先查 `notes` 原因码：`missing_input` / `non_positive_denominator` / `missing_beginning_equity` / `missing_beginning_assets` / `missing_prior_period` / `non_positive_prior` / `non_finite_result`；**0 和空是两回事**。
6. 新浪财报 `类型` 必须全为合并，出现非合并会报错；`<2019` 的历史旧数据有 1 期资产负债表不平（600519 2001-06-30），仅计数不阻断；若把 `--financials-start` 提前到 2019 之前会触发配平闸门报错，需先人工核查。
7. 财报快照批次 `20261217T153959` 与行情快照（`150614`/`152008`）独立，`schema_meta.financials_batches` 记录财报批次；`financials.source_batch` 记录行级批次。
8. `build_database.py --reset` 会重建全部表：本地缺 `data/raw/financials/<代码>/` 快照时该标的会被跳过并提示先跑 `fetch_financials.py`；`financials` 只有 `--no-reset` 时才按标的替换。
9. 本机教训沿用：季末日期别用 `- DateOffset(months=3)`；pandas 3 的 `DatetimeIndex` 属性返回 ndarray；`find` 命令不可靠——列文件用 Glob 工具或 `Path.glob`。

### 2026-12-17｜第 4 周前独立审计与修复（已完成，提交见 `git log`）

**任务与目标**：第 4 周开工前做一次独立的代码与数据审计（先只读、不改文件），按 A 行情管道 / B SQLite / C 财务指标 / D Git 四维度对照计划书验收标准；确认现状后修复高优先级问题，修复方案先经确认再执行（执行者不自审自改）。

**审计结论**：**地基扎实，无阻塞级问题，可开第 4 周**。独立核对（不复述既有报告）：SQL vs pandas 三项抽核一致（最近 30 日逐值相同、2025 月均价最大差 2e-13、区间高低价相同）；财报勾稽精确（2025 四单季和 = 年度、TTM = 四季和，两股差 0.0000）；600519 2025 七项指标手工复算与 `reports/financial_metrics/` 逐位一致；prices 4844 行无重复、区间内无缺失交易日、OHLC 关系 0 违例；financials 138 行配平 0 违例、口径全为合并/元；Git 受控文件无数据无密钥。

**发现与处置**

| 严重度 | 问题 | 处置 |
|---|---|---|
| 高 | GitHub 8 个提交全在本地、无推送凭据（磁盘一坏全没） | 待用户在自己终端配凭据后 `git push`（密钥不经过对话） |
| 中 | 快照只按 `fetched_at` 选最新、不比覆盖——重抓短窗口会**静默缩水**历史 | **已修**：覆盖缩水默认报错，`--allow-shrink` 显式放行 |
| 中 | `financials` 同日三 `period_type`、`prices` 双 `adjust` 并存，ad-hoc SQL 不过滤即混口径 | **已修**：5 个口径只读视图 + 命名 SQL lint 测试 |
| 低 | README「数据源决策」陈旧行、requirements 注释不实、死代码、`trade_calendar` 只存 `is_open=1` 等 | **按用户要求推迟到整个项目结束前统一处理**（清单见「下次注意」） |

**完成步骤**（方案先经 grill-me 逐分支确认，3 个分支均采纳推荐项）

1. 只读审计：通读全部源码/测试/文档；独立跑 SQL vs pandas 核对、财报勾稽、指标手工复算、pytest、Git 卫生检查。
2. 修复 A1（防缩水）：`cleaning.py` / `financials_cleaning.py` 的 `find_latest_*` 与其余批次比覆盖（行数变少 / 起始更晚 / 结束更早任一即判缩水）→ 默认 `CleaningError`，`allow_shrink=True` 放行并打警告；`build_database.py` 新增 `--allow-shrink`。
3. 修复 B1（口径防护）：`schema.sql` 增加 `DROP VIEW IF EXISTS` + 5 个视图 `v_prices_{none,qfq}` / `v_financials_{annual,quarter,ttm}`；`tests/test_database.py` 加视图一致性与二次重建测试；`tests/test_sql_queries.py` 加 lint（裸查 `prices` 必须带 `adjust`、裸查 `financials` 必须带 `period_type`，走视图免过滤）；`docs/data_dictionary.md` v1.3。
4. 改写旧用例：`test_find_latest_snapshots_picks_latest` 原场景是"更新的批次更小"（正是本次要堵的行为），反转为"覆盖不缩水时取最新"，另新增行数缩水 / 跨度缩水 / 放行用例。

**关键决策**

| 决策 | 结论 | 理由 |
|---|---|---|
| 缩水判定 | 行数、起始、结束任一维度退化即报错 | 任何维度的覆盖缩水都可能让 `--reset` 后数据库变相丢历史；`--allow-shrink` 留逃生口 |
| 口径防护 | 只读视图 + lint 测试双保险 | 视图给下游顺手的正确入口，lint 防命名 SQL 回归；与「查询铁律」文档约定互为执行层 |
| 低优先级项 | 7 项卫生小修推迟 | 用户明确要求攒到项目结束前统一改，避免琐碎改动干扰主线 |

**遇到的问题与处理**：① 旧测试 `test_find_latest_snapshots_picks_latest` 断言"最新批次即使更小也被选中"，与防缩水直接冲突 → 按新语义改写；② `schema.sql` 必须先 `DROP VIEW IF EXISTS` 再重建，否则 `init_db(reset=True)` 第二次执行 `CREATE VIEW` 报 already exists → 测试 `test_init_db_reset_twice_recreates_views` 锁住该行为。

**验收结果**

- `pytest` → **193 passed, 1 skipped**（新增 6 项：缩水报行数/跨度、财报缩水、视图过滤、视图二次重建、SQL 口径 lint）
- `build_database.py --reset` → `companies=2 prices=4844 financials=138 trade_calendar=8797`，**与审计基线完全一致**（没改坏）
- 重建后视图实测：`v_prices_{none,qfq}` 各 2422 行、`v_financials_{annual,quarter,ttm}` 为 14/62/62，与基表显式过滤计数一致

**下次注意**

1. 重抓数据后 `build_database.py` 若报「快照覆盖缩水」，先确认是不是误用短窗口（如 `--years 1`）；真要覆盖才加 `--allow-shrink`，并意识到历史数据已被替换。
2. 裸查 `prices` 必须带 `adjust`、裸查 `financials` 必须带 `period_type`，或直接走 `v_*` 视图——lint 测试会拦。
3. GitHub push 仍未打通：在自己终端配好凭据后执行 `git push`（远程 `z20249/equity-business-analytics`）。
4. **留到项目结束前统一处理的低优先级清单**：README「数据源决策」表「财务数据 待接入」陈旧行（约 29 行）；`requirements.txt` 头注释称 pip freeze 生成（实为手工挑选）；`financials_cleaning.py` 死代码 `gross_profit_cum`；`trade_calendar` 只存 `is_open=1` 与 schema 两态注释不符（改名或补注释）；`compute_financial_metrics` 余额 `setdefault` 取首行可加一致性断言。

### 2026-12-18｜第 4 周：市场表现与风险（已完成）

**任务与目标**：实现日/月/年收益、累计收益、年化波动率、最大回撤、滚动波动率，数据可得时加基准指数对比；明确复权方式、交易日年化因子和计算口径；用小样本手工核对。

**完成步骤**

1. 实测基准数据源：新浪 `ak.stock_zh_index_daily(symbol='sh000300')` 可用（全历史 2002→当日）。grill-me 两分支确认（均采纳推荐）：基准=沪深300 价格指数、独立快照不进 SQLite；年化因子=样本内交易日数÷年数。
2. `market_provider.py` 新增**指数独立入口** `fetch_index_daily()` + `INDEX_CATALOG`（000300/000001/000905/399001/399006）：不复用 `normalize_symbol`（裸 6 位代码按个股规则会把 000300 误判 SZ——正是审计遗留点），失败抛 `MarketDataError` 绝不造假数据。
3. `scripts/fetch_index_data.py`：抓取 → `data/raw/index/000300/000300_<批次>.csv` + `.meta.json`（sha256/来源/抓取时间/行数/区间），只读校验（重复日期/日期解析/非正收盘）；`cleaning.py` 加 `find_latest_index_snapshot`（沿用防缩水规则）。
4. `src/analysis/market_metrics.py`：纯函数（日/月/年收益、累计收益、净值、区间收益、年化因子、年化波动率、滚动波动率 20/60 日、最大回撤、超额收益）+ 表级 `compute_market_metrics`；边界一律 `ValueError` 或 `None`，不填补。
5. `scripts/report_market_metrics.py`：三标的（600519/000858/000300）统一切**共同交易日窗口**后算全套指标 → `reports/market_metrics/market_metrics.md`（口径摘要/汇总/年度/月度/基准对比/手工核对/限制）。
6. `docs/market_metric_definitions.md`：每个指标公式、单位、期间、来源、限制 + 年化因子与复权口径。
7. `tests/test_market_metrics.py`：15 项小样本手工核对（日/月/年收益、区间收益、波动率、滚动、回撤三种情形、超额、年化因子、六类边界）。
8. 实跑：指数快照批次 `20261218T133842`（6054 行，2002-01-04 ~ 2026-12-17）；报告生成；全量 `pytest` 207 passed / 1 skipped。

**关键决策**

| 决策 | 结论 | 理由 |
|---|---|---|
| 基准 | 沪深300 **价格指数**（sh000300），独立快照、不进 SQLite | 大盘蓝筹标准基准；接口实测可用；不动 prices 表语义，第 5/6 周要进库再加表 |
| 年化因子 | **样本交易日数 ÷ 年数**（1211/5 年 ≈ 242.4），报告列 242/243 参照 | 数据驱动可复算；不用美股 252（会高估约 2%） |
| 收益率 | 简单收益率；月/年收益 = 期末最后交易日 vs 上期末 | 与比率小数口径一致、跨期可连乘；标准年收益定义 |
| 对比窗口 | 三标的统一切共同交易日（1211 天） | 指数快照是全历史，不切会与个股 5 年窗口不同轴（首版报告就踩了，已修） |
| 指数入口 | 独立 `normalize_index_symbol`，不复用个股 `normalize_symbol` | 000300/000001 等代码与个股重叠，审计已标记误判风险 |

**遇到的问题与处理**

| 问题 | 现象 / 定位 | 处理 | 教训 |
|---|---|---|---|
| 基准与个股不同轴 | 首版报告沪深300 累计 +203%（2002 起 24 年）与个股 5 年窗口并排 | 加载后取三者共同交易日交集统一切窗 | 与别人对比前先对齐时间轴，指数接口默认全历史 |
| SQL「年区间收益」≠ 年收益 | 第 2 周 `two_company_period_return` 是**年内首日→末日**（2025-01-02→12-31，-4.0270%），标准年收益是上年末→年末（-6.29%），差 2025-01-02 当日 | 两者都保留：`interval_return` 复现 SQL 窗口做交叉核对，年表用标准定义并加注 | 同名不同窗很常见；交叉核对必须先对齐窗口语义 |
| 无回撤序列的峰谷语义 | 净值单调不减时 dd 全 0，`idxmin` 取首日、峰值取到末日（峰谷颠倒） | `max_dd == 0` 走专门分支：峰=谷=末日、收复空、持续 0 天 | 退化输入要有专门分支，别让通用算法在退化情形输出荒谬结果 |

**验收结果**

- 报告 `reports/market_metrics/market_metrics.md`（共同窗口 2021-12-17 ~ 2026-12-16，1211 天，年化因子 242.4）：
  - 累计：600519 **-14.58%**、000858 **-61.10%**、沪深300 **-19.37%**；年化波动 24.12% / 28.70% / 17.66%
  - 最大回撤：-38.38%（2021-12-24→2026-06-26，未收复）/ -66.18% / -36.25%（2026-05-13 收复）
  - 累计超额 vs 沪深300：600519 **+1.51%**、000858 **-51.84%**
- **交叉核对通过（脚本内置硬断言）**：2025 年区间收益 600519 -4.03%、000858 -17.18%，与第 2 周 `verify_sql` 核对值一致（容差 1e-6）
- 测试：`pytest` → **207 passed, 1 skipped**（新增 15 项小样本手工核对）

**复现命令**（项目根目录，PowerShell）

```powershell
# 抓指数快照（每次新批次，不覆盖）
.\.venv\Scripts\python.exe scripts\fetch_index_data.py --symbol 000300

# 生成市场表现与风险报告（内置 SQL 交叉核对）
.\.venv\Scripts\python.exe scripts\report_market_metrics.py

# 小样本手工核对测试
.\.venv\Scripts\python.exe -m pytest tests\test_market_metrics.py
```

**下次注意**

1. 一切收益/波动/回撤用 **qfq**；指数是**价格指数不含分红**，与个股 qfq 长期对比偏向个股（茅台分红率高偏差更明显），报告要带此局限。
2. 年收益两个口径别混：`yearly_returns` 是**上年末→年末**（标准）；第 2 周 SQL 的区间收益是**年内首日→末日**；差一天的收益，交叉核对用 `interval_return`。
3. 指数代码走 `normalize_index_symbol` / `fetch_index_daily`，**不要**用 `normalize_symbol`（000300 会被误判 SZ）；新指数先在 `INDEX_CATALOG` 登记。
4. 指数快照在 `data/raw/index/<代码>/`，防缩水规则与行情一致；报告只认最新批次，跨批次 qfq/指数数字不可混用。
5. 滚动波动率 20/60 日窗口是月/季的**交易日近似**；窗口未满的点为空，不是 0。
6. 第 5 周同行对比直接用 `market_metrics.py` 的纯函数；第 6 周 Streamlit 画图时年化因子、复权方式、基准局限必须标注在图上。

### 2026-12-18｜第 5 周：同行比较和经营报告（已完成）

**任务与目标**：选择 2–4 家业务可比公司，比较营收增长、毛利率、净利率、ROE、资产负债率、经营现金流、研发费用率（数据可得时）和市场表现；完成 1,500–2,500 字经营分析报告（7 小节），区分事实/计算/解释/假设，不以财务比率断言经营原因或未来股价。

**完成步骤**

1. grill-me 三分支确认（均采纳推荐）：可比公司 = 五粮液 + 泸州老窖 000568 + 山西汾酒 600809 + 洋河股份 002304（4 家）；研发费用率 = `financials` 加 `r_and_d_expense` 列、报告层算率（不扩 9 指标集合）；报告文字 = 全文草稿（解释标"待验证"）。
2. 实测新浪利润表含「研发费用」列（数据可得）；登记 3 家新公司到 `config/settings.py`；抓行情（各 1211 行 none+qfq，批次 `20261218T135729/135736/135742`）与财报三大报表（批次 `20261218T135754`）。
3. `financials` 加列：`schema.sql` + `db.py` + `financials_cleaning.py`（INCOME_FIELDS 映射、累计→单季/TTM 同流量换算、输出列）；测试夹具补「研发费用」并加 3 处 R&D 差分/TTM 断言。
4. `build_database.py --reset` 重建：**companies=5、prices=12110、financials=345**（每股 69 行）。
5. `scripts/report_peer_comparison.py`：**可比性闸门**（期间覆盖/单位/合并口径任一不一致即拒绝比较）→ 9 指标（复用 `financial_metrics`）+ 研发费用率 + 市场表现（复用 `market_metrics`，5 家共同交易日窗口）→ 报告全文。
6. `tests/test_peer_report.py`：闸门通过/拒绝（单位/口径/期间三类）+ 研发费用率边界（缺失/零分母/负分母）。
7. 实跑生成 `reports/peer_comparison/peer_comparison.md`；全量 `pytest` 212 项（211 passed / 1 skipped）。

**关键决策**

| 决策 | 结论 | 理由 |
|---|---|---|
| 可比公司 | 五粮液/泸州老窖/山西汾酒/洋河股份（4 家） | 覆盖高端浓香/清香/深度调整样本；洋河的大幅下滑是有价值的对比素材；接口已参数化成本低 |
| 研发费用率 | 表加 `r_and_d_expense`，率在报告层算 | 第 3 周 9 指标交付不动；第 6 周可直接用列；边界规则同第 3 周 |
| 可比性闸门 | 期间/单位/合并口径不一致 → 报错拒绝比较 | 计划书硬要求"不一致就提示，不能直接比较"；测试锁住三类拒绝路径 |
| 对比窗口 | 5 家行情共同交易日交集（新旧批次窗口差 1–3 天） | 不同轴对比会失真（第 4 周踩过） |
| 报告纪律 | 事实/计算/解释（待验证）/假设四类显式标注 | 计划书：不得仅凭财务比率断言经营原因；解释全部降级为待验证方向 |

**遇到的问题与处理**：① 新公司快照窗口（2021-12-20~2026-12-17）与旧批次（2021-12-17~2026-12-16）错位 → 对比前取 5 家日期交集（1210 天）；② 报告脚本首版有引号嵌套语法错误与占位死代码 → 生成前清理；③ 五粮液 2025 营收同比 -54.55% 等极端值经勾稽核对为源数据事实（四单季和 = 年度），如实呈现、解释只给待验证方向。

**验收结果**

- 报告 `reports/peer_comparison/peer_comparison.md`：**约 1,711 汉字**（计划书 1,500–2,500 ✅），7 小节齐全，事实/计算/解释/假设分离
- 可比性闸门通过（5 家期间 2019-03-31~2026-09-30 一致、全部 yuan/consolidated）；研发费用率可得（TTM 0.13%~1.17%）
- 2025 年关键值：茅台毛利率 91.18%、ROE 34.46%（与第 3 周报告逐位一致）；营收同比 -1.21%/-54.55%/-17.52%/+7.52%/-33.47%（茅/五/泸/汾/洋）
- 市场表现（共同窗口 2021-12-20~2026-12-16）：累计 -14.9%/-61.2%/-56.7%/-45.8%/-72.5%；最大回撤 -38%~-78%
- 测试：`pytest` → **211 passed, 1 skipped**（全量 212 项；本周新增 4 项：闸门通过/拒绝 ×3、研发费用率边界）

**复现命令**（项目根目录，PowerShell）

```powershell
# 重建库（含 5 家 + R&D 列）
.\.venv\Scripts\python.exe scripts\build_database.py --reset

# 生成同行比较与经营分析报告
.\.venv\Scripts\python.exe scripts\report_peer_comparison.py

# 全量测试
.\.venv\Scripts\python.exe -m pytest
```

**下次注意**

1. `financials` 现在 5 家 × 69 = 345 行；裸查仍必须带 `period_type`（lint 拦）；研发费用早期年份为空是披露现实，不填补。
2. 可比性闸门是硬闸门：加新公司前先跑 `build_database.py --reset`，闸门不过先查口径而不是放宽闸门。
3. 报告的"解释（待验证）"**不得**在第 6 周图表里升级成结论；引用本报告数字时连同"事实/计算"标注一起引用。
4. 五粮液 2025 营收 -54.55%、洋河 -33.47% 是源数据事实（非清洗错误）；写后续章节时可作"分化"论据，但原因解释仍需外部证据。
5. 第 6 周 Streamlit 直接复用 `financial_metrics` / `market_metrics` / 本报告的数据口径；页面须标注数据来源、更新时间与基准局限。

### 2026-12-18｜第 6 周：Streamlit 仪表盘（已完成）

**任务与目标**：5 页面仪表盘（公司概览/财务分析/同行对比/市场表现/策略研究占位）；侧边栏选公司和日期；图表标注单位、来源、更新时间；缺失数据提示、错误可读；计算逻辑放 `src/`，验收 `streamlit run app.py` 可运行、筛选能更新页面。

**完成步骤**

1. grill-me 两分支确认（均采纳推荐）：导航 = 计划书 `pages/` 多页应用；筛选 = 公司单选 + 日期区间（同行对比页固定全量 5 家）。
2. `src/ui/` 支撑层：`data.py`（读库装载 + `st.cache_data`，`db_path` 可注入便于单测）、`filters.py`（侧边栏组件，`session_state` 跨页共享、日期越界自动重置）、`charts.py`（Plotly 统一标题含单位 + 来源注脚 + **涨红跌绿**）。
3. `app.py` 入口（项目说明、数据与口径摘要、批次/构建时间）+ `pages/1_公司概览`（主数据/最新行情/指标快照）+ `2_财务分析`（年度/单季/TTM 切换、收入利润现金流研发费率、比率趋势、notes 明细表）+ `3_同行对比`（**复用第 5 周可比性闸门**、5 家指标与市场对比）+ `4_市场表现`（累计 vs 沪深300、回撤、滚动波动率、月/年收益）+ `5_策略研究`（占位 + 第 7 周计划与红线）。
4. 测试：`tests/test_ui_data.py`（临时库装载、指标含空值原因码、图表涨红跌绿/单位标题）+ `tests/test_ui_pages.py`（Streamlit **AppTest** 冒烟：6 个页面全部无异常；无本地数据自动跳过，纯克隆可跑）。
5. 实跑验证：全量 `pytest` 221 passed / 1 skipped；`python -m streamlit run app.py --server.headless` 启动后 HTTP 200。

**关键决策**

| 决策 | 结论 | 理由 |
|---|---|---|
| 导航 | `app.py` + `pages/` 多页（Streamlit 原生） | 对齐计划书目录；筛选状态 session_state 跨页 |
| 计算层 | 页面零公式，全部复用 `financial_metrics`/`market_metrics`/`comparability_gate` | 计划书"计算逻辑放 src/"；口径单一来源 |
| 空值展示 | 「—」+ notes 原因码明细表 | 缺失是口径规则结果，必须可解释 |
| 测试策略 | 单测用临时库；AppTest 冒烟用真实库但缺数据自动 skip | 不破坏"纯克隆可测试"，本地又有真机覆盖 |
| 配色 | 涨红跌绿 | A 股惯例（项目约定） |

**遇到的问题与处理**：① 换公司后日期区间可能越界 → `filters.py` 校验并重置；② 页面初版残留死代码与研发费率图未 ×100 → 冒烟前清理；③ AppTest 需要项目根在 `sys.path`（pytest `pythonpath=.` 已配，`python -m streamlit` 把 cwd 入路径，两者都通）。

**验收结果**

- `python -m streamlit run app.py` 可启动（headless 实测 HTTP 200）；5 页面 AppTest 全部无异常
- 侧边栏公司/日期筛选生效（session_state 跨页保持）；图表标题含单位、底部注脚含来源与口径；同行对比页显示"可比性闸门：通过"
- 测试：`pytest` → **221 passed, 1 skipped**（新增 10 项：装载 3、图表 1、AppTest 6）

**复现命令**（项目根目录，PowerShell）

```powershell
# 启动仪表盘（浏览器自动打开 http://localhost:8501）
.\.venv\Scripts\python.exe -m streamlit run app.py

# 全量测试（含页面冒烟）
.\.venv\Scripts\python.exe -m pytest
```

**下次注意**

1. 页面只做编排：新指标先落 `src/analysis/` + 口径文档 + 测试，再进页面；别在 pages/ 里写公式。
2. AppTest 冒烟测试依赖本地 `database/equity.db` 与指数快照（不入 Git），纯克隆环境自动跳过属预期。
3. 图表规范：标题带单位、注脚带来源、涨红跌绿；第 7 周回测页沿用同一套。
4. `st.cache_data` TTL 10 分钟：重建库后页面数字刷新最多延迟 10 分钟（或重启 Streamlit）。
5. 第 7 周做双均线回测时按 5_策略研究 页列出的红线执行（防未来函数、成本滑点、样本外、不宣称有效）。

### 2026-12-18｜第 7 周：基础回测——双均线（已完成）

**任务与目标**：双均线策略历史回测：明确信号与成交时点（防未来函数）、交易成本与滑点、与买入持有比较、样本外测试与参数敏感性；报告累计收益、年化收益、最大回撤、波动率、夏普、换手率、交易次数；不反复调参挑选历史最优后宣称有效。

**完成步骤**

1. grill-me 三分支确认（均采纳推荐）：成交 = 信号 T 日收盘、**T+1 日开盘**（qfq）；参数 = 主参 (5,20) 预先声明 + 网格 (5,20)/(10,30)/(10,60)/(20,60) 全表不选优 + 时间序 60/40 样本内外；成本 = 单边万 3 佣金 + 0.1% 滑点 + 0/1/2 倍敏感性。
2. `src/analysis/backtest.py`：SMA / 交叉信号 / 成交明细 / **乘法收益分解**（隔夜段×日内段−成本）/ 绩效汇总（复用 `market_metrics.max_drawdown` 与年化因子约定）。
3. `scripts/report_backtest.py` → `reports/backtest/backtest.md`：规则与成交时点表、主参 vs 买入持有、成交明细、样本内外、参数敏感性全表、成本敏感性、5 家对照、风险与红线。
4. `pages/5_策略研究.py`：占位页升级为真实结果（主参对比表 + 敏感性表 + 红线警告），沿用侧边栏筛选。
5. `tests/test_backtest.py`：8 项——SMA 手算、信号时点、收益分解手算、**防未来函数硬断言**（改掉 T+1 之后价格，T 日前收益逐日不变）、满仓零成本望远镜恒等式、成交/绩效手算、一键回测边界。

**关键决策**

| 决策 | 结论 | 理由 |
|---|---|---|
| 成交时点 | T 收盘信号 → T+1 开盘成交 | 隔一夜才成交，彻底杜绝"同一根 K 线的信号与价格"式未来函数 |
| 记账方式 | 乘法分解：隔夜段×日内段−成本 | 加法分解有交叉项、不望远镜；乘法在同仓位零成本时精确等于买入持有（手算可验） |
| 参数纪律 | 主参预声明 + 网格全表 + 不选优 | 计划书红线"不反复调参挑选历史最优后宣称有效" |
| 成本 | 万 3 + 0.1% 滑点，0/1/2 倍敏感性 | A 股量级合理；结果显示策略对成本敏感，如实披露 |

**遇到的问题与处理**：① 首版收益分解用加法，"满仓零成本=买入持有"恒等式不成立（差交叉项）→ 改乘法分解；② 手算用例索引用假日期被日期解析拦截 → 换 ISO 日期；③ 首日入场时点差异（策略 open₁ 入场 vs 买入持有 close₀ 基准）不是 bug，测试改为如实断言"首日单列 + 其后望远镜"。

**验收结果**

- 报告 `reports/backtest/backtest.md`：600519 主参 (5,20) 策略累计 **−30.50%** vs 买入持有 **−14.58%**（回撤 −52.44% vs −38.38%，77 次交易）——震荡市被成本磨损，**如实呈现、不美化、不宣称有效**
- 防未来函数硬断言通过；买入持有对照数字与第 4 周报告一致（−14.58%）；样本内外/网格/成本敏感性全表入报告
- 测试：`pytest` → **229 passed, 1 skipped**（新增 8 项）

**复现命令**（项目根目录，PowerShell）

```powershell
# 生成回测报告
.\.venv\Scripts\python.exe scripts\report_backtest.py

# 仪表盘第 5 页（策略研究）看交互版
.\.venv\Scripts\python.exe -m streamlit run app.py

# 全量测试
.\.venv\Scripts\python.exe -m pytest
```

**下次注意**

1. 任何回测改动先跑 `tests/test_backtest.py` 的防未来函数断言——它是策略可信度的地基。
2. 结论措辞红线：可以写"在本样本上策略跑输买入持有"，**不能**写"该策略有效/无效"的普适断言。
3. 参数网格是稳健性披露工具，不是选优清单；新增参数组要说明为何选它（如行业惯例），不是因为它回测好看。
4. 未含停牌/涨跌停无法成交/容量冲击——写进任何引用本回测的材料里。

### 2026-12-18｜第 8 周：测试、文档和作品集（已完成）

**任务与目标**：清调试代码、补 README（安装运行/架构图/截图）、数据来源与许可与已知限制、密钥与个人信息检查、项目复盘；顺带完成审计遗留的低优先级清理。

**完成步骤**

1. 审计遗留 5 项清理：README「数据源决策」陈旧行（财务数据已接入）、`requirements.txt` 头注释改为准确描述、删除 `financials_cleaning.py` 死代码 `gross_profit_cum`、`schema.sql` 补 `trade_calendar` 仅存交易日注释、`compute_financial_metrics` 同报告期余额加一致性断言（不一致报错，不再静默取首行）。
2. 调试代码清扫：全库无 TODO/FIXME/pdb/breakpoint 残留（`src/` 仅存 3 处故意的 stderr 警告）。
3. LICENSE（MIT）+ README：mermaid 架构总览、快速开始、仪表盘三页截图（`reports/figures/`）、数据来源/许可/已知限制、项目复盘。
4. 密钥与个人信息扫描：受控文件无命中（`.env.example` 仅占位注释）。
5. 截图：独立 headless Chrome + CDP 实拍三页（公司概览 / 同行对比 / 市场表现），逐张目检（指标卡、涨红跌绿、可比性闸门横幅、基准虚线均正确）。
6. 最终 `pytest` 全量通过。

**遇到的问题与处理**：① browser-use 附加运行中的 Chrome 触发「允许远程调试」授权框且秒过期 → 改为自启带 `--remote-debugging-port` 的独立 headless Chrome（自己启动的实例无需授权）再 `BU_CDP_URL` 附着；② 页面 slug 不带序号（`/同行对比` 而非 `/3_同行对比`），错误 slug 被 Streamlit 静默回退首页 → 截图前用 `h1` 文本校验导航成功；③ `capture_screenshot(path)` 才落盘，无参调用只返回状态串。

**验收结果**：遗留 5 项清零；调试残留清零；LICENSE/架构图/截图/许可与限制/复盘齐备；密钥扫描干净；`pytest` 全量通过；三页截图与页面实况一致。

**下次注意**：本项目按计划书八周全部完成。后续迭代方向见「项目复盘」节；低优先级清单已清空。
5. 第 8 周收尾：清调试代码、README 截图、数据许可与已知限制、密钥检查、项目复盘。

### 2026-12-18｜克隆验收与无数据页面守卫（已完成）

**任务与目标**：在全新克隆（无 `data/`、无 `equity.db`）里走一遍验收：干净 venv 安装依赖 → 全量测试 → `streamlit run app.py`，确认缺本地数据时是给提示还是直接崩。

**完成步骤**

1. `git clone` 到临时目录 → 确认 87 个受控文件，无 `data/`、无 `.db`、无 `.env`。
2. 新建 venv 安装 `requirements.txt`（沙箱内直连 PyPI 下载被限速，改用清华镜像装完；与依赖清单无关）→ 全部锁定版本解析成功，`akshare 1.17.94` 可正常导入。
3. `pytest`：主仓库 237 passed / 1 skipped；干净克隆 231 passed / 7 skipped（6 个 `test_ui_pages.py` 因无本地库跳过 + 1 个网络测试），总数与主仓库一致。
4. 干净克隆用 AppTest 跑 6 个页面 → **暴露缺陷**：5 个页面直接抛 `sqlite3` 原始异常（`no such table: companies/schema_meta`），同行对比页把原始 SQL 报错塞进 `st.error`；而且 `db.connect` 会顺手建出 0 字节的 `equity.db`。
5. 修复：`src/ui/data.py` 新增 `missing_local_data()`（只读检查库文件 / 表结构 / companies 行数 / 沪深300 快照，不创建文件）与 `require_local_data()`（页面顶部守卫：`st.error` 列缺失项 + 构建命令 + `st.stop()`）；`app.py` 与 5 个页面在 `set_page_config` 之后、侧边栏筛选之前调用。
6. 测试：`tests/test_ui_data.py` 新增 8 项（缺失检测且不建文件、就绪/空库判定、6 个页面无数据 AppTest 不抛异常且有提示）。
7. 克隆复测：6 个页面全部显示「本地数据未就绪」、无异常、不生成 `equity.db`；`streamlit run app.py` headless HTTP 200。

**关键决策**：守卫放在页面顶部而不是 `db.connect` 兜底——页面要能渲染出指引，也不能靠悄悄建空库掩盖缺数据；检测走 SQLite 只读 URI，缺数据时文件系统保持原样。

**验收结果**：干净克隆 `pip install` 一次成功；测试全绿（主仓库 237 passed / 1 skipped）；无数据时 Streamlit 给可执行指引、不再崩；有数据时 6 页 AppTest 仍全过。

**下次注意**：新增页面必须在 `st.set_page_config` 后调用 `uidata.require_local_data()`；改 `settings.DB_PATH` 或快照路径时同步检查该函数。

## 实施进度

- [x] 第 0 阶段：环境准备（Python / Git / VS Code / 虚拟环境 / 依赖 / 仓库）
- [x] 第 1 周：获取行情数据（AkShare 新浪日线 5 年，不复权 + 前复权快照，只读校验，数据字典）
- [x] 第 2 周：清洗、SQLite 和 SQL（cleaning.py → processed CSV → SQLite 5 表 → 11 条 SQL vs pandas 核对一致）
- [x] 第 3 周：财务指标（新浪三大报表 → financials 138 行 → 9 个指标 + 口径文档 + 真实数据报告 + pytest）
- [x] 第 4 周：市场表现与风险（qfq 收益/波动/回撤/滚动 + 沪深300 基准对比 + 口径文档 + 手工核对）
- [x] 第 5 周：同行比较和经营报告（4 家可比公司 + 研发费用率 + 可比性闸门 + 1,711 字报告，事实/计算/解释/假设分离）
- [x] 第 6 周：Streamlit 仪表盘（5 页面 + 侧边栏筛选 + 涨红跌绿图表 + AppTest 冒烟，计算逻辑全在 src/）
- [x] 第 7 周：基础回测（双均线、T+1 开盘成交防未来函数、成本滑点、样本内外、参数与成本敏感性、红线声明）
- [x] 第 8 周：测试、文档和作品集（遗留清理 + LICENSE + 架构图 + 截图 + 许可与限制 + 复盘 + 密钥检查）
- [x] 克隆验收：干净环境安装与测试复核 + 无本地数据时 6 页面缺失指引守卫（`require_local_data`）

## 数据来源、许可与已知限制

**数据来源**（全部经 AkShare 1.17.94 聚合的新浪财经公开接口，快照记录来源/接口/抓取时间/sha256/批次）：

| 数据 | 接口 | 用途 |
|---|---|---|
| A 股日线 | `stock_zh_a_daily` | prices 表（none/qfq 双口径） |
| 三大报表 | `stock_financial_report_sina` | financials 表（合并报表、累计值、元） |
| 指数日线 | `stock_zh_index_daily` | 沪深300 基准（独立快照，不进库） |
| 交易日历 | `tool_trade_date_hist_sina` | trade_calendar 表 |

**许可**：本仓库**代码**采用 [MIT License](LICENSE)。**数据**不在许可范围内——AkShare 聚合的公开接口数据仅供本地研究学习，
快照不入仓库；对外分享或商用前请自行核查新浪财经 / AkShare 的数据使用条款（软件许可证 ≠ 数据可自由转载）。

**已知限制**（详见各报告与 `docs/` 口径文档）：

1. 财务数据**只有合并报表**（新浪无母公司报表）、**无公告日期**——任何事件研究/回测不得把报告期末当信息可得日（前视偏差）。
2. 基准沪深300 是**价格指数**（不含分红），与个股 qfq 对比略偏向个股。
3. qfq 前复权按批次重算，**跨批次数字不可比**；引用数字须连同批次号。
4. 仅覆盖当前仍上市公司（幸存者偏差）；免费接口可能限流或变更字段（前科：东财接口、Yahoo）。
5. 回测未含停牌 / 涨跌停无法成交 / 资金容量冲击；历史表现不外推为未来收益。
6. 2019 年财务指标部分为空（缺 2018 基期）属口径规则，`notes` 列可查原因码；空 ≠ 0。

## 项目复盘（第 8 周）

**交付**：可本地运行的 Streamlit 仪表盘（5 页面）＋ 完整 README ＋ 经营分析报告（`reports/peer_comparison/`）＋
数据字典与指标口径文档 ＋ 230 项测试 ＋ 六份数据/分析报告（validation / sql_checks / financial_metrics / market_metrics / peer_comparison / backtest）。

**做得好的**：① 口径文档与测试先行——每个指标都有公式/单位/来源/限制与手算样例，第 4 周审计能在不动代码的情况下逐项复算；
② 「只读校验 → 确定性清洗 → 入库」分层 + 快照 sha256/批次，任何数字可回溯；
③ 红线意识——报告区分事实/计算/解释/假设，回测不选参不宣称有效；
④ 第 4 周插入的独立审计堵掉了两个"看起来对"的隐患（快照静默缩水、口径混用）。

**踩坑与教训**（详见任务记录）：AkShare 版本锁 1.17.94（curl_cffi 被应用控制策略拦）；季末日期不能 `-DateOffset(months=3)`；
回测收益必须**乘法**分解；pytest 静默汇总要用 `-o addopts=`；git push 两个坑（先 cd、代理要开着）；对比先对齐时间轴。

**未尽事项与后续方向**：低优先级清理已随第 8 周完成；后续可做——全收益指数基准、公告日期对齐（tushare/巨潮）、
更多行业标的、杜邦分解、Streamlit 部署上线、第 5 周报告「待验证问题」列表逐项验证。

## 风险与质量控制

- 免费数据源可能限流、变更字段或不完整；记录来源、抓取时间并保留原始快照。
- 财务指标口径可能不同；优先用原始财报字段并明确公式。
- 只研究当前仍上市公司可能产生幸存者偏差。
- 回测不得使用当时尚未公开的财务数据或未来价格。
- 交易成本、滑点、停牌、涨跌停会影响结果。
- AI 可能编造数字、经营原因和接口参数；关键数据回到原始来源核对。
- 软件许可证不等于数据可自由转载，需分别检查。

## 免责声明

本项目用于学习和作品展示，不构成任何投资建议。
