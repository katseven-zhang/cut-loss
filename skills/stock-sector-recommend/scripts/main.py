#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
stock-sector-recommend / scripts / main.py
板块推荐 - 主入口

策略：
1. 调用 ashare scan.py 拿 TOP N 主力资金流 + 龙虎榜
2. 解析输出表格，提取每只股票的代码/名称/涨幅/资金流入
3. 按"主题关键词"启发式分组（如 "光"/"医药"/"半导体" 等）
4. 每个主题组 = 一个候选"强势板块"
5. 输出 HTML 卡片网格：板块卡片 + 龙头个股卡
"""
import argparse
import os
import re
import sys
import time
import json
import urllib.request
from collections import defaultdict
from datetime import datetime

# 路径
_HERE = os.path.dirname(os.path.abspath(__file__))
_SKILL_DIR = os.path.dirname(_HERE)
_SKILLS_DIR = os.path.dirname(_SKILL_DIR)
PROJECT_DIR = os.path.dirname(_SKILLS_DIR)
PYTHON_DIR = os.path.join(PROJECT_DIR, "python")
TEMPLATES_DIR = os.path.join(PYTHON_DIR, "templates")
sys.path.insert(0, PYTHON_DIR)

import data_fetch
import html_render
import research_utils
from html_render import HtmlRenderer


DEFAULT_OUTPUT_BASE = os.path.join(PROJECT_DIR, "reports")
DEFAULT_TOP_N = 30


# === 东财板块接口（行业板块 m:90+t:2，概念板块 m:90+t:3） ===
def fetch_eastmoney_sectors(fs_filter: str = "m:90+t:2", top_n: int = 50, host: str = "push2delay.eastmoney.com") -> list:
    """
    抓取东财板块涨幅排名（push2delay 是 push2 的延迟批量版本，限流宽松）。
    fs=m:90+t:2 行业板块
    fs=m:90+t:3 概念板块
    返回 [{code, name, change_pct, main_inflow_yi, lead_stock_name, lead_stock_code}]
    """
    # 字段：f12=代码, f14=名称, f3=涨跌幅(×100), f62=主力净流入(元), f184=净占比(×100),
    #       f128=领涨股名称, f140=领涨股代码, f2=成交量(手), f20=总市值(元)
    url = (
        f"https://{host}/api/qt/clist/get?pn=1&pz={top_n}&po=1&np=1"
        f"&fs={fs_filter}&fields=f12,f14,f3,f62,f184,f128,f140,f2,f20&fid=f3"
    )
    try:
        sys.path.insert(0, os.path.join(PROJECT_DIR, "vendor", "ashare-analysis", "scripts"))
        import ashare_core as _ac
        data, err = _ac.get(url, tries=4)
        if err or not data:
            return [{"errors": [f"东财板块接口失败: {err}"]}]
    except Exception as e:
        return [{"errors": [f"东财板块接口异常: {type(e).__name__}: {e}"]}]
    diff = (data or {}).get("data") or {}
    rows = diff.get("diff") or []
    sectors = []
    for r in rows:
        def _v_pct(k):
            try:
                v = r.get(k)
                if v in (None, "-", ""):
                    return None
                return float(v) / 100.0
            except (TypeError, ValueError):
                return None
        def _v_raw(k):
            try:
                v = r.get(k)
                if v in (None, "-", ""):
                    return None
                return float(v)
            except (TypeError, ValueError):
                return None
        mi_raw = _v_raw("f62")
        mi_yi = mi_raw / 1e8 if mi_raw is not None else None
        sectors.append({
            "code": r.get("f12"),
            "name": r.get("f14"),
            "change_pct": _v_pct("f3"),
            "main_inflow_yi": mi_yi,
            "main_inflow_pct": _v_pct("f184"),
            "lead_stock_name": r.get("f128"),
            "lead_stock_code": r.get("f140"),
        })
    return sectors


def fetch_sector_constituents(sector_code: str, top_n: int = 10, host: str = "push2delay.eastmoney.com") -> list:
    """
    抓板块成分股（用于找龙头个股）。
    返回 [{code, name, change_pct, main_inflow_yi}]
    """
    url = (
        f"https://{host}/api/qt/clist/get?pn=1&pz={top_n}&po=1&np=1"
        f"&fs=b:{sector_code}+f:!50&fields=f12,f14,f2,f3,f62,f184,f5&fid=f3"
    )
    try:
        import ashare_core as _ac
        data, err = _ac.get(url, tries=4)
        if err or not data:
            return []
    except Exception as e:
        return []
    diff = (data or {}).get("data") or {}
    rows = diff.get("diff") or []
    out = []
    for r in rows:
        def _v_pct(k):
            try:
                v = r.get(k)
                if v in (None, "-", ""):
                    return None
                return float(v) / 100.0
            except (TypeError, ValueError):
                return None
        def _v_raw(k):
            try:
                v = r.get(k)
                if v in (None, "-", ""):
                    return None
                return float(v)
            except (TypeError, ValueError):
                return None
        mi_raw = _v_raw("f62")
        mi_yi = mi_raw / 1e8 if mi_raw is not None else None
        price_raw = _v_raw("f2")
        out.append({
            "code": r.get("f12"),
            "name": r.get("f14"),
            "change_pct": _v_pct("f3"),
            "main_inflow_yi": mi_yi,
            "price": price_raw / 100.0 if price_raw is not None else None,
        })
    return out


def filter_strong_sectors(sectors: list, top_n: int = 5,
                          min_change_pct: float = 0.0,
                          min_inflow_yi: float = 0.5) -> list:
    """
    筛选强势板块：涨幅 ≥ min_change_pct
    排序：按涨跌幅降序
    """
    strong = []
    for s in sectors:
        if "errors" in s:
            continue
        if s.get("change_pct") is None or s.get("change_pct") < min_change_pct:
            continue
        if s.get("main_inflow_yi") is None or s.get("main_inflow_yi") < min_inflow_yi:
            continue
        strong.append(s)
    strong.sort(key=lambda x: -(x.get("change_pct") or 0))
    return strong[:top_n]


def fetch_leaders_for_sector(sector_code: str, top_n: int = 3) -> list:
    """获取板块内龙头个股"""
    cons = fetch_sector_constituents(sector_code, top_n=top_n)
    return cons


def render_body_html(data: dict) -> str:
    body = []

    quality = data["data_quality"]
    body.append(
        f'<div class="verdict"><h2>数据质量：{_safe(quality["status"])}</h2>'
        f'<p>{_safe(quality["label"])} · 有效板块 {quality["valid"]}/{quality["total"]}</p></div>'
    )

    body.append(f'<div class="verdict">')
    body.append(f'<h2>🐎 今日热点板块速览</h2>')
    body.append(f'<p style="font-size:14px;">扫描时间: {data["generated_at"]}</p>')
    body.append(f'<p style="font-size:13px;opacity:0.85;">扫描 {data["total_scanned"]} 个板块，识别 {len(data["strong_sectors"])} 个强势板块</p>')
    body.append(f'</div>')

    # 板块排名总览
    body.append('<section><h2>一、强势板块总览</h2>')
    body.append('<table>')
    body.append('<thead><tr><th>排名</th><th>板块</th><th>涨幅%</th><th>主力净流入(亿)</th><th>净占比%</th><th>领涨股</th></tr></thead>')
    body.append('<tbody>')
    for i, s in enumerate(data["strong_sectors"], 1):
        cp = s.get("change_pct") or 0
        mi = s.get("main_inflow_yi")
        mip = s.get("main_inflow_pct")
        lead_name = str(s.get("lead_stock_name") or "")
        lead_code = str(s.get("lead_stock_code") or "")
        stock_attrs = ""
        if re.fullmatch(r"\d{6}", lead_code) and lead_name:
            stock_attrs = f' data-stock-code="{_safe(lead_code)}" data-stock-name="{_safe(lead_name)}"'
        body.append(
            f'<tr{stock_attrs}><td>{i}</td><td><strong>{_safe(s.get("name"))}</strong></td>'
            f'<td class="up">{cp:+.2f}%</td>'
            f'<td>{mi:+.1f}</td>'
            f'<td>{mip:+.1f}%</td>'
            f'<td data-stock-name>{_safe(lead_name) or "—"}</td>'
            f'</tr>'
        )
    body.append('</tbody></table>')
    body.append('</section>')

    # 板块卡片网格 + 龙头个股
    body.append('<section><h2>二、强势板块 · 龙头个股</h2>')
    body.append('<div class="cards">')
    for s in data["strong_sectors"]:
        body.append(f'<div class="card" style="border-left:4px solid var(--red);">')
        body.append(f'<h4>{_safe(s.get("name"))}</h4>')
        body.append(f'<div style="font-size:12px;color:var(--text2);margin-bottom:8px;">'
                    f'涨幅 <strong class="up">{s.get("change_pct", 0):+.2f}%</strong> · '
                    f'资金流入 <strong>{s.get("main_inflow_yi", 0):+.1f}亿</strong></div>')
        leaders = s.get("leaders") or []
        if leaders:
            body.append('<table style="font-size:12px;margin:8px 0;">')
            body.append('<thead><tr><th>代码</th><th>名称</th><th>价格</th><th>涨跌%</th><th>主力净流入</th></tr></thead>')
            body.append('<tbody>')
            for ld in leaders:
                cp = ld.get("change_pct") or 0
                cls = "up" if cp > 0 else "down"
                body.append(
                    f'<tr><td>{_safe(ld.get("code"))}</td><td><strong>{_safe(ld.get("name"))}</strong></td>'
                    f'<td>{_fmt(ld.get("price"))}</td>'
                    f'<td class="{cls}">{cp:+.2f}%</td>'
                    f'<td>{_fmt_signed(ld.get("main_inflow_yi"))}亿</td></tr>'
                )
            body.append('</tbody></table>')
        else:
            body.append('<p style="font-size:12px;color:var(--text2);">成分股数据不可用</p>')
        body.append('</div>')
    body.append('</div></section>')

    # 数据来源说明
    body.append('<section><h2>三、扫描说明</h2>')
    body.append('<ul style="line-height:1.8;">')
    body.append('<li>数据源: 东财板块 clist 接口（fs=m:90+t:2 行业板块）</li>')
    body.append('<li>筛选规则: 涨幅达到阈值且主力净流入 ≥ 0.5亿</li>')
    body.append('<li>排序依据: 当日板块涨幅降序，仅生成观察清单</li>')
    body.append('<li>成分股: 取板块内当日涨幅前 3，不能据此确认“龙头”或机构参与</li>')
    body.append('</ul>')
    body.append('</section>')

    return "\n".join(body)


def _safe(v):
    return research_utils.esc(v)


def _fmt(v):
    return research_utils.number(v)


def _fmt_signed(v):
    try:
        return f"{float(v):+.2f}"
    except (TypeError, ValueError):
        return "-"


def main():
    parser = argparse.ArgumentParser(description="板块推荐生成")
    parser.add_argument("--date", default=None)
    parser.add_argument("--top-n", type=int, default=DEFAULT_TOP_N, help="扫描 TOP N（默认 30）")
    parser.add_argument("--top-sectors", type=int, default=5, help="输出板块数（默认 5）")
    parser.add_argument("--min-change", type=float, default=0.5, help="板块最低涨幅%（默认 0.5）")
    parser.add_argument("--sector-type", choices=["industry", "concept", "both"], default="industry")
    parser.add_argument("--output-base", default=DEFAULT_OUTPUT_BASE)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    try:
        date_str = research_utils.require_live_date(args.date)
    except ValueError as exc:
        parser.error(str(exc))

    print(f"=== 股票研究自动化 · 板块强势观察 ===")
    print(f"日期: {date_str} · 类型: {args.sector_type}")

    # 1. 抓板块涨幅榜
    print(f"[1/3] 抓取板块涨幅 TOP {args.top_n}...")
    sectors = []
    if args.sector_type in ("industry", "both"):
        sectors.extend(fetch_eastmoney_sectors("m:90+t:2", top_n=args.top_n))
    if args.sector_type in ("concept", "both"):
        sectors.extend(fetch_eastmoney_sectors("m:90+t:3", top_n=args.top_n))
    # 去重（行业+概念有重叠）
    seen = set()
    unique = []
    for s in sectors:
        if s.get("code") in seen:
            continue
        seen.add(s.get("code"))
        unique.append(s)
    sectors = unique
    source_errors = [err for s in sectors for err in (s.get("errors") or [])]
    valid_sectors = [s for s in sectors if s.get("code") and s.get("change_pct") is not None and s.get("main_inflow_yi") is not None]
    print(f"   抓到 {len(valid_sectors)} 个有效板块")

    # 2. 筛选强势板块
    print(f"[2/3] 筛选强势板块...")
    strong = filter_strong_sectors(
        valid_sectors, top_n=args.top_sectors, min_change_pct=args.min_change,
        min_inflow_yi=0.5,
    )
    print(f"   识别 {len(strong)} 个强势板块")

    # 3. 抓每个板块的龙头个股
    print(f"[3/3] 抓取板块龙头个股...")
    for s in strong:
        if s.get("code"):
            leaders = fetch_leaders_for_sector(s["code"], top_n=3)
            s["leaders"] = leaders
            time.sleep(0.4)
        else:
            s["leaders"] = []

    data = {
        "report_date": date_str,
        "generated_at": html_render.now_iso(),
        "total_scanned": len(valid_sectors),
        "strong_sectors": strong,
        "errors": source_errors,
        "data_quality": research_utils.quality_status(len(valid_sectors), max(len(sectors), args.top_n)),
    }

    if args.dry_run:
        import json
        print(json.dumps(data, ensure_ascii=False, indent=2)[:3000])
        return 0

    body_html = render_body_html(data)
    renderer = HtmlRenderer(templates_dir=TEMPLATES_DIR)
    final_html = renderer.render("base.html", {
        "title": f"{date_str} 板块强势观察",
        "subtitle": f"扫描 {len(sectors)} 个板块 · 识别 {len(strong)} 个强势板块",
        "report_date": date_str,
        "generated_at": data["generated_at"],
        "body": body_html,
    })

    out_path = html_render.make_report_path(
        args.output_base, date_str, "sector_recommend.html"
    )
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(final_html)
    print(f"\n报告已生成: {out_path}")
    print(f"   报告大小: {len(final_html)} 字符")
    return 0


if __name__ == "__main__":
    sys.exit(main())
