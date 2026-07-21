#!/usr/bin/env python3
"""
scan.py — A股市场观察列表：资金流排行 × 最新可得龙虎榜记录

用法: python3 scan.py [N]        # N=每表条数，默认15

数据来自东财公开接口。输出是待进一步核对的观察列表，不是“强势股”、机构身份
确认或买卖推荐。任一来源缺失时会明确标记数据不足，并不从另一来源推导结论。
"""
import sys

import ashare_core as ac


if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help", "help"):
    print(__doc__)
    raise SystemExit(0)
N = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 15
errors = []


def yi(value):
    return "—" if value is None else f"{value / 1e8:+.2f}亿"


def fixed(value, digits=2, signed=False):
    if value is None:
        return "—"
    return f"{value:{'+' if signed else ''}.{digits}f}"


def parse_percent(value):
    number = ac.num(value)
    return number / 100 if number is not None else None


# ---------- ① 主力资金流排行（一个观察维度，不等于资金身份或未来表现） ----------
FS = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048"
d, e = ac.get(
    f"https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz={N}&po=1&fid=f62"
    f"&fs={FS}&fields=f12,f14,f2,f3,f62,f184"
)
flow = []
diff = ((d or {}).get("data") or {}).get("diff")
if e or not diff:
    errors.append(f"资金流排行: {e or '空(或被限流)'}")
else:
    for item in (diff.values() if isinstance(diff, dict) else diff):
        flow.append({
            "code": item.get("f12"),
            "name": item.get("f14"),
            "price": parse_percent(item.get("f2")),
            "chg": parse_percent(item.get("f3")),
            "main": ac.num(item.get("f62")),
            "ratio": parse_percent(item.get("f184")),
        })

# ---------- ② 最新可得龙虎榜全表（保留原始说明，不猜测席位/机构身份） ----------
d2, e2 = ac.get(
    "https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_DAILYBILLBOARD_DETAILSNEW"
    "&columns=SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_DATE,EXPLANATION,EXPLAIN,CHANGE_RATE,TURNOVERRATE,BILLBOARD_NET_AMT"
    "&source=DataCenter&sortColumns=TRADE_DATE,BILLBOARD_NET_AMT&sortTypes=-1,-1&pageSize=200"
)
lhb_rows = []
data2 = ((d2 or {}).get("result") or {}).get("data")
if e2 or not data2:
    errors.append(f"龙虎榜: {e2 or '空'}")
else:
    latest_date = (data2[0].get("TRADE_DATE") or "")[:10]
    lhb_rows = [row for row in data2 if (row.get("TRADE_DATE") or "")[:10] == latest_date]

lhb_by_code = {}
for row in lhb_rows:
    code = row.get("SECURITY_CODE")
    if code:
        lhb_by_code.setdefault(code, []).append(row)


def lhb_tag(records):
    if not records:
        return "—"
    return "涨幅类上榜记录" if any("涨幅" in (row.get("EXPLANATION") or "") for row in records) else "其他上榜记录"


def latest_record(records):
    # The provider may return several reasons for one symbol.  Show one raw
    # record rather than aggregating/assigning an identity that this endpoint
    # does not prove.
    return records[0] if records else None


date = (lhb_rows[0].get("TRADE_DATE") or "")[:10] if lhb_rows else "无可得记录"
print(f"===== A股市场观察列表 · 最新可得龙虎榜日期 {date} =====\n")
print("**数据完整度**")
print(f"- 主力资金流排行：{'可用' if flow else '缺失'}（东财 clist）")
print(f"- 龙虎榜记录：{'可用' if lhb_rows else '缺失'}（东财 datacenter，最多返回 200 条）")
if not flow or not lhb_rows:
    missing = []
    if not flow:
        missing.append("资金流排行")
    if not lhb_rows:
        missing.append("龙虎榜记录")
    print(f"- **数据不足：{ '、'.join(missing) }缺失；不形成交集优先级、机构判断或强弱结论。**")
else:
    print("- 两个名单口径和更新时间不同；交集只用于后续核对，不代表机构买入、强势或可交易性。")

# 排行①
if flow:
    print(f"\n【① 主力资金流观察排行 TOP{len(flow)}】（按公开字段排序，非推荐）")
    print("| # | 代码 | 名称 | 现价 | 涨跌% | 主力净流入 | 净占比% | 龙虎榜记录 |")
    print("|---|---|---|---|---|---|---|---|")
    for index, stock in enumerate(flow, 1):
        records = lhb_by_code.get(stock["code"], [])
        print(f"| {index} | {stock['code']} | {stock['name']} | {fixed(stock['price'])} | "
              f"{fixed(stock['chg'], signed=True)} | {yi(stock['main'])} | {fixed(stock['ratio'], 1)} | {lhb_tag(records)} |")
else:
    print("\n【① 主力资金流观察排行】数据缺失；不以龙虎榜净额替代该维度。")

# 龙虎榜②
up_board = [row for row in lhb_rows if "涨幅" in (row.get("EXPLANATION") or "")]
up_board.sort(key=lambda row: -(ac.num(row.get("BILLBOARD_NET_AMT")) or 0))
print(f"\n【② 最新可得龙虎榜·涨幅类记录 {len(up_board)} 条】（原始记录，不代表强势结论）")
print("| 代码 | 名称 | 涨跌% | 换手% | 净额 | 原始说明 |")
print("|---|---|---|---|---|---|")
if up_board:
    for row in up_board[:N]:
        print(f"| {row.get('SECURITY_CODE', '—')} | {row.get('SECURITY_NAME_ABBR', '—')} | "
              f"{fixed(ac.num(row.get('CHANGE_RATE')), signed=True)} | "
              f"{fixed(ac.num(row.get('TURNOVERRATE')), 1)} | {yi(ac.num(row.get('BILLBOARD_NET_AMT')))} | "
              f"{row.get('EXPLAIN') or '—'} |")
else:
    print("| — | — | — | — | — | 暂无涨幅类记录或数据源缺失 |")

# 交集③：只列客观交集，删去“机构真金白银/强势精选”等推断。
print("\n【③ 交集观察（非精选/非推荐）】")
if flow and lhb_rows:
    overlap = [stock for stock in flow if stock.get("code") in lhb_by_code]
    if overlap:
        for stock in overlap:
            record = latest_record(lhb_by_code[stock["code"]])
            print(f"- {stock['name']}({stock['code']})：主力净流入 {yi(stock['main'])}；"
                  f"龙虎榜={lhb_tag(lhb_by_code[stock['code']])}；"
                  f"原始净额 {yi(ac.num(record.get('BILLBOARD_NET_AMT')))}。需另行核对流动性、公告、板块与数据质量。")
    else:
        print("- 当前两份可得名单没有交集；这不是负面或正面结论。")
else:
    print("- 数据不足，跳过交集观察。")

print("\n深入某只：python3 scripts/analyze.py <代码> [--profile conservative|balanced|active]")
print("⚠️ 非投资建议。资金流和龙虎榜为不同口径的快照；涨停、T+1、停牌及流动性可能使候选价位无法成交。")
if errors:
    print("\n!!! 部分数据源失败（不编造） !!!")
    for error in errors:
        print("  -", error)
