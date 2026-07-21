---
name: stock-daily-review
description: >-
  A股每日盘后复盘 skill。基于 watchlist.json 自选股池生成每日盘后 HTML 报告，
  含指数收盘/市场宽度/自选股分组面板/TOP10-BOTTOM10/板块涨跌/操作建议。
  数据来源：neoda/westock（WorkBuddy skill），断连时降级到 vendor/ashare-analysis 公开 REST API。
  输出：D:\claw\其他\股票研究\reports\YYYY-MM-DD\daily_review.html。
  Use when the user asks: 每日复盘 / 盘后报告 / 今日行情 / 自选股表现 / 当日操作。
---

# stock-daily-review — A股每日盘后复盘

## 用途

读取 `watchlist.json` 中的自选股池（默认 39 只覆盖 8 大板块），
抓取当日（盘后）行情，生成结构化 HTML 报告。

## 数据流

1. 读取 `watchlist.json`（自选股代码+板块分组）
2. 批量抓取每只股票的实时行情（`python/data_fetch.py::fetch_realtime`）
3. 抓取 5 大指数行情（`data_fetch.py::fetch_index_realtime`）
4. 抓取板块涨跌（`data_fetch.py::fetch_market_scan`）
5. 汇总数据质量 → 渲染 HTML → 输出到 `reports/YYYY-MM-DD/daily_review.html`

## 输出结构

报告章节（按 7/15 样本对齐）：
- **一、指数收盘**：5 大指数（上证/深证/创业板/科创50/沪深300）
- **二、市场宽度**：涨跌家数/成交额
- **三、板块涨跌**：涨幅前 5 + 跌幅前 5
- **四、自选股分组面板**：按 watchlist 板块分组显示
- **五、TOP10 / BOTTOM10**：自选股内涨跌排行
- **六、风险信号**：跌幅≥5%、换手≥15%、跌停的标的清单
- **数据质量闸门**：覆盖率不足 80% 时停用涨跌排序和风险结论

## 运行方式

```bash
# 完整运行（用 ashare 数据源）
python skills/stock-daily-review/scripts/main.py

# 指定日期
python skills/stock-daily-review/scripts/main.py --date 2026-07-15

# 不输出（仅打印数据）
python skills/stock-daily-review/scripts/main.py --dry-run
```

## 故障降级

行情优先东方财富，可回退腾讯；接口全部失败时报告标记 `NO_DATA`，仅显示错误信息。
`--date` 不能用于伪造历史行情日期，只允许今天。

## 非投资建议

⚠️ 报告由 AI 量化自动生成，仅供研究教育参考。A 股 T+1 与涨跌停板有实际交易约束，务必控制仓位。
