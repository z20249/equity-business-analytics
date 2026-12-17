# Equity & Business Analytics Workbench

上市公司经营分析与量化研究平台。输入一家上市公司代码，完成行情与财务数据的导入、清洗、存储、财务指标计算、同行比较、市场风险分析、基础历史回测，并通过 Streamlit 展示结果。

> **项目性质**：这是数据分析和经营研究项目，用于 MBA 学习和求职作品集。
> **不是**专业量化交易系统。第一版不连接真实证券账户、不接实盘接口、不做高频交易、不承诺任何策略收益。回测仅用于学习。

## 研究标的

| 角色 | 公司 | 代码 |
|---|---|---|
| 研究公司 | 贵州茅台 | 600519.SS |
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
| 数据库 | SQLite、SQLAlchemy 2.0 |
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
├─ config/                     # 第 2 周起
├─ scripts/
│  └─ fetch_market_data.py     # 第 1 周：抓取原始快照 + 调校验 + 出报告
├─ src/
│  └─ data/
│     ├─ market_provider.py    # AkShare 新浪日线/交易日历适配，失败重试、不造假数据
│     └─ validation.py         # 行情只读校验（含交易日历判定）
├─ tests/
│  ├─ test_market_provider.py  # 离线单测（假 akshare）
│  ├─ test_validation.py       # 离线单测（合成数据）
│  └─ test_integration_akshare.py  # 真实网络测试，默认跳过
├─ docs/
│  └─ data_dictionary.md       # 数据字典（字段/单位/频率/来源/口径/校验结论）
├─ reports/
│  └─ validation/              # 校验报告 md + json（入 Git）
├─ data/                       # 不入 Git
│  ├─ raw/600519/              # 带时间戳的原始快照 CSV + meta.json
│  └─ sample/                  # 公开演示数据（确认许可后才放）
└─ .venv/                      # 不提交
```

## 第 1 周：获取行情数据

```powershell
# 抓取贵州茅台近 5 年日线（不复权 + 前复权各一份快照），并自动校验
.\.venv\Scripts\python.exe scripts\fetch_market_data.py --symbol 600519 --years 5

# 运行离线测试（真实网络测试默认跳过）
.\.venv\Scripts\python.exe -m pytest
```

产物（批次 `20261217T150614`）：

- `data/raw/600519/600519_none_*.csv` / `.meta.json` —— 不复权原始快照，1211 行，2021-12-17 ~ 2026-12-16
- `data/raw/600519/600519_qfq_*.csv` / `.meta.json` —— 前复权原始快照，1211 行
- `reports/validation/600519_*_*.validation.md/.json` —— 只读校验报告
- `docs/data_dictionary.md` —— 字段、单位、复权口径、meta 字段、校验规则

校验结果：**error = 0，warning = 1**（2026-12-17 为交易日但新浪当日行情未发布，最新到 12-16），无重复日期、无缺失值、无 OHLC 违例；节假日休市缺口已由交易日历确认非缺失。详见数据字典第 4 节。

## 实施进度

- [x] 第 0 阶段：环境准备（Python / Git / VS Code / 虚拟环境 / 依赖 / 仓库）
- [x] 第 1 周：获取行情数据（AkShare 新浪日线 5 年，不复权 + 前复权快照，只读校验，数据字典）
- [ ] 第 2 周：清洗、SQLite 和 SQL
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
