# ashare-analysis

A [Claude Code](https://claude.com/claude-code) **Skill** (also works in Codex /
OpenClaw / Hermes / bare terminal) for **China A-share (沪深北) stock** long/short
analysis — with concrete entry / stop / target scenarios. Built to stop agents
**hallucinating prices/indicators**: every number comes from a fetch script, and
failed sources are reported instead of invented.

> This is **stocks (股票)**. For crypto perpetuals see **crypto-perp-analysis**.

## What it does
- **实时行情** — 价/涨跌幅/振幅/换手/量比/PE/PB/成交额/涨停跌停 (东财, 腾讯回退)
- **多周期观察** — 指标只使用最近已收盘 K；当前形成中的60分 / 日 / 周 / 月 K 会保留时间、来源与 closed 状态，不冒充完整确认
- **资金流** ⭐ — 超大单/大单/中单/小单净流入 + 近5日趋势（东财优先，新浪口径回退）
- **技术面** — MA5/10/20/60、MACD、RSI、BOLL、ATR、量价
- **数据质量与情景** — `READY` / `CAUTION` / `NO_TRADE` 明确分层；`NO_TRADE` 时停用方向、仓位许可和可执行候选，只保留事实与参考位
- **A股规则** — T+1、涨跌停板会纳入候选情景与风险提示

Works for any 沪深北 code (600519 / 000001 / 300750 / 688xxx / 8xxxxx / 920xxx…).

## Tools (`scripts/`)
| Script | Purpose |
|---|---|
| `analyze.py <代码> [--profile conservative\|balanced\|active]` | 个股详细分析 (主要工具)：事实、数据质量与候选情景 |
| `scan.py [N]` | 全市场扫描: 主力资金流排行 × 今日龙虎榜（观察列表） |
| `backtest.py <本地OHLC决策日志>` | 本地 OHLC 决策日志的价格执行层回放（非完整因子验证） |
| `ashare_core.py` | 共享库 (取数+指标+打标). Not run directly. |

```bash
python3 scripts/analyze.py 600519 --profile balanced  # 个股深度；默认 balanced
python3 scripts/scan.py 15                           # 龙虎榜+资金流观察列表
python3 scripts/backtest.py decisions.csv            # 本地 OHLC 决策日志执行回放
```
- **Python stdlib only** — no deps, no API keys. Data: public 东方财富 + 腾讯 + 新浪 REST.
- 东财风控限流时自动回退腾讯; 被墙用 `HTTPS_PROXY=http://<proxy>:<port>`.
- `--profile` 可选 `conservative` / `balanced` / `active`，默认 `balanced`。三档分别使用 `2/1/1` 根日线收盘确认、用户自定风险上限的 `50%/75%/100%`，以及 `3/1/0.25` 的最低启发式信号强度；这些只控制候选生成，不替用户或模型作决定。
- `backtest.py` 只回放已记录决策在 OHLC 价格上的执行：下一根开盘尝试成交、跳空止损按开盘、逐 K 收盘盯市回撤，并在提供涨跌停字段时模拟封板禁入/禁出与 T+1 一根 bar 近似。期末无法成交的持仓保留为 `open_position`；它不是完整因子验证或收益能力证明。

`analyze.py` 最后始终输出带 `schema_version` 的 JSON。核心失败也会先输出 JSON 再以非零状态退出。稳定顶层字段包括 `asset_class`、`instrument`、`as_of`、`profile`、`data_quality`、`can_form_direction`、`can_size`、`reference_levels` 和 `candidates`；`NO_TRADE` 时 `bias=null` 且 `candidates=[]`。

## Install (Claude Code / Codex / OpenClaw / Hermes)
`SKILL.md` is a cross-agent standard — same folder, different dir per harness:

| Harness | Skill dir | Install |
|---|---|---|
| Claude Code | `~/.claude/skills/` | `bash install.sh claude` |
| Codex CLI | `~/.codex/skills/` | `bash install.sh codex` |
| OpenClaw | `~/.openclaw/skills/` | `bash install.sh openclaw` |
| Hermes | `~/.hermes/skills/` | `bash install.sh hermes` |

```bash
# clone first so the installer can be inspected before execution:
git clone --depth 1 https://github.com/kim1232aa/ashare-analysis.git
cd ashare-analysis
bash install.sh auto
# or all at once: bash install.sh all
```
Restart the agent after install so it discovers the skill. Or **just run the
script directly** — it needs no harness at all.

## Disclaimer
技术分析, **非投资建议**。**A股 T+1**(当日买入次日才可卖) 与 **涨跌停板** 有实际约束；
低时间级别噪音大，务必带止损/控制仓位。数据为实时快照，价格随时变动。`NO_TRADE` 时不应基于该次输出形成方向判断；`CAUTION` 表示当前形成中的 K 或辅助来源缺失，但方向只基于上一已收盘 K。候选情景与 R:R 都不是承诺胜率或交易结论。

## License
MIT
