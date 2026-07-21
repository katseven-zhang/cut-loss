---
name: ashare-analysis
description: >-
  A股(沪深北)个股多空分析 / China A-share stock long-short analysis. Fetches REAL
  live data (Eastmoney primary, Tencent/Sina/Sohu fallback) and outputs a fact-first
  long/short readout with data quality and candidate entry/stop/target scenarios.
  Covers: 实时行情
  (价/涨跌/换手/量比/PE/PB/涨跌停), 多周期共振(60分/日/周/月), 主力资金流(超大/大/中/小单),
  技术面(MA5/10/20/60·MACD·RSI·BOLL·ATR), 量价, T+1与涨跌停板规则. Use when the user
  asks about 股票/个股/A股/沪深/行情/走势/多空分析/主力资金/龙虎榜/北向资金, a read on a
  stock by code (600519 / 000001 / 300750 / sh600519) or name. NOT crypto — for
  perps use crypto-perp-analysis.
---

# A股个股多空分析 (China A-share)

Turns live A-share data into an actionable long/short read. Same anti-hallucination
ethos as any real-data skill: every number comes from the fetch script; failed
sources are reported, never invented. **This is股票(stocks), not虚拟货币(crypto).**

## Iron rules (do not break)

0. **SETUP = NONE. No API key, no pip install.** Python 3 stdlib (`urllib`) only,
   over PUBLIC 东方财富(Eastmoney) + 腾讯(Tencent) endpoints. **NEVER ask the user
   for a key/token — none exists.** If data won't load it is network/geo/风控限流,
   not auth → retry, or use `HTTPS_PROXY`. Just run the script.
1. **NEVER write a number the script didn't output.** No made-up 价/RSI/资金流/支撑压力.
   If `errors[]` is non-empty (e.g. 东财限流), say which source failed; the script
   auto-falls back across 东财/腾讯/新浪/搜狐 and keeps the actual `source` and failure reason; never describe
   a fallback value as if it came from Eastmoney.
2. **先看 `data_quality`。** `READY` 表示所需已收盘周期完整；`CAUTION` 表示当前 K
   仍在形成或辅助源缺失，指标仍只使用上一已收盘 K；`NO_TRADE` 时 `can_form_direction=false`，
   不生成方向判断、仓位许可或候选，只列事实、参考位、缺失项与 `errors[]`。
3. **脚本给事实和候选情景，保留用户判断。** 可以提炼与用户问题相关的字段、说明不确定性，
   但绝不补造数字，也不把任一候选情景表述为必然应执行的方案。
4. **A股规则必须体现**：T+1(当日买入次日才可卖·隔夜跳空风险)、涨跌停板(封板买不进/卖不出)。
   非投资建议·务必控制仓位。
5. **Reply in the user's language** (中文/日本語 — never English).
6. Data is a snapshot (盘中实时/盘后为当日收盘). A股交易时段: 9:30-11:30,13:00-15:00(工作日)。

## Step 1 — Fetch real data (mandatory first action)

```bash
python3 <skill_dir>/scripts/analyze.py <代码> [--profile conservative|balanced|active]
# 600519 / sh600519 / 000001 / 300750 (默认 600519). Windows 用 `python`.
```
- `--profile` 默认 `balanced`；`conservative/balanced/active` 分别使用 `2/1/1` 根日线
  收盘确认、用户自定风险上限的 `50%/75%/100%`，最低启发式信号强度为 `3/1/0.25`。
  它们只决定是否形成条件候选及其确认文案，不替用户或模型作出交易决定。
- Multi-timeframe(60分/日/周/月) + 技术 + 主力资金流 都在一次调用里, 无需多跑。
- 资金流与 K 线均保留实际来源；新浪资金流与东财口径不同，只作降级背景。

输出真实数据报告和带 `schema_version` 的 JSON。核心失败也会在非零退出前输出 JSON。
先读取 `data_quality.status`、`can_form_direction`、`reference_levels` 和 `candidates`；
`NO_TRADE` 时 `bias=null`、`candidates=[]`，不得从参考位自行恢复方向计划。

