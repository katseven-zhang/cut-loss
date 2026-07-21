# cut-loss

一个本地运行的 A 股研究台，把自选股复盘、板块观察、条件筛选、单股深度和 AI 解读合并到一个网页里。不做自动交易，不把数据缺失解读成方向。

> 软件原中文名"A 股研究台"，GitHub 仓库英文名 `cut-loss`（截亏 — trader 标准术语）。

## 一键启动

Windows：双击根目录的 **`启动股票研究台.bat`**，浏览器自动打开 <http://127.0.0.1:8765/>。若 8765 已被占用，程序会自动尝试 8766–8784。要求 **Python 3.10+**，无第三方依赖。

关闭服务：双击 `关闭股票研究台.bat`。

## 支持的功能

### 网页侧（6 个标签页）

| 标签 | 功能 |
|---|---|
| 总览 | 看数据完整性、最近报告、运行一键任务 |
| 股票池 | 板块 + 股票增删改；行内分析、编辑、删除 |
| 选股筛选 | 按板块或关键词筛出自选股，勾选后批量分析 |
| 个股分析 | 输入 6 位代码做多周期深度分析 |
| 报告与任务 | 实时进度（阶段、百分比、耗时、日志）、停止任务、按日期/类型/数据依据打开报告、删除旧报告 |
| 系统校验 | 检查股票池完整性、分析内核、模板、报告目录、Python 环境 |

### 报告侧（5 类）

| 报告 | 内容 |
|---|---|
| `daily_review.html`（盘后复盘） | 5 大指数、跨市场联动（纳指/标普/费半/黄金/原油/汇率）、重点 ETF、板块阶段、筹码结构、自选股涨跌榜、AI 复盘解读（M3）、重大事件溯源（M3 筛选+解读） |
| `sector_recommend.html`（板块观察） | 当日涨幅+主力净流入均达标的板块清单 |
| `quant_validation.html`（股票池筛选） | 技术 40 + 资金 35 + 估值 25 三维评分排序 |
| `deep_股票代码.html`（个股深度） | 多周期 K 线、数据质量、参考位、情景条件 |
| `theme_hbm.html`（HBM 静态资料） | 历史专题资料，不能当实时行情用 |

报告位于 `reports/YYYY-MM-DD/`，网页里直接点开。

### 数据维度

- **指数**：上证、深证、创业板、科创 50、沪深 300
- **跨市场**：纳指、标普、道琼、日经、恒生 + 黄金、原油、离岸人民币（新浪 int_/hf_/fx_ 接口）
- **重点 ETF**：宽基（沪深 300/中证 500/科创 50/创业板/中证 1000）+ 行业（半导体/医药/恒生科技/纳指/标普）
- **板块**：今日涨跌幅 + 5日/20日 K 线（东财为主，回退新浪）+ 自动阶段判断（主升浪/退潮/超跌反弹/高位分歧/震荡）
- **筹码**：东财 datacenter 股东户数变化（收敛榜+发散榜）
- **个股行情**：实时价/涨跌/资金流/日线/60 分钟线/周线/月线，多源回退（东财 → 腾讯 → 新浪 → 搜狐）

### AI 解读（可选，需要 LLM Key）

读 `config.yaml` 的 `llm` 块调 MiniMax M3：

- **AI 复盘解读**：基于当天数据写"今日一句话/大盘定调/板块阶段/资金面/自选股焦点/明日观察/风险提示"六段
- **重大事件溯源**：抓新浪财经 7×24 快讯（200 条），M3 筛 Top 10 + 每条写"时间/核心/影响/关联"
- **失败自动降级**：LLM 不可用时，基础报告照常生成

填 key 后即可启用，未填时所有 AI 板块自动跳过。

### 数据源回退顺序

- 实时行情：东方财富 → 腾讯 → 新浪
- 60 分钟 K 线：东方财富 → 腾讯 → 新浪
- 日 K 线：东方财富 → 腾讯 → 新浪 → 搜狐
- 周/月 K 线：东方财富 → 腾讯 → 搜狐日线聚合
- 资金流：东方财富 → 新浪（口径不同，报告里标记）
- 指数：东方财富 → 腾讯批量接口（深财）
- 跨市场：新浪 int_/hf_/fx_

程序只在上一来源失败时切换，并在报告中保留实际来源和具体错误。搜狐聚合周/月线仅作为最后回退，不会与同一次分析中的其他来源悄悄拼接成一条 K 线。

## 数据质量闸门

报告顶部会先显示完整性状态：

- `READY`：核心数据完整，可以做条件筛选，不代表可以买入
- `CAUTION`：盘中 K 线或辅助数据不完整，仅核对已得到的事实
- `NO_DATA / NO_TRADE`：停用方向、排序和条件情景
- `NA`：量化指标覆盖不足 80%，不分层，不得按 0 分理解为看空

板块"主力资金"是数据商口径的净额线索，不能证明机构身份。排名、L4/L3 标签和条件情景都不是胜率。

## 命令行

```powershell
python app.py --no-browser
python python/deep_analysis.py 600519 --profile conservative
python skills/stock-daily-review/scripts/main.py
python skills/stock-sector-recommend/scripts/main.py --sector-type both
python skills/stock-quant-validation/scripts/main.py --codes 600519,000001
python skills/stock-theme-analysis/scripts/main.py --theme hbm
```

实时脚本不允许用 `--date` 伪造历史报告日期。历史回放需要独立的历史行情数据集，当前版本未实现。

## 配置 LLM

复制 `config.example.yaml` 为 `config.yaml`，填入 `llm.api_key`：

```yaml
llm:
  base_url: "https://api.minimaxi.com/v1"   # 国内用户
  model: "MiniMax-M3"
  api_key: ""                                # ← 填你的订阅 Key
  temperature: 0.3
  max_tokens: 8000
  timeout: 120
```

Key 获取：https://platform.minimaxi.com/ → Token Plan → 订阅 Key（`sk-cp-` 前缀）。`config.yaml` 已在 `.gitignore` 中，**不会被推到 GitHub**。

## 验证

```powershell
python -m unittest discover -s tests -v
python -m unittest discover -s vendor/ashare-analysis/tests -v
python -m compileall -q app.py python skills vendor/ashare-analysis/scripts
```

## 风险声明

本工具仅供研究和教育参考，不构成证券投资咨询、收益承诺或交易指令。A 股实行 T+1，涨跌停、停牌、流动性、跳空和滑点都可能导致计划无法成交。投资决策和损失由使用者自行承担。