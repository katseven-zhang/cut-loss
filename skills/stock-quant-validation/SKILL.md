---
name: stock-quant-validation
description: >-
  A股多维量化验证 skill。基于技术面+资金流+估值 三维度对股票池打分排序，
  生成 HTML 多维评分报告。参考"承势"四维验证方法论（简化版）。
  Use when the user asks: 多维评分 / 量化验证 / 股票池筛选 / 分层操作 / 四维交叉验证。
---

# stock-quant-validation — A股多维量化验证

## 用途

对股票池进行三维条件评分，输出 L4/L3/L2/L1/L0 观察分层；指标覆盖不足 80% 时输出 NA。

## 评分维度（简化版，3维）

| 维度 | 权重 | 评分项 |
|------|------|--------|
| 技术面 | 40% | MA 多排(20) + MACD 金叉(10) + RSI 中性(10) |
| 资金流 | 35% | 主力净流入(20) + 量比放大(15) |
| 估值 | 25% | PE 合理(15) + PB 合理(10) |

总分 100。

## 分层

| 等级 | 分数 | 含义 |
|------|------|------|
| L4 | ≥80 | 高分观察 |
| L3 | 65-79 | 较高分观察 |
| L2 | 50-64 | 中性观察 |
| L1 | 35-49 | 低分观察 |
| L0 | <35 | 弱势观察 |
| NA | 覆盖率<80% | 数据不足，不形成判断 |

## 数据源

实时数据、技术指标、资金流都从 vendor/ashare-analysis 公开 REST API 抓取。

股东户数/筹码集中度未接入。评分是排序线索，不是胜率、共振证明或交易建议。

## 运行方式

```bash
# 默认股票池：watchlist 全部 39 只
python skills/stock-quant-validation/scripts/main.py

# 自定义股票池（CSV 文件，code 列）
python skills/stock-quant-validation/scripts/main.py --pool pool.csv

# 直接给代码列表
python skills/stock-quant-validation/scripts/main.py --codes 600519,300308,002463
```

## 非投资建议

⚠️ 报告由 AI 量化自动生成，仅供研究教育参考。
