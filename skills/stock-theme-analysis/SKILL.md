---
name: stock-theme-analysis
description: >-
  A股主题深度研究 skill。基于 themes/{name}.yaml 中的产业链+候选标的结构化数据，
  生成 HBM 瓶颈猎手方法论风格的 HTML 深度报告。包含产业链图谱、候选标的卡片、三道闸门检验、入场时机汇总。
  Use when the user asks: 主题研究 / 行业深度 / HBM / 半导体 / 光模块 / 储能 / 产业链分析。
---

# stock-theme-analysis — A股主题深度研究

## 用途

按"瓶颈猎手方法论"产出主题深度报告（参考 HBM 样本）：
- 产业链图谱（上游/中游/下游 + 瓶颈标注）
- 候选标的卡片（沪深主板，过滤 300/688/8/920）
- 三道闸门检验（真瓶颈 / 前机构 / 便宜+去风险）
- 入场时机汇总（分层：长线 / 波段 / 排除）
- 一句话结论 + 优先级清单

## 数据源

用户在 `themes/{主题名}.json` 维护结构化数据：
- 产业链节点
- 候选标的清单（带代码/名称/逻辑/触发条件/PE 等）
- 三道闸门判定
- 入场时机

当前版本不会自动联网更新专题配置，也不会调用 LLM 填充数据。报告会明确展示
`data_cutoff`，过期价格、估值与目标区间不得作为实时判断。

## 运行方式

```bash
python skills/stock-theme-analysis/scripts/main.py --theme hbm
python skills/stock-theme-analysis/scripts/main.py --theme optical_module --date 2026-07-20
```

## 内置主题

- `hbm` - HBM 高带宽内存（用户可作为模板复制修改）

## 非投资建议

⚠️ 报告由 AI 量化自动生成，仅供研究教育参考。
