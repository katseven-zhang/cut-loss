#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
stock-daily-review / scripts / main.py
每日盘后复盘 - 主入口

Usage:
    python main.py                       # 用今日日期生成报告
    python main.py --date 2026-07-15     # 指定日期
    python main.py --dry-run             # 只打印数据不写文件
"""
import argparse
import os
import sys
import time
from datetime import datetime

# === 路径设置：让 main.py 能 import python/ 下的共享模块 ===
# 当前位置：<project>/skills/<skill-name>/scripts/main.py
_HERE = os.path.dirname(os.path.abspath(__file__))           # .../scripts/
_SKILL_DIR = os.path.dirname(_HERE)                          # .../<skill-name>/
_SKILLS_DIR = os.path.dirname(_SKILL_DIR)                    # .../skills/
PROJECT_DIR = os.path.dirname(_SKILLS_DIR)                   # <project>/
PYTHON_DIR = os.path.join(PROJECT_DIR, "python")
TEMPLATES_DIR = os.path.join(PYTHON_DIR, "templates")
sys.path.insert(0, PYTHON_DIR)

import data_fetch
import watchlist
import html_render
import research_utils
from html_render import HtmlRenderer


# === 配置 ===
DEFAULT_CONFIG_PATH = os.path.join(PROJECT_DIR, "config.yaml")
DEFAULT_WATCHLIST_PATH = os.path.join(PROJECT_DIR, "watchlist.json")
DEFAULT_OUTPUT_BASE = os.path.join(PROJECT_DIR, "reports")


# === 报告数据组装 ===
def build_report_data(date_str: str, wl: dict) -> dict:
    """
    抓取所有数据并组装报告数据结构。
    """
    print(f"[1/5] 加载自选股池 ({len(wl.get('watchlist') or [])} 只)...")
    codes = watchlist.get_all_codes(wl)
    all_stocks_meta = watchlist.get_all_with_meta(wl)

    print(f"[2/5] 抓取 5 大指数...")
    index_names = ["上证指数", "深证成指", "创业板指", "科创50", "沪深300"]
    indices = data_fetch.fetch_index_panel(index_names)

    print(f"[3/5] 抓取 {len(codes)} 只自选股实时行情...")
    try:
        rt_list = data_fetch.fetch_batch_realtime(codes, delay=0.3)
    except Exception as e:
        import traceback
        print(f"抓取自选股失败: {type(e).__name__}: {e}")
        traceback.print_exc()
        rt_list = []

    print(f"[4/5] 抓取板块扫描...")
    scan = data_fetch.fetch_market_scan(top_n=15)

    # === 研报级扩展数据（跨市场 / ETF / 筹码 / 板块对比） ===
    print("[4.5/5] 抓取跨市场联动 / ETF / 筹码 / 板块对比...")
    cross_market = data_fetch.fetch_cross_market()
    key_etfs = data_fetch.fetch_key_etfs()
    chip = data_fetch.fetch_chip_holder_changes(top_n=10)
    sector_compare = data_fetch.fetch_sector_comparison()

    # === 组装结构 ===
    # 1) 按 code 索引
    rt_by_code = {r.get("code"): r for r in rt_list}

    # 2) 按板块分组（保留 watchlist 的板块顺序）
    sector_panels = []
    for sector_name, sector in (wl.get("sectors") or {}).items():
        stocks = sector.get("stocks") or []
        rows = []
        for s in stocks:
            code = s.get("code")
            rt = rt_by_code.get(code) or {}
            rows.append({
                "code": code,
                "name": s.get("name"),
                "tag": s.get("tag", ""),
                "price": rt.get("price"),
                "change": rt.get("change"),
                "change_pct": rt.get("change_pct"),
                "turnover": rt.get("turnover"),
                "vol_ratio": rt.get("vol_ratio"),
                "amount": rt.get("amount"),
                "amount_yi": (rt.get("amount") or 0) / 1e8 if rt.get("amount") else None,
                "pe_ttm": rt.get("pe_ttm"),
                "limit_status": rt.get("limit_status"),
                "source": rt.get("source"),
                "errors": rt.get("errors", []),
            })
        sector_panels.append({
            "sector_name": sector_name,
            "description": sector.get("description", ""),
            "rows": rows,
            "count": len(rows),
        })

    # 3) TOP10 / BOTTOM10（自选股内）
    valid_for_rank = []
    for s in all_stocks_meta:
        code = s.get("code")
        rt = rt_by_code.get(code) or {}
        cp = rt.get("change_pct")
        if cp is not None:
            valid_for_rank.append({
                "code": code,
                "name": s.get("name"),
                "sector": s.get("sector"),
                "tag": s.get("tag", ""),
                "price": rt.get("price"),
                "change_pct": cp,
                "turnover": rt.get("turnover"),
            })
    quality = research_utils.quality_status(len(valid_for_rank), len(codes))
    top10 = sorted(valid_for_rank, key=lambda x: -x["change_pct"])[:10] if quality["can_rank"] else []
    bottom10 = sorted(valid_for_rank, key=lambda x: x["change_pct"])[:10] if quality["can_rank"] else []

    # 4) 风险信号
    risk_signals = []
    for s in valid_for_rank:
        cp = s["change_pct"]
        rt = rt_by_code.get(s["code"]) or {}
        signals = []
        if cp is not None and cp <= -9.5:
            signals.append("跌停/接近跌停")
        if cp is not None and cp >= 9.5:
            signals.append("涨停/接近涨停")
        if rt.get("turnover") and rt["turnover"] >= 15:
            signals.append(f"换手{rt['turnover']:.1f}%过热")
        if rt.get("limit_status") and "封跌停" in str(rt.get("limit_status", "")):
            signals.append("封跌停")
        if signals:
            risk_signals.append({
                "code": s["code"],
                "name": s["name"],
                "sector": s["sector"],
                "change_pct": cp,
                "signals": "、".join(signals),
            })

    # 5) 涨跌家数（基于自选股）
    up_count = sum(1 for x in valid_for_rank if (x["change_pct"] or 0) > 0)
    down_count = sum(1 for x in valid_for_rank if (x["change_pct"] or 0) < 0)
    flat_count = len(valid_for_rank) - up_count - down_count
    up_ratio = (up_count / len(valid_for_rank) * 100) if valid_for_rank else 0

    # 6) 总成交额（自选股内）
    total_amount = sum(
        (rt_by_code.get(s["code"]) or {}).get("amount") or 0
        for s in all_stocks_meta
    )

    # 7) 板块扫描原始输出（解析龙虎榜+资金流交集中的标的）
    scan_codes = (scan or {}).get("codes_detected") or []

    return {
        "report_date": date_str,
        "generated_at": html_render.now_iso(),
        "watchlist_count": len(codes),
        "indices": indices,
        "sector_panels": sector_panels,
        "top10": top10,
        "bottom10": bottom10,
        "risk_signals": risk_signals,
        "stats": {
            "up_count": up_count,
            "down_count": down_count,
            "flat_count": flat_count,
            "up_ratio": round(up_ratio, 1),
            "total_amount_yi": round(total_amount / 1e8, 1),
            "watched_count": len(valid_for_rank),
        },
        "scan_codes": scan_codes,
        "scan_errors": (scan or {}).get("errors") or [],
        "data_quality": quality,
        # 研报级扩展
        "cross_market": cross_market,
        "key_etfs": key_etfs,
        "chip": chip,
        "sector_compare": sector_compare,
    }


def render_body_html(data: dict) -> str:
    """
    生成报告 body 片段 HTML（不含 head/footer，会嵌入到 base.html 的 {body}）。
    """
    body = []

    quality = data["data_quality"]
    quality_color = "var(--green)" if quality["status"] == "READY" else "var(--red)"
    body.append(
        f'<div class="verdict" style="border-left:4px solid {quality_color};">'
        f'<h2>数据质量：{_safe(quality["status"])}</h2>'
        f'<p>{_safe(quality["label"])} · 有效 {quality["valid"]}/{quality["total"]} '
        f'({quality["coverage_pct"]:.1f}%)</p></div>'
    )

    # 报告标题副标题
    title = f"{data['report_date']} 盘后复盘"
    subtitle = (
        f"自选股 {data['watchlist_count']} 只 · 指数/板块/资金流 · "
        f"数据源: ashare (东财/腾讯/新浪/搜狐)"
    )

    # === 一、指数收盘 ===
    body.append('<section><h2>一、指数收盘</h2>')
    body.append('<div class="summary-grid">')
    for idx in data["indices"]:
        cp = idx.get("change_pct")
        cls = "up" if (cp is not None and cp > 0) else ("down" if (cp is not None and cp < 0) else "")
        body.append(
            f'<div class="summary-box">'
            f'<div class="label">{idx.get("name")}</div>'
            f'<div class="value {cls}">{_fmt_num(idx.get("price"))}</div>'
            f'<div style="font-size:12px;color:var(--text2);margin-top:2px;">'
            f'涨跌 <span class="{cls}">{_fmt_pct(cp)}</span> · '
            f'振幅 {_fmt_pct(idx.get("amplitude"))}'
            f'</div>'
            f'</div>'
        )
    body.append('</div></section>')

    # === 一·五、跨市场联动 ===
    cm = data.get("cross_market") or {}
    if cm.get("items"):
        body.append('<section><h2>一·五、跨市场联动（全球股指 / 商品 / 汇率）</h2>')
        body.append('<table><thead><tr><th>市场</th><th>类别</th><th>现价</th><th>涨跌%</th></tr></thead><tbody>')
        for item in cm["items"]:
            cp = item.get("change_pct")
            cls = "up" if (cp is not None and cp > 0) else ("down" if (cp is not None and cp < 0) else "")
            body.append(
                f'<tr><td><strong>{_safe(item.get("name"))}</strong></td>'
                f'<td><span class="muted">{_safe(item.get("category") or "股指")}</span></td>'
                f'<td>{_fmt_num(item.get("price"))}</td>'
                f'<td class="{cls}">{_fmt_pct(cp)}</td></tr>'
            )
        body.append('</tbody></table>')
        if cm.get("errors"):
            body.append(f'<p style="color:var(--amber);font-size:12px;margin-top:6px;">部分数据源不可用：{_safe("；".join(cm["errors"][:3]))}</p>')
        body.append('</section>')

    # === 一·六、重点 ETF 观察 ===
    etf = data.get("key_etfs") or {}
    if etf.get("items"):
        body.append('<section><h2>一·六、重点 ETF 观察（资金面近似）</h2>')
        body.append('<table><thead><tr><th>ETF</th><th>代码</th><th>现价</th><th>涨跌%</th><th>成交额(亿)</th></tr></thead><tbody>')
        for item in etf["items"]:
            cp = item.get("change_pct")
            cls = "up" if (cp is not None and cp > 0) else ("down" if (cp is not None and cp < 0) else "")
            body.append(
                f'<tr><td><strong>{_safe(item.get("name"))}</strong></td>'
                f'<td>{_safe(item.get("code"))}</td>'
                f'<td>{_fmt_num(item.get("price"))}</td>'
                f'<td class="{cls}">{_fmt_pct(cp)}</td>'
                f'<td>{_fmt_num(item.get("amount_yi"))}</td></tr>'
            )
        body.append('</tbody></table>')
        body.append(f'<p style="color:var(--text2);font-size:12px;margin-top:6px;">{_safe(etf.get("note") or "")}</p>')
        body.append('</section>')

    # === 一·七、板块行情阶段对比 ===
    sc = data.get("sector_compare") or {}
    if sc.get("items"):
        body.append('<section><h2>一·七、板块行情阶段对比（今日 / 5日 / 20日）</h2>')
        stage_color = {
            "主升浪延续": "var(--red)",
            "高位分歧": "var(--amber)",
            "退潮/补跌": "var(--green)",
            "超跌反弹": "var(--blue)",
            "震荡": "var(--text2)",
        }
        # 统计 5日/20日数据覆盖率
        has_5d = sum(1 for i in sc["items"] if i.get("change_5d") is not None)
        has_20d = sum(1 for i in sc["items"] if i.get("change_20d") is not None)
        coverage_note = ""
        if has_5d == 0 and has_20d == 0:
            coverage_note = '<p style="color:var(--amber);font-size:12px;margin-bottom:8px;">⚠️ 东财板块 K 线接口当前限流，5日/20日数据暂缺，仅展示今日涨跌幅与简化阶段。</p>'
        body.append(coverage_note)
        body.append('<table><thead><tr><th>板块</th><th>今日%</th><th>5日%</th><th>20日%</th><th>阶段判断</th></tr></thead><tbody>')
        for item in sc["items"]:
            c1, c5, c20 = item.get("change_1d"), item.get("change_5d"), item.get("change_20d")
            stage = item.get("stage") or "震荡"
            color = stage_color.get(stage, "var(--text2)")
            cls1 = "up" if (c1 is not None and c1 > 0) else ("down" if (c1 is not None and c1 < 0) else "")
            cls5 = "up" if (c5 is not None and c5 > 0) else ("down" if (c5 is not None and c5 < 0) else "")
            cls20 = "up" if (c20 is not None and c20 > 0) else ("down" if (c20 is not None and c20 < 0) else "")
            body.append(
                f'<tr><td><strong>{_safe(item.get("name"))}</strong></td>'
                f'<td class="{cls1}">{_fmt_pct(c1)}</td>'
                f'<td class="{cls5}">{_fmt_pct(c5)}</td>'
                f'<td class="{cls20}">{_fmt_pct(c20)}</td>'
                f'<td><span class="tag" style="background:{color}22;color:{color};font-weight:600;">{_safe(stage)}</span></td></tr>'
            )
        body.append('</tbody></table>')
        body.append(f'<p style="color:var(--text2);font-size:12px;margin-top:6px;">{_safe(sc.get("note") or "")}</p>')
        body.append('</section>')

    # === 一·八、筹码结构（股东户数变化） ===
    chip = data.get("chip") or {}
    if chip.get("converging") or chip.get("diverging"):
        body.append('<section><h2>一·八、筹码结构（股东户数变化）</h2>')
        body.append(f'<p style="color:var(--text2);font-size:12px;">数据截止：{_safe(chip.get("data_end_date") or "未知")} · 户数大幅减少=筹码收敛（主力控盘），大幅增加=筹码发散（散户进场）</p>')
        if chip.get("converging"):
            body.append('<h3 style="color:var(--red);">筹码收敛榜（户数降幅最大）</h3>')
            body.append('<table><thead><tr><th>代码</th><th>名称</th><th>股东户数</th><th>户数变化</th><th>变化%</th></tr></thead><tbody>')
            for item in chip["converging"]:
                body.append(
                    f'<tr><td>{_safe(item.get("code"))}</td>'
                    f'<td><strong>{_safe(item.get("name"))}</strong></td>'
                    f'<td>{_safe(item.get("holder_num"))}</td>'
                    f'<td class="up">{_safe(item.get("holder_change"))}</td>'
                    f'<td class="up">{_fmt_pct(item.get("holder_change_pct"))}</td></tr>'
                )
            body.append('</tbody></table>')
        if chip.get("diverging"):
            body.append('<h3 style="color:var(--green);">筹码发散榜（户数增幅最大）</h3>')
            body.append('<table><thead><tr><th>代码</th><th>名称</th><th>股东户数</th><th>户数变化</th><th>变化%</th></tr></thead><tbody>')
            for item in chip["diverging"]:
                body.append(
                    f'<tr><td>{_safe(item.get("code"))}</td>'
                    f'<td><strong>{_safe(item.get("name"))}</strong></td>'
                    f'<td>{_safe(item.get("holder_num"))}</td>'
                    f'<td class="down">+{_safe(item.get("holder_change"))}</td>'
                    f'<td class="down">{_fmt_pct(item.get("holder_change_pct"))}</td></tr>'
                )
            body.append('</tbody></table>')
        body.append('</section>')

    # === 二、市场宽度（自选股内）===
    s = data["stats"]
    body.append('<section><h2>二、自选股市场宽度</h2>')
    body.append('<div class="summary-grid">')
    body.append(f'<div class="summary-box"><div class="label">上涨家数</div><div class="value up">{s["up_count"]}</div></div>')
    body.append(f'<div class="summary-box"><div class="label">下跌家数</div><div class="value down">{s["down_count"]}</div></div>')
    body.append(f'<div class="summary-box"><div class="label">平盘家数</div><div class="value">{s["flat_count"]}</div></div>')
    body.append(f'<div class="summary-box"><div class="label">赚钱效应</div><div class="value">{s["up_ratio"]}%</div></div>')
    body.append(f'<div class="summary-box"><div class="label">总成交额(亿元)</div><div class="value">{s["total_amount_yi"]}</div></div>')
    body.append(f'<div class="summary-box"><div class="label">有效数据/总数</div><div class="value">{s["watched_count"]}/{data["watchlist_count"]}</div></div>')
    body.append('</div></section>')

    # === 三、自选股分组面板 ===
    body.append('<section><h2>三、自选股分组面板</h2>')
    for panel in data["sector_panels"]:
        body.append(f'<h3>{panel["sector_name"]} <span style="color:var(--text2);font-size:12px;font-weight:400;">{panel["description"]} · {panel["count"]} 只</span></h3>')
        body.append('<table>')
        body.append('<thead><tr><th>代码</th><th>名称</th><th>收盘价</th><th>涨跌%</th><th>换手%</th><th>量比</th><th>成交额(亿)</th><th>PE</th><th>涨跌停状态</th><th>标签</th></tr></thead>')
        body.append('<tbody>')
        for r in panel["rows"]:
            cp = r["change_pct"]
            cls = "up" if (cp is not None and cp > 0) else ("down" if (cp is not None and cp < 0) else "")
            limit_cls = ""
            if r["limit_status"] and "跌停" in str(r["limit_status"]):
                limit_cls = "down"
            elif r["limit_status"] and "涨停" in str(r["limit_status"]):
                limit_cls = "up"
            tag_html = ""
            if r["tag"]:
                tag_html = f'<span class="tag tag-amber">{_safe(r["tag"])}</span>'
            body.append(
                f'<tr>'
                f'<td>{_safe(r["code"])}</td>'
                f'<td><strong>{_safe(r["name"])}</strong></td>'
                f'<td>{_fmt_num(r["price"])}</td>'
                f'<td class="{cls}">{_fmt_pct(cp)}</td>'
                f'<td>{_fmt_pct(r["turnover"])}</td>'
                f'<td>{_fmt_num(r["vol_ratio"])}</td>'
                f'<td>{_fmt_num(r["amount_yi"])}</td>'
                f'<td>{_fmt_num(r["pe_ttm"])}</td>'
                f'<td class="{limit_cls}">{_safe(r["limit_status"]) if r["limit_status"] else "—"}</td>'
                f'<td>{tag_html}</td>'
                f'</tr>'
            )
        body.append('</tbody></table>')
    body.append('</section>')

    # === 四、TOP10 / BOTTOM10 ===
    body.append('<section><h2>四、自选股涨跌榜 TOP10 / BOTTOM10</h2>')
    body.append('<h3 style="color:var(--red);">TOP 10 · 涨幅榜</h3>')
    body.append(_render_rank_table(data["top10"]))
    body.append('<h3 style="color:var(--green);">BOTTOM 10 · 跌幅榜</h3>')
    body.append(_render_rank_table(data["bottom10"]))
    body.append('</section>')

    # === 五、风险信号 ===
    body.append('<section><h2>五、风险信号</h2>')
    if data["data_quality"]["status"] != "READY":
        body.append('<p style="color:var(--red);">数据覆盖不足，风险清单与涨跌排名已停用。</p>')
    elif not data["risk_signals"]:
        body.append('<p style="color:var(--text2);">✅ 无明显风险信号。</p>')
    else:
        body.append('<table>')
        body.append('<thead><tr><th>代码</th><th>名称</th><th>板块</th><th>涨跌%</th><th>触发信号</th></tr></thead><tbody>')
        for sig in data["risk_signals"]:
            cp = sig["change_pct"]
            cls = "up" if cp > 0 else "down"
            body.append(
                f'<tr><td>{sig["code"]}</td><td><strong>{sig["name"]}</strong></td>'
                f'<td>{_safe(sig["sector"])}</td>'
                f'<td class="{cls}">{_fmt_pct(cp)}</td>'
                f'<td><span class="tag tag-red">{_safe(sig["signals"])}</span></td></tr>'
            )
        body.append('</tbody></table>')
    body.append('</section>')

    # === 六、板块扫描参考 ===
    body.append('<section><h2>六、板块扫描参考</h2>')
    body.append('<p style="color:var(--text2);font-size:13px;">今日 ashare 全市场扫描检出的部分标的代码（用于交叉验证自选股方向）：</p>')
    if data["scan_errors"]:
        body.append(f'<p style="color:var(--red);">扫描不可用：{_safe("；".join(data["scan_errors"]))}</p>')
    else:
        body.append(f'<p style="font-family:monospace;font-size:13px;">{" · ".join(data["scan_codes"]) or "无匹配"}</p>')
    body.append('</section>')

    return "\n".join(body)


def _render_rank_table(rows: list) -> str:
    """渲染涨跌榜表格"""
    if not rows:
        return '<p style="color:var(--text2);">无数据</p>'
    html = ['<table><thead><tr><th>代码</th><th>名称</th><th>板块</th><th>涨跌%</th><th>换手%</th></tr></thead><tbody>']
    for r in rows:
        cp = r["change_pct"]
        cls = "up" if (cp is not None and cp > 0) else "down"
        html.append(
            f'<tr><td>{_safe(r["code"])}</td><td><strong>{_safe(r["name"])}</strong></td>'
            f'<td>{_safe(r["sector"])}</td>'
            f'<td class="{cls}">{_fmt_pct(cp)}</td>'
            f'<td>{_fmt_pct(r["turnover"])}</td></tr>'
        )
    html.append('</tbody></table>')
    return "\n".join(html)


def _fmt_num(v):
    if v is None:
        return "—"
    if isinstance(v, float):
        if abs(v) >= 100:
            return f"{v:.0f}"
        return f"{v:.2f}"
    return str(v)


def _fmt_pct(v):
    if v is None:
        return "—"
    if isinstance(v, (int, float)):
        return f"{v:+.2f}%" if v != 0 else "0.00%"
    return str(v)


def _safe(v):
    return research_utils.esc(v)


def _render_event_html(evt_result: dict, feed: dict) -> str:
    """把 LLM 事件分析结果渲染成 HTML 板块（复用 llm_report 的 Markdown 转换）。"""
    if not evt_result or not evt_result.get("text"):
        return ""
    import llm_report
    # 复用 llm_report 的 Markdown → HTML 状态机
    text = evt_result["text"]
    lines = text.split("\n")
    parts = []
    list_state = None

    def close_list():
        nonlocal list_state
        if list_state == "ul":
            parts.append("</ul>")
        elif list_state == "ol":
            parts.append("</ol>")
        list_state = None

    import re as _re
    for raw in lines:
        line = raw.strip()
        if not line:
            close_list()
            continue
        if line.startswith("### "):
            close_list()
            parts.append(f"<h4>{llm_report._md_inline(line[4:])}</h4>")
        elif line.startswith("## "):
            close_list()
            parts.append(f"<h3>{llm_report._md_inline(line[3:])}</h3>")
        elif line.startswith("- "):
            if list_state != "ul":
                close_list()
                parts.append("<ul>")
                list_state = "ul"
            parts.append(f"<li>{llm_report._md_inline(line[2:])}</li>")
        elif _re.match(r"^\d+\.\s", line):
            if list_state != "ol":
                close_list()
                parts.append("<ol>")
                list_state = "ol"
            content = line[line.index(".") + 1:].strip()
            parts.append(f"<li>{llm_report._md_inline(content)}</li>")
        else:
            close_list()
            parts.append(f"<p>{llm_report._md_inline(line)}</p>")
    close_list()
    body = "\n".join(parts)
    feed_total = feed.get("total", 0)
    return (
        '<section class="llm-section">'
        '<h2>📰 重大事件溯源（MiniMax M3 筛选 + 解读）</h2>'
        f'<div class="llm-body">{body}</div>'
        f'<p style="color:var(--text2);font-size:11px;margin-top:10px;">'
        f'数据源：新浪财经 7x24（{feed_total} 条快讯） · 由 {evt_result.get("model", "LLM")} 筛选 Top 事件并生成解读。'
        f'仅为信息汇总，不构成投资建议。'
        f'</p></section>'
    )


def main():
    parser = argparse.ArgumentParser(description="每日盘后复盘生成")
    parser.add_argument("--date", default=None, help="报告日期 YYYY-MM-DD（默认今日）")
    parser.add_argument("--dry-run", action="store_true", help="只打印数据不写文件")
    parser.add_argument("--watchlist", default=DEFAULT_WATCHLIST_PATH)
    parser.add_argument("--output-base", default=DEFAULT_OUTPUT_BASE)
    args = parser.parse_args()

    try:
        date_str = research_utils.require_live_date(args.date)
    except ValueError as exc:
        parser.error(str(exc))

    print(f"=== 股票研究自动化 · 每日盘后复盘 ===")
    print(f"日期: {date_str}")
    print(f"工作目录: {PROJECT_DIR}\n")

    wl = watchlist.load_watchlist(args.watchlist)
    if wl.get("meta", {}).get("error"):
        print(f"watchlist 加载失败: {wl['meta']['error']}")
        return 1

    data = build_report_data(date_str, wl)

    if args.dry_run:
        import json
        print("\n=== 报告数据（dry-run）===")
        print(json.dumps(data, ensure_ascii=False, indent=2)[:3000])
        return 0

    print("[5/5] 渲染并写入报告...")
    # LLM 复盘解读（可选，MiniMax M3；失败自动降级不影响基础报告）
    llm_html = ""
    event_html = ""
    try:
        import llm_report
        llm_result = llm_report.generate_report(data)
        if llm_result:
            llm_html = llm_report.render_llm_html(llm_result)
            print(f"  [llm] AI 解读已生成（{len(llm_result['text'])} 字符）")
    except Exception as exc:
        print(f"  [llm] AI 解读失败（已降级）: {type(exc).__name__}: {exc}")

    # 事件溯源（新浪 7x24 + LLM 筛选解读）
    try:
        import news_fetch
        import llm_report as _llm_report
        print("  [event] 抓取新浪财经 7x24 快讯...")
        feed = news_fetch.fetch_sina_feed(200)
        if feed.get("items"):
            print(f"  [event] 抓到 {feed['total']} 条，调 M3 筛选解读...")
            # 自选股上下文（供 M3 判断关联性）
            wl_context = []
            for sec_name, sec_data in (wl.get("sectors") or {}).items():
                for s in (sec_data.get("stocks") or []):
                    wl_context.append({"name": s.get("name"), "sector": sec_name})
            sector_names = list((wl.get("sectors") or {}).keys())
            evt_result = _llm_report.generate_event_analysis(
                feed["items"],
                {"watchlist": wl_context, "sectors": sector_names},
            )
            if evt_result:
                event_html = _render_event_html(evt_result, feed)
                print(f"  [event] 事件溯源已生成（{len(evt_result['text'])} 字符）")
        else:
            print(f"  [event] 未抓到快讯: {feed.get('errors')}")
    except Exception as exc:
        print(f"  [event] 事件溯源失败（已降级）: {type(exc).__name__}: {exc}")

    body_html = render_body_html(data)
    # AI 解读插在报告最前面（作为导读），事件溯源紧随其后
    prefix = ""
    if llm_html:
        prefix += llm_html + "\n"
    if event_html:
        prefix += event_html + "\n"
    if prefix:
        body_html = prefix + body_html
    renderer = HtmlRenderer(templates_dir=TEMPLATES_DIR)
    final_html = renderer.render("base.html", {
        "title": f"{date_str} 盘后复盘",
        "subtitle": f"自选股 {data['watchlist_count']} 只 · 数据源: ashare",
        "report_date": date_str,
        "generated_at": data["generated_at"],
        "body": body_html,
    })

    out_path = html_render.make_report_path(
        args.output_base, date_str, "daily_review.html"
    )
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(final_html)
    print(f"\n报告已生成: {out_path}")
    print(f"   报告大小: {len(final_html)} 字符")
    return 0


if __name__ == "__main__":
    sys.exit(main())
