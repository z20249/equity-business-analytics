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

原计划是「先用 yfinance 跑通一家海外上市公司，再增加 AkShare 作为 A 股适配器」。实际选择 A 股标的后，节奏调整为：

- **行情数据**：yfinance 可获取 A 股日线（`600519.SS`），但**当前本机配置下被 Yahoo 持续限流**（详见「已知环境问题」），第 1 周大概率需要改用 AkShare；
- **财务数据**：yfinance 对 A 股财报字段缺失严重、口径不一致，**第 2–3 周需提前引入 AkShare** 取财报，不能等到原计划的「跑通海外公司之后」；
- 原始数据一律保留快照，记录来源、抓取时间与字段口径，不静默填充缺失值。

## 技术栈

| 环节 | 工具 |
|---|---|
| 开发 | Windows + VS Code |
| 版本管理 | Git + GitHub |
| 数据处理 | Python 3.12、pandas、NumPy |
| 数据库 | SQLite、SQLAlchemy 2.0 |
| 行情数据 | yfinance（行情）；AkShare（财报，待接入） |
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

### yfinance 限流

`curl_cffi` 的 C 扩展被拦截后，yfinance 退化为普通 requests，Yahoo 返回：

```text
YFRateLimitError: Too Many Requests. Rate limited. Try after a while.
```

连续重试 3 次（间隔 8 秒）仍全部失败。**这不是偶发抖动，是当前配置的稳定状态。**

第 1 周抓行情数据前必须先解决，可选方案（按推荐顺序）：

1. **改用 AkShare 取 A 股行情**——AkShare 的 A 股数据来自国内公开接口，不走 Yahoo，无此问题，且本项目本来就计划在第 2–3 周引入 AkShare；
2. 等待更长时间后重试 yfinance，同时实现重试退避与本地缓存；
3. 申请带 API Key 的数据源（如 Tushare），稳定性最好但需注册。

**不要**为了用 yfinance 而去解除 `curl_cffi` 的拦截。

### pandas 3.x

本项目使用 pandas 3.1.2。pandas 3 相对 2.x 有破坏性变更（如 Copy-on-Write 强制生效、字符串 dtype 变化），参考网上 2.x 教程时需注意差异。

## 目录结构

第 0 阶段只建立最小可运行结构，功能增加后再拆分模块。

```text
equity-business-analytics/
├─ README.md
├─ requirements.txt
├─ .gitignore
├─ .env.example
└─ .venv/                # 不提交
```

## 实施进度

- [x] 第 0 阶段：环境准备（Python / Git / VS Code / 虚拟环境 / 依赖 / 仓库）
- [ ] 第 1 周：获取行情数据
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
