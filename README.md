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

- **行情数据**：yfinance 可获取 A 股日线（`600519.SS`），但**免费接口存在限流**，需实现重试与本地缓存；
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

**SQLAlchemy 2.1.x 无法导入**：其 C 扩展 `_cache_key_cy.pyd` 在本机被 Windows 应用程序控制策略拦截，报错
`ImportError: DLL load failed while importing _cache_key_cy: 应用程序控制策略已阻止此文件`。
SQLAlchemy 2.1 已移除 `DISABLE_SQLALCHEMY_CEXT` 开关，无纯 Python 回退路径。
**解决方案**：锁定 `SQLAlchemy==2.0.59`（该版本无此 C 扩展），已在 `requirements.txt` 中固定。

**pandas 3.x**：本项目使用 pandas 3.1.2。pandas 3 相对 2.x 有破坏性变更（如 Copy-on-Write 强制生效、字符串 dtype 变化），参考网上 2.x 教程时需注意差异。

**yfinance 限流**：Yahoo 接口会返回 `YFRateLimitError: Too Many Requests`。抓数代码必须实现重试与退避，并把原始数据落盘到 `data/raw/`，避免重复请求。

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
