#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
stock-quant-validation / scripts / main.py
多维量化验证 - 主入口

Usage:
    python main.py                                   # 默认用 watchlist.json 全部 39 只
    python main.py --codes 600519,300308,002463     # 自定义代码列表
    python main.py --pool stocks.csv                 # CSV 文件（含 code 列）
"""
import argparse
import csv
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
_SKILL_DIR = os.path.dirname(_HERE)
_SKILLS_DIR = os.path.dirname(_SKILL_DIR)
PROJECT_DIR = os.path.dirname(_SKILLS_DIR)
PYTHON_DIR = os.path.join(PROJECT_DIR, "python")
TEMPLATES_DIR = os.path.join(PYTHON_DIR, "templates")
sys.path.insert(0, PYTHON_DIR)

import data_fetch
import watchlist
import html_render
import research_utils
from html_render import HtmlRenderer

DEFAULT_OUTPUT_BASE = os.path.join(PROJECT_DIR, "reports")
DEFAULT_POOL_PATH = os.path.join(PROJECT_DIR, "watchlist.json")


def load_pool(args) -> list:
    """从不同来源加载股票池"""
    if args.codes:
        raw = [{"code": c.strip(), "name": "", "sector": "custom"} for c in args.codes.split(",") if c.strip()]
    elif args.pool:
        codes = []
        with open(args.pool, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                code = (row.get("code") or "").strip()
                if code:
                    codes.append({
                        "code": code,
                        "name": row.get("name", ""),
                        "sector": row.get("sector", "csv"),
                    })
        raw = codes
    else:
        wl = watchlist.load_watchlist()
        raw = watchlist.get_all_with_meta(wl)
    clean = []
    seen = set()
    for item in raw:
        code = data_fetch.normalize_code(item.get("code", ""))
        if not data_fetch.is_valid_code(code) or code in seen:
            continue
        seen.add(code)
        clean.append({**item, "code": code})
    return clean


# === 评分函数（每项返回 0~该项满分） ===
def score_technical(rt: dict, tech: dict) -> dict:
    """
    技术面评分（满分 40）。
    - MA 多排（close > MA5 > MA10 > MA20）：20
    - MACD 金叉（DIF > DEA 且 BAR > 0）：10
    - RSI 中性（30-70 之间）：10
    """
    breakdown = {}
    score = 0
    close = rt.get("price") or tech.get("close")
    ma5 = tech.get("ma5")
    ma10 = tech.get("ma10")
    ma20 = tech.get("ma20")
    if all([close, ma5, ma10, ma20]):
        if close > ma5 > ma10 > ma20:
            breakdown["ma_alignment"] = 20
            score += 20
        elif close > ma5 > ma10:
            breakdown["ma_alignment"] = 12
            score += 12
        elif close > ma5:
            breakdown["ma_alignment"] = 5
            score += 5
        else:
            breakdown["ma_alignment"] = 0
    else:
        breakdown["ma_alignment"] = None

    macd_dif = tech.get("macd_dif")
    macd_dea = tech.get("macd_dea")
    macd_bar = tech.get("macd_bar")
    if all(v is not None for v in [macd_dif, macd_dea, macd_bar]):
        if macd_dif > macd_dea and macd_bar > 0:
            breakdown["macd_cross"] = 10
            score += 10
        elif macd_dif > macd_dea:
            breakdown["macd_cross"] = 5
            score += 5
        else:
            breakdown["macd_cross"] = 0
    else:
        breakdown["macd_cross"] = None

    rsi = tech.get("rsi14")
    if rsi is not None:
        if 40 <= rsi <= 65:
            breakdown["rsi_neutral"] = 10
            score += 10
        elif 30 <= rsi <= 70:
            breakdown["rsi_neutral"] = 6
            score += 6
        elif rsi > 70:
            breakdown["rsi_neutral"] = 2
            score += 2
        else:
            breakdown["rsi_neutral"] = 0
    else:
        breakdown["rsi_neutral"] = None
    return {"score": score, "max": 40, "breakdown": breakdown}


def score_fund_flow(rt: dict, ff: dict) -> dict:
    """
    资金流评分（满分 35）。
    - 主力净流入（按 5日累计）：20
    - 量比放大：15
    """
    breakdown = {}
    score = 0
    recent = (ff or {}).get("recent") or []
    if recent:
        # 5日累计（最近 5 条）
        last5 = recent[-5:] if len(recent) >= 5 else recent
        total_main = sum((row.get("main") or 0) for row in last5)
        if total_main > 0:
            ratio = min(total_main / 5e8, 1.0)  # 5 亿满
            breakdown["main_5d"] = round(ratio * 20, 1)
            score += breakdown["main_5d"]
        else:
            breakdown["main_5d"] = 0
    else:
        breakdown["main_5d"] = None

    vol_ratio = rt.get("vol_ratio")
    if vol_ratio is not None:
        if vol_ratio >= 1.5:
            breakdown["vol_ratio"] = 15
            score += 15
        elif vol_ratio >= 1.0:
            breakdown["vol_ratio"] = 10
            score += 10
        elif vol_ratio >= 0.7:
            breakdown["vol_ratio"] = 5
            score += 5
        else:
            breakdown["vol_ratio"] = 0
    else:
        breakdown["vol_ratio"] = None
    return {"score": score, "max": 35, "breakdown": breakdown}


def score_valuation(rt: dict) -> dict:
    """
    估值评分（满分 25）。
    - PE 合理（10-50 之间）：15
    - PB 合理（1-8 之间）：10
    """
    breakdown = {}
    score = 0
    pe = rt.get("pe_ttm")
    if pe is not None and pe > 0:
        if 10 <= pe <= 50:
            breakdown["pe"] = 15
            score += 15
        elif 5 <= pe <= 80:
            breakdown["pe"] = 8
            score += 8
        else:
            breakdown["pe"] = 0
    else:
        breakdown["pe"] = None

    pb = rt.get("pb")
    if pb is not None and pb > 0:
        if 1 <= pb <= 8:
            breakdown["pb"] = 10
            score += 10
        elif pb <= 15:
            breakdown["pb"] = 5
            score += 5
        else:
            breakdown["pb"] = 0
    else:
        breakdown["pb"] = None
    return {"score": score, "max": 25, "breakdown": breakdown}


def tier_label(total: int) -> str:
    if total >= 80:
        return "L4"
    if total >= 65:
        return "L3"
    if total >= 50:
        return "L2"
    if total >= 35:
        return "L1"
    return "L0"


def tier_color(tier: str) -> str:
    return {
        "L4": "var(--green)",
        "L3": "var(--blue)",
        "L2": "var(--amber)",
        "L1": "var(--text2)",
        "L0": "var(--red)",
        "NA": "var(--text2)",
    }.get(tier, "var(--text2)")


def available_points(*scores: dict) -> int:
    weights = {
        "ma_alignment": 20, "macd_cross": 10, "rsi_neutral": 10,
        "main_5d": 20, "vol_ratio": 15, "pe": 15, "pb": 10,
    }
    total = 0
    for score in scores:
        for key, value in score.get("breakdown", {}).items():
            if value is not None:
                total += weights.get(key, 0)
    return total


def render_body_html(data: dict) -> str:
    body = []
    quality = data["data_quality"]
    body.append(
        f'<div class="verdict"><h2>数据质量：{_safe(quality["status"])}</h2>'
        f'<p>{_safe(quality["label"])} · 可评分 {quality["valid"]}/{quality["total"]}</p></div>'
    )
    body.append(f'<div class="verdict">')
    body.append(f'<h2>三维条件筛选 · {data["pool_size"]} 只标的</h2>')
    body.append(f'<p style="font-size:14px;">评分维度: 技术面 40 + 资金流 35 + 估值 25 = 100</p>')
    body.append(f'<p style="font-size:13px;opacity:0.85;">扫描时间: {data["generated_at"]}</p>')
    body.append(f'</div>')

    # 分层汇总
    tier_counts = {"L4": 0, "L3": 0, "L2": 0, "L1": 0, "L0": 0, "NA": 0}
    for r in data["results"]:
        tier_counts[r["tier"]] = tier_counts.get(r["tier"], 0) + 1
    body.append('<section><h2>一、分层汇总</h2>')
    body.append('<div class="summary-grid">')
    for tier, color, desc in [
        ("L4", "var(--green)", "高分观察 (≥80)"),
        ("L3", "var(--blue)", "较高分观察 (65-79)"),
        ("L2", "var(--amber)", "中性观察 (50-64)"),
        ("L1", "var(--text2)", "低分观察 (35-49)"),
        ("L0", "var(--red)", "弱势观察 (<35)"),
        ("NA", "var(--text2)", "数据不足"),
    ]:
        body.append(
            f'<div class="summary-box">'
            f'<div class="label">{tier} · {desc}</div>'
            f'<div class="value" style="color:{color};">{tier_counts.get(tier, 0)} 只</div>'
            f'</div>'
        )
    body.append('</div></section>')

    # 详细评分表
    body.append('<section><h2>二、详细评分（按总分排序）</h2>')
    body.append('<table>')
    body.append('<thead><tr><th>排名</th><th>代码</th><th>名称</th><th>板块</th>'
                '<th>技术面</th><th>资金流</th><th>估值</th>'
                '<th>归一分</th><th>覆盖率</th><th>分层</th><th>研究状态</th></tr></thead>')
    body.append('<tbody>')
    for i, r in enumerate(data["results"], 1):
        tech = r["tech_score"]["score"]
        ff = r["ff_score"]["score"]
        val = r["val_score"]["score"]
        total = r["total_score"]
        tier = r["tier"]
        tech_text = f"{tech}/40" if r["tech_available"] else "-/40"
        ff_text = f"{ff}/35" if r["ff_available"] else "-/35"
        val_text = f"{val}/25" if r["val_available"] else "-/25"
        total_text = f"{total}/100" if tier != "NA" else "-"
        body.append(
            f'<tr><td>{i}</td>'
            f'<td>{_safe(r["code"])}</td>'
            f'<td><strong>{_safe(r["name"]) or "—"}</strong></td>'
            f'<td>{_safe(r.get("sector", "—"))}</td>'
            f'<td>{tech_text}</td>'
            f'<td>{ff_text}</td>'
            f'<td>{val_text}</td>'
            f'<td><strong style="color:{tier_color(tier)};">{total_text}</strong></td>'
            f'<td>{r["coverage_pct"]:.0f}%</td>'
            f'<td><span class="tag" style="background:{tier_color(tier)}22;color:{tier_color(tier)};font-weight:700;">{tier}</span></td>'
            f'<td style="font-size:12px;">{_safe(r["action"])}</td>'
            f'</tr>'
        )
    body.append('</tbody></table>')
    body.append('</section>')

    # 分层操作建议
    body.append('<section><h2>三、分层操作建议</h2>')
    body.append('<table>')
    body.append('<thead><tr><th>标的</th><th>分层</th><th>得分</th><th>触发条件</th><th>研究状态</th><th>失效/复核线</th></tr></thead>')
    body.append('<tbody>')
    for r in data["results"]:
        if r["tier"] in ("L0", "L1", "NA"):
            continue   # 不显示不碰的
        body.append(
            f'<tr><td><strong>{_safe(r["code"])} {_safe(r["name"])}</strong></td>'
            f'<td><span style="color:{tier_color(r["tier"])};font-weight:700;">{r["tier"]}</span></td>'
            f'<td>{r["total_score"]}</td>'
            f'<td style="font-size:12px;">{_safe(r["trigger"])}</td>'
            f'<td>{_safe(r["action"])}</td>'
            f'<td>{_safe(r["stop_loss"]) if r["stop_loss"] else "—"}</td>'
            f'</tr>'
        )
    body.append('</tbody></table>')
    body.append('</section>')

    # 方法论说明
    body.append('<section><h2>四、评分方法论</h2>')
    body.append('<h3>技术面（满分 40）</h3>')
    body.append('<ul style="line-height:1.7;">')
    body.append('<li>MA 多排（close > MA5 > MA10 > MA20）：20 分（次级排 12，仅站上 MA5：5）</li>')
    body.append('<li>MACD 金叉（DIF > DEA 且 BAR > 0）：10 分（仅 DIF > DEA：5）</li>')
    body.append('<li>RSI 中性（40-65 最优）：10 分（30-70 次之 6，超买 2）</li>')
    body.append('</ul>')
    body.append('<h3>资金流（满分 35）</h3>')
    body.append('<ul style="line-height:1.7;">')
    body.append('<li>5 日主力净流入（满 5 亿=20 分）：20 分</li>')
    body.append('<li>量比（≥1.5：15 分；≥1.0：10 分；≥0.7：5 分）</li>')
    body.append('</ul>')
    body.append('<h3>估值（满分 25）</h3>')
    body.append('<ul style="line-height:1.7;">')
    body.append('<li>PE TTM 合理（10-50：15 分；5-80：8 分）</li>')
    body.append('<li>PB 合理（1-8：10 分；≤15：5 分）</li>')
    body.append('</ul>')
    body.append('<h3>分层阈值</h3>')
    body.append('<ul style="line-height:1.7;">')
    body.append('<li>L4 高分观察：≥80</li>')
    body.append('<li>L3 较高分观察：65-79</li>')
    body.append('<li>L2 中性观察：50-64</li>')
    body.append('<li>L1 低分观察：35-49</li>')
    body.append('<li>L0 弱势观察：<35；NA 表示覆盖率不足 80%</li>')
    body.append('</ul>')
    body.append('<p style="font-size:12px;color:var(--text2);margin-top:12px;">缺失项不计分；仅当可用指标权重覆盖率达到 80% 时才归一化分层。该分数是观察排序，不代表胜率、机构参与或买卖建议。</p>')
    body.append('</section>')

    return "\n".join(body)


def _safe(v):
    return research_utils.esc(v)


def derive_action(rt: dict, total: int, tier: str) -> tuple:
    """根据评分返回操作建议和止损"""
    if tier == "NA":
        return ("数据不足，不形成判断", "补齐数据后复核")
    if tier == "L4":
        return ("重点观察，等待收盘确认", "跌破 MA20 后重新评估")
    if tier == "L3":
        return ("观察，等待趋势确认", "跌破 MA20 后重新评估")
    if tier == "L2":
        return ("观察，等待方向明确", "—")
    if tier == "L1":
        return ("暂不参与", "—")
    return ("规避", "—")


def derive_trigger(tech: dict, rt: dict) -> str:
    """触发条件：基于 MA20 / MACD / RSI"""
    parts = []
    ma20 = tech.get("ma20")
    price = rt.get("price")
    if ma20 and price:
        if price > ma20:
            parts.append(f"站上 MA20({ma20:.1f})")
        else:
            parts.append(f"站回 MA20({ma20:.1f})")
    rsi = tech.get("rsi14")
    if rsi is not None:
        if rsi > 70:
            parts.append(f"RSI 超买({rsi:.0f})，等回踩")
        elif rsi < 30:
            parts.append(f"RSI 超卖({rsi:.0f})，等待企稳")
        else:
            parts.append(f"RSI 中性({rsi:.0f})")
    return "；".join(parts) if parts else "—"


def main():
    parser = argparse.ArgumentParser(description="多维量化验证")
    parser.add_argument("--codes", default=None, help="逗号分隔代码列表")
    parser.add_argument("--pool", default=None, help="CSV 文件路径（含 code 列）")
    parser.add_argument("--date", default=None)
    parser.add_argument("--output-base", default=DEFAULT_OUTPUT_BASE)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--workers", type=int, default=4, help="并发请求数（默认 4，最大 6）")
    args = parser.parse_args()

    try:
        date_str = research_utils.require_live_date(args.date)
    except ValueError as exc:
        parser.error(str(exc))

    print(f"=== 股票研究自动化 · 多维量化验证 ===")
    print(f"日期: {date_str}")

    pool = load_pool(args)
    if not pool:
        parser.error("股票池为空或代码均无效")
    print(f"股票池: {len(pool)} 只")

    print(f"[1/3] 抓取实时行情...")
    codes = [p["code"] for p in pool]
    workers = max(1, min(args.workers, 6))
    rt_list = data_fetch.fetch_batch_realtime(codes, delay=0.15, workers=workers)
    rt_by_code = {r.get("code"): r for r in rt_list}

    print(f"[2/3] 抓取技术指标...")
    tech_results = {}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(data_fetch.fetch_technical, code): code for code in codes}
        for future in as_completed(futures):
            code = futures[future]
            try:
                tech_results[code] = future.result()
            except Exception as exc:
                tech_results[code] = {"code": code, "errors": [str(exc)]}

    print(f"[3/3] 抓取资金流...")
    ff_results = {}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(data_fetch.fetch_fund_flow, code, 10): code for code in codes}
        for future in as_completed(futures):
            code = futures[future]
            try:
                ff_results[code] = future.result()
            except Exception as exc:
                ff_results[code] = {"code": code, "errors": [str(exc)]}

    # 评分
    results = []
    for p in pool:
        code = p["code"]
        rt = rt_by_code.get(code) or {}
        tech = tech_results.get(code) or {}
        ff = ff_results.get(code) or {}
        tech_score = score_technical(rt, tech)
        ff_score = score_fund_flow(rt, ff)
        val_score = score_valuation(rt)
        raw_total = tech_score["score"] + ff_score["score"] + val_score["score"]
        available = available_points(tech_score, ff_score, val_score)
        coverage_pct = available
        total = round(raw_total / available * 100, 1) if available >= 80 else 0
        tier = tier_label(total) if available >= 80 else "NA"
        action, stop_loss = derive_action(rt, total, tier)
        trigger = derive_trigger(tech, rt)
        results.append({
            "code": code,
            "name": rt.get("name") or p.get("name", ""),
            "sector": p.get("sector", "—"),
            "tech_score": tech_score,
            "ff_score": ff_score,
            "val_score": val_score,
            "total_score": total,
            "raw_score": raw_total,
            "available_points": available,
            "coverage_pct": coverage_pct,
            "tech_available": available_points(tech_score),
            "ff_available": available_points(ff_score),
            "val_available": available_points(val_score),
            "tier": tier,
            "action": action,
            "stop_loss": stop_loss if stop_loss != "—" else None,
            "trigger": trigger,
            "errors": rt.get("errors", []) + tech.get("errors", []) + ff.get("errors", []),
        })

    # 按总分降序
    results.sort(key=lambda x: (x["tier"] == "NA", -x["total_score"]))

    scorable = sum(1 for item in results if item["tier"] != "NA")

    data = {
        "report_date": date_str,
        "generated_at": html_render.now_iso(),
        "pool_size": len(pool),
        "results": results,
        "data_quality": research_utils.quality_status(scorable, len(results)),
    }

    if args.dry_run:
        import json
        print(json.dumps([{k: v for k, v in r.items() if k != 'tech_score' and k != 'ff_score' and k != 'val_score'} for r in results], ensure_ascii=False, indent=2)[:3000])
        return 0

    body_html = render_body_html(data)
    renderer = HtmlRenderer(templates_dir=TEMPLATES_DIR)
    final_html = renderer.render("base.html", {
        "title": f"{date_str} 多维量化验证",
        "subtitle": f"股票池 {len(pool)} 只 · 技术40+资金35+估值25=100",
        "report_date": date_str,
        "generated_at": data["generated_at"],
        "body": body_html,
    })

    out_path = html_render.make_report_path(
        args.output_base, date_str, "quant_validation.html"
    )
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(final_html)
    print(f"\n报告已生成: {out_path}")
    print(f"   报告大小: {len(final_html)} 字符")
    return 0


if __name__ == "__main__":
    sys.exit(main())
