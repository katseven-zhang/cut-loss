# AGENTS.md — how ANY agent should use this tool

Harness-neutral guide (Claude Code, Codex, OpenClaw, Hermes, cron, bare shell).
`SKILL.md` is a cross-agent standard; the same folder auto-discovers in every
harness that supports it — only the install dir differs. The Python is not
Claude-specific.

## What it is
Live **China A-share (沪深北) stock** long/short analysis. Pure Python 3 stdlib,
no deps, no API keys. Data from public 东方财富(Eastmoney), 腾讯(Tencent), 新浪(Sina) and 搜狐(Sohu) endpoints.
**This is stocks(股票), NOT crypto — for perps use `crypto-perp-analysis`.**

## ⛔ SETUP = NONE — do not invent requirements
No API key. No pip install. The code uses `urllib` (stdlib). Never ask the user
for a key. Empty data = network/geo/风控限流, not auth. Your only job is to RUN it.

## Run it
```bash
python3 scripts/analyze.py 600519       # 或 sh600519 / 000001 / 300750
python3 scripts/analyze.py 600519 --profile balanced
python3 scripts/backtest.py decisions.csv --profile balanced
python3 scripts/analyze.py --help
```
(Windows: `python` instead of `python3`.) Multi-source: 东财优先，行情/K线可回退腾讯，
部分 K 线与资金流可回退新浪，日/周/月 K 线可最终回退搜狐并保留真实来源。`--profile` 默认 `balanced`；三档
`conservative/balanced/active` 使用 `2/1/1` 根日线收盘确认、相对用户风险上限
`50%/75%/100%` 和最低信号强度 `3/1/0.25`，不替代理或用户作出决策。

`backtest.py` 用本地 OHLC 决策日志回放价格执行层，处理跳空、逐 K 收盘盯市回撤、T+1 一根 bar 近似及可选涨跌停约束；期末未成交持仓保留为 `open_position`。它不是完整因子验证，不能用来证明策略或信号的有效性。

## The hard rule: data integrity and decision boundary
Never invent a number; failed sources must be identified. Read `data_quality.status` and
`can_form_direction` first. `CAUTION` may use the prior closed bar while exposing the currently
forming bar. If status is `NO_TRADE`, explain usable facts, `reference_levels`, missing inputs
and errors, but do not create a directional plan from them; JSON deliberately sets `bias=null`
and `candidates=[]`. Core failure still emits the same versioned JSON before a non-zero exit.

## Reading the numbers (rubric)
- 主力资金流: 净流入偏多/净流出偏空是线索，不是对机构身份的确认。涨跌停: 封涨停买不进/封跌停卖不出。
- 量价: 涨+放量健康 / 跌+放量出货。均线与现价相对MA20都只是趋势观察线索。MACD金叉多/死叉空。RSI<30超卖/>70超买。
- 换手>15%过热(游资)。仅在60分/日/周/月数据均完整时，才可描述多周期同向或分歧；同向不代表胜率，数据缺失时不宣称共振。

## Scan means watchlist, not a verdict
`scan.py [N]` cross-references 主力资金流排行 and 今日龙虎榜 to produce an observation
list. Its matches, labels, and席位信息 do not establish institutional participation, a
"strong stock" conclusion, or a recommendation. Use `analyze.py <代码>` to inspect a
candidate, then honor `data_quality` / `NO_TRADE` before discussing scenarios.

## Always
技术分析, **非投资建议**。**A股T+1**(当日买次日卖)、**涨跌停板**(封板买不进/卖不出)必须提醒。
控制仓位。数据为快照(盘中实时/盘后收盘)。候选情景不是承诺胜率或交易结论。
