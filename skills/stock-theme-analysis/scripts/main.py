#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
stock-theme-analysis / scripts / main.py
主题深度研究 - 主入口

Usage:
    python main.py --theme hbm
    python main.py --theme hbm --date 2026-07-15

主题配置：themes/{name}.json（JSON 格式，比 YAML 更稳）
"""
import argparse
import json
import os
import sys
from datetime import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
_SKILL_DIR = os.path.dirname(_HERE)
_SKILLS_DIR = os.path.dirname(_SKILL_DIR)
PROJECT_DIR = os.path.dirname(_SKILLS_DIR)
PYTHON_DIR = os.path.join(PROJECT_DIR, "python")
TEMPLATES_DIR = os.path.join(PYTHON_DIR, "templates")
sys.path.insert(0, PYTHON_DIR)

import html_render
import research_utils
from html_render import HtmlRenderer

THEMES_DIR = os.path.join(_SKILL_DIR, "themes")
DEFAULT_OUTPUT_BASE = os.path.join(PROJECT_DIR, "reports")


def load_theme(path: str) -> dict:
    if not os.path.exists(path):
        return {"errors": [f"主题文件不存在: {path}"]}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        return {"errors": [f"JSON 解析失败: {e}"]}


def render_body_html(theme_data: dict) -> str:
    body = []
    t = theme_data.get("theme") or {}
    cutoff = t.get("data_cutoff") or "未知"
    body.append(
        '<div class="verdict" style="border-left:4px solid var(--amber);">'
        '<h2>静态专题资料，不是实时选股结果</h2>'
        f'<p>数据截止 {_safe(cutoff)}。价格、估值、入场区间和目标价均为历史资料，'
        '必须先用“个股深度分析”取得当前数据后再核对。</p></div>'
    )

    # 一句话结论卡片
    conclusion = theme_data.get("conclusion") or {}
    if conclusion.get("oneliner"):
        body.append('<div class="verdict">')
        body.append(f'<h2>🐎 一句话结论</h2>')
        body.append(f'<p class="one-liner">{_safe(conclusion["oneliner"])}</p>')
        if conclusion.get("priority_list"):
            body.append(f'<p style="font-size:13px;opacity:0.85;margin-top:10px;">优先级排名（详见末尾"落地结论"）：</p>')
            body.append('<ol style="margin:8px 0;padding-left:20px;font-size:13px;">')
            for p in conclusion["priority_list"]:
                badge = f' <span class="tag tag-amber">{_safe(p.get("badge", ""))}</span>' if p.get("badge") else ""
                body.append(f'<li><strong>{_safe(p.get("name"))}</strong> ({_safe(p.get("code"))}) — {_safe(p.get("reason"))}{badge}</li>')
            body.append('</ol>')
        body.append('</div>')

    # 主题说明
    body.append('<section>')
    body.append(f'<h2>{_safe(t.get("name", ""))}</h2>')
    body.append(f'<p style="font-size:13px;color:var(--text2);margin-bottom:8px;">{_safe(t.get("subtitle", ""))}</p>')
    body.append(f'<p>{_safe(t.get("description", ""))}</p>')
    if t.get("category") or t.get("market_capex"):
        body.append('<div style="background:var(--gray-bg);padding:12px 16px;border-radius:8px;margin-top:12px;font-size:13px;">')
        if t.get("category"):
            body.append(f'<div><strong>类别</strong>：{_safe(t["category"])}</div>')
        if t.get("demand_source"):
            body.append(f'<div><strong>需求来源</strong>：{_safe(t["demand_source"])}</div>')
        if t.get("market_capex"):
            body.append(f'<div><strong>资本开支</strong>：{_safe(t["market_capex"])}</div>')
        if t.get("data_cutoff"):
            body.append(f'<div><strong>数据截止</strong>：{_safe(t["data_cutoff"])}</div>')
        body.append('</div>')
    body.append('</section>')

    # 产业链图谱
    chain = theme_data.get("chain") or []
    if chain:
        body.append('<section>')
        body.append('<h2>📊 产业链结构</h2>')
        body.append('<div style="display:flex;flex-direction:column;gap:8px;margin:12px 0;">')
        for layer in chain:
            items_html = ""
            note_html = ""
            if isinstance(layer.get("items"), list):
                for it in layer["items"]:
                    if isinstance(it, dict):
                        cls = "node bottleneck" if it.get("bottleneck") else "node"
                        items_html += f'<span class="{cls}">{_safe(it.get("name", ""))}</span> '
                    else:
                        items_html += f'<span class="node">{_safe(it)}</span> '
            if layer.get("note"):
                note_html = (
                    '<div style="font-size:11px;color:var(--text2);align-self:center;">'
                    + _safe(layer.get("note", "")) + '</div>'
                )
            body.append(
                f'<div style="background:var(--card);border:1px solid var(--border);border-radius:8px;'
                f'padding:10px 14px;display:flex;align-items:flex-start;gap:12px;">'
                f'<div style="font-weight:700;font-size:12px;color:var(--text2);min-width:100px;flex-shrink:0;">{_safe(layer.get("layer", ""))}</div>'
                f'<div style="flex:1;display:flex;flex-wrap:wrap;gap:6px;">{items_html}</div>'
                f'{note_html}'
                f'</div>'
            )
        body.append('</div>')
        body.append('<p style="font-size:12px;color:var(--text2);">⚡ 红色 = 瓶颈节点</p>')
        body.append('</section>')

    # 候选标的卡片
    candidates = theme_data.get("candidates") or []
    if candidates:
        body.append('<section>')
        body.append('<h2>🎯 A 股候选标的（沪深主板）</h2>')
        body.append('<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:14px;margin:12px 0;">')
        for c in candidates:
            tier = c.get("tier", "")
            border_color = "var(--red)" if tier == "优先" else ("var(--amber)" if tier == "观察" else "var(--green)")
            tier_bg = "var(--red-bg)" if tier == "优先" else ("var(--amber-bg)" if tier == "观察" else "var(--green-bg)")
            metrics = c.get("metrics") or {}
            archetype_html = ""
            if c.get("archetype"):
                archetype_html = '<div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:4px;">'
                for a in c["archetype"]:
                    archetype_html += f'<span style="background:var(--purple-bg);color:var(--purple);padding:2px 8px;border-radius:4px;font-size:11px;">{_safe(a)}</span>'
                archetype_html += '</div>'
            trigger_html = ""
            if c.get("triggers"):
                trigger_html = f'<div style="font-size:12px;color:var(--amber);margin-top:8px;padding:6px 8px;background:var(--amber-bg);border-radius:4px;">⚠️ {_safe(c["triggers"])}</div>'
            body.append(
                f'<div class="card" style="border-left:4px solid {border_color};">'
                f'<span class="tier" style="background:{tier_bg};color:{border_color};font-weight:700;padding:2px 8px;border-radius:4px;font-size:11px;">{_safe(tier)}</span>'
                f'<h4 style="margin:8px 0 4px;">{_safe(c.get("name"))}</h4>'
                f'<div class="code">{_safe(c.get("code"))} · {_safe(c.get("market"))} · {_safe(c.get("sector"))}</div>'
                f'<div class="price">¥{research_utils.number(metrics.get("price"))} '
                f'<span class="change" style="font-size:13px;color:{"var(--up)" if metrics.get("change_pct", 0) > 0 else "var(--down)"};">'
                f'{(metrics.get("change_pct", 0) or 0):+.2f}%</span></div>'
                f'<div class="info" style="margin-top:6px;">'
                f'<span>市值 {metrics.get("total_mv", "—")}亿</span>'
                f'<span>PE {metrics.get("pe_ttm", "—")}</span>'
                f'<span>换手 {metrics.get("turnover", "—")}%</span>'
                f'</div>'
                f'<div style="font-size:13px;color:var(--text);margin-top:10px;padding:8px;background:var(--blue-bg);border-radius:6px;border-left:3px solid var(--blue);">'
                f'{_safe(c.get("logic", ""))}</div>'
                f'{archetype_html}'
                f'{trigger_html}'
                f'</div>'
            )
        body.append('</div>')
        body.append('</section>')

    # 三道闸门
    gates = theme_data.get("gates") or []
    if gates:
        body.append('<section>')
        body.append('<h2>🚦 三道闸门检验</h2>')
        body.append('<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:14px;margin:12px 0;">')
        for g in gates:
            cases_html = ""
            for case in g.get("cases") or []:
                result = case.get("result", "")
                color = "var(--green)" if result == "pass" else ("var(--amber)" if result == "half" else "var(--red)")
                word = "✅ 通过" if result == "pass" else ("⚠️ 半通过" if result == "half" else "❌ 不通过")
                cases_html += f'<div style="margin-bottom:12px;padding-bottom:12px;border-bottom:1px dashed var(--border);"><div style="font-weight:600;color:{color};">{word} · {_safe(case.get("candidate"))}</div><div style="font-size:12px;color:var(--text2);margin-top:4px;">{_safe(case.get("comment"))}</div></div>'
            body.append(
                f'<div class="card">'
                f'<h4>{_safe(g.get("name"))}</h4>'
                f'<div>{cases_html}</div>'
                f'</div>'
            )
        body.append('</div>')
        body.append('</section>')

    # 入场时机汇总
    entries = theme_data.get("entries") or []
    if entries:
        body.append('<section>')
        body.append('<h2>📅 入场时机汇总</h2>')
        body.append('<table>')
        body.append('<thead><tr><th>标的</th><th>模式</th><th>阶段</th><th>入场建议</th><th>目标价区间</th></tr></thead>')
        body.append('<tbody>')
        for e in entries:
            stage = e.get("stage", "")
            stage_cls = ""
            if stage == "early" or stage == "early-mid":
                stage_cls = "color:var(--green);font-weight:600;"
            elif stage == "basing":
                stage_cls = "color:var(--blue);font-weight:600;"
            elif stage == "extended":
                stage_cls = "color:var(--red);font-weight:600;"
            body.append(
                f'<tr><td><strong>{_safe(e.get("candidate"))}</strong></td>'
                f'<td>{_safe(e.get("mode"))}</td>'
                f'<td style="{stage_cls}">{_safe(stage)}</td>'
                f'<td>{_safe(e.get("entry"))}</td>'
                f'<td>{_safe(e.get("target"))}</td></tr>'
            )
        body.append('</tbody></table>')
        body.append('<p style="font-size:12px;color:var(--red);margin-top:8px;">⚠️ 目标价为情景推演，非承诺。高 beta 主题目标价波动极大。</p>')
        body.append('</section>')

    return "\n".join(body)


def _safe(v):
    return research_utils.esc(v)


def main():
    parser = argparse.ArgumentParser(description="主题深度研究")
    parser.add_argument("--theme", default="hbm", help="主题名（themes/{name}.json）")
    parser.add_argument("--date", default=None)
    parser.add_argument("--output-base", default=DEFAULT_OUTPUT_BASE)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    date_str = args.date or datetime.now().strftime("%Y-%m-%d")
    theme_file = os.path.join(THEMES_DIR, f"{args.theme}.json")

    print(f"=== 股票研究自动化 · 主题研究 ===")
    print(f"主题: {args.theme} · 文件: {theme_file}")

    data = load_theme(theme_file)
    if data.get("errors"):
        print(f"加载失败: {data['errors']}")
        return 1

    if args.dry_run:
        import json
        print(json.dumps(data, ensure_ascii=False, indent=2)[:2000])
        return 0

    body_html = render_body_html(data)
    renderer = HtmlRenderer(templates_dir=TEMPLATES_DIR)
    theme_name = (data.get("theme") or {}).get("name", args.theme)
    final_html = renderer.render("base.html", {
        "title": f"{theme_name} · 静态主题资料",
        "subtitle": (data.get("theme") or {}).get("subtitle", ""),
        "report_date": date_str,
        "generated_at": html_render.now_iso(),
        "body": body_html,
    })

    out_path = html_render.make_report_path(
        args.output_base, date_str, f"theme_{args.theme}.html"
    )
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(final_html)
    print(f"\n报告已生成: {out_path}")
    print(f"   报告大小: {len(final_html)} 字符")
    return 0


if __name__ == "__main__":
    sys.exit(main())
