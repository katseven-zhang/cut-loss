---
name: stock-sector-recommend
description: >-
  A股板块推荐 skill。全市场扫描识别强势板块（涨幅+资金流入+5日趋势），
  再从每个强势板块里筛选龙头个股。输出 HTML 卡片网格报告。
  数据源：vendor/ashare-analysis（公开 REST API）。
  输出：D:\claw\其他\股票研究\reports\YYYY-MM-DD\sector_recommend.html。
  Use when the user asks: 板块推荐 / 哪些板块强势 / 板块龙头 / 资金流入板块 / 板块个股。
---

# stock-sector-recommend — A股板块推荐

## 用途

从全市场扫描结果出发，按规则筛选**强势板块**，再在每个板块里识别**龙头个股**。

## 数据流

1. 调用 `data_fetch.py::fetch_market_scan(top_n)` 拿全市场资金流 TOP + 龙虎榜
2. 解析输出，按"板块代码→板块名"分组
3. 筛选规则：当日涨幅达到 `--min-change`（默认 0.5%）且主力净流入不少于 0.5 亿元。
4. 成分股观察：取板块内当日涨幅前 3。它不是经过 20 日新高、PE 或机构身份确认的“龙头”。
5. 输出 HTML 卡片网格到 `reports/YYYY-MM-DD/sector_recommend.html`

## 输出结构

- **板块排名**：TOP 5 强势板块（涨幅/资金流/龙头数）
- **板块卡片**：每个强势板块一张大卡片
  - 板块名 + 涨幅 + 资金净流入 + 龙头列表
- **成分股观察**：每个板块内当日涨幅前 3（代码/价格/涨跌/资金流）

## 运行方式

```bash
python skills/stock-sector-recommend/scripts/main.py
python skills/stock-sector-recommend/scripts/main.py --top-sectors 5
python skills/stock-sector-recommend/scripts/main.py --date 2026-07-15
```

## 故障降级

接口失败或有效板块不足 80% 时标记 `CAUTION/NO_DATA`，不形成强势结论。

## 非投资建议

⚠️ 报告由 AI 量化自动生成，仅供研究教育参考。