## Step 2 — Interpret (rubric; the script already tags these)

- **涨跌停状态**: 封涨停=极强(次日博弈,但买不进) / 逼近涨停=强 / 封跌停=极弱。距板越近越关键。
- **主力资金流**: 净流入/净流出是公开口径下的偏多/偏空线索；看今日+近5日趋势，不能仅凭分单名称确认参与者身份。
- **量价**: 涨+放量(量比>1.2)=健康 / 涨+缩量=乏力 / 跌+放量=出货 / 跌+缩量=抛压不重。
- **均线排列**: MA5>10>20>60 是多头排列线索；现价相对 MA20 只是趋势观察之一，不是单独的决策依据。
- **MACD**: 金叉/多头(水上强) vs 死叉/空头(水下弱)。**RSI**: <30超卖/>70超买。**BOLL**: 触上轨超买/下轨超卖。
- **换手率**: >15%过热(游资博弈,双刃) / 3-10%活跃 / <1%清淡。**量比**: >1放量。
- **多周期**: 仅在60分/日/周/月数据均完整时，才可描述同向或分歧；同向只是一致性线索，不代表胜率。数据缺失时不宣称共振。
- **PE/PB**: 估值参考(短线权重低)。

这些是解释事实的线索，不是机械决策树。数据完整时，多周期一致性可用于组织候选情景，但不代表胜率；
结构可帮助标出观察价位。不同 profile 只改变确认门槛与风险偏好，不消除不确定性。

## Step 3 — Output (in user's language)

1. 先报告 `data_quality`；若为 `NO_TRADE`，只说明事实、参考位、缺口和重试/补数路径，不给方向性交易方案。
2. 对可用数据提炼与问题有关的**事实**（价格、指标、资金流、关键位及其时间戳），可压缩或重排脚本输出，
   但不得遗漏会改变结论的数据质量限制。
3. **给出候选情景而非单一操作结论**：分别写明触发条件、失效条件、风险与待确认信息；说明
   profile（默认 `balanced`）只是风险偏好视角。不要称脚本或自己“已决定”买卖。
4. **必带**: T+1 & 涨跌停 提醒 · 非投资建议 · 控仓位。offer 换周期(analyze.py <代码>) 或盯盘。

## 全市场观察列表 (扫描)

```bash
python3 <skill_dir>/scripts/scan.py [N]      # 默认15
```
拉 **主力资金流排行**(东财clist) × **今日龙虎榜全表**(datacenter)，形成当日观察列表：资金流TOP、
今日龙虎榜涨幅记录及其交叉项。它们是公开数据筛选结果，**不等同于机构确认、强势结论或买卖推荐**；
席位/分单标签也不能单独证明资金主体。若资金流或龙虎榜来源缺失，保留该项缺失，不以另一榜单替代。发现标的后用
`analyze.py <代码>` 深入，并核对 `data_quality`；`NO_TRADE` 时不据此采取行动。涨停/龙虎榜多为高波动博弈，提醒控仓位。

## 本地 OHLC 执行层回放（非完整因子验证）

```bash
python3 <skill_dir>/scripts/backtest.py <本地OHLC决策日志.csv|json|jsonl> [--profile conservative|balanced|active]
```

`backtest.py` 只对已记录的本地 OHLC 决策日志做价格执行层回放（下一根 K 开盘、跳空、成本、逐 K 盯市回撤、T+1 与可选涨跌停字段）；期末无法成交的持仓不会伪造平仓，而是保留为 `open_position`；
它不构成完整因子验证，也不能证明信号有效或未来收益。

## Not on Claude Code?
Works in Codex/OpenClaw/Hermes too (SKILL.md standard). Or just run the script —
it needs no harness. See AGENTS.md. 脚本输出应被视为可核对的事实与候选情景，并按用户问题说明其限制。
