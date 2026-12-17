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
| 财务数据 | AkShare（待第 2–3 周接入） | 待接入 |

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
├─ requirements.txt
├─ pytest.ini
├─ .gitignore
├─ .env.example
├─ config/
│  └─ settings.py              # 路径常量 + 公司主数据（600519 research / 000858 peer）
├─ scripts/
│  ├─ fetch_market_data.py     # 第 1 周：抓原始快照 + 校验
│  ├─ build_database.py        # 第 2 周：清洗 raw → processed CSV → 重建 SQLite（一键）
│  └─ verify_sql.py            # 第 2 周：11 条 SQL vs pandas 独立实现逐条核对
├─ src/
│  └─ data/
│     ├─ market_provider.py    # AkShare 新浪日线/交易日历适配，失败重试、不造假数据
│     ├─ validation.py         # 行情只读校验（含交易日历判定）
│     └─ cleaning.py           # 第 2 周：确定性清洗（统一日期/代码/类型、去重、不填补）
├─ database/
│  ├─ schema.sql               # 5 张表：companies / prices / financials / trade_calendar / schema_meta
│  ├─ db.py                    # 连接、init_db(reset)、批量加载、query_df、命名 SQL 解析
│  ├─ queries/
│  │  └─ week2_practice.sql    # 11 条练习 SQL（-- name: 分隔）
│  └─ equity.db                # 生成物，不入 Git
├─ tests/
│  ├─ test_market_provider.py / test_validation.py   # 第 1 周离线单测
│  ├─ test_cleaning.py         # 第 2 周：清洗规则
│  ├─ test_database.py         # 第 2 周：建表 / 约束 / 可重复初始化
│  ├─ test_sql_queries.py      # 第 2 周：内存合成库验证每条 SQL 语义
│  └─ test_integration_akshare.py  # 真实网络测试，默认跳过
├─ docs/
│  └─ data_dictionary.md       # 数据字典（字段/单位/复权/校验/清洗/表结构/SQL 核对）
├─ reports/
│  ├─ validation/              # 行情校验报告（入 Git）
│  └─ sql_checks/              # SQL vs pandas 核对报告（入 Git）
├─ data/                       # 不入 Git
│  ├─ raw/<代码>/              # 带时间戳的原始快照 CSV + meta.json
│  ├─ processed/<代码>/        # 清洗后的标准长表 CSV + trade_calendar.csv
│  └─ sample/                  # 公开演示数据（确认许可后才放）
└─ .venv/                      # 不提交
```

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

## 实施进度

- [x] 第 0 阶段：环境准备（Python / Git / VS Code / 虚拟环境 / 依赖 / 仓库）
- [x] 第 1 周：获取行情数据（AkShare 新浪日线 5 年，不复权 + 前复权快照，只读校验，数据字典）
- [x] 第 2 周：清洗、SQLite 和 SQL（cleaning.py → processed CSV → SQLite 5 表 → 11 条 SQL vs pandas 核对一致）
- [ ] 第 3 周：财务指标
- [ ] 第 4 周：市场表现与风险
- [ ] 第 5 周：同行比较和经营报告
- [ ] 第 6 周：Streamlit 仪表盘
- [ ] 第 7 周：基础回测（可选）
- [ ] 第 8 周：测试、文档和作品集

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
