#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
llm_report.py — LLM 研报生成层（MiniMax M3）

设计原则：
1. 只基于已抓到的真实数据生成解读，不让 LLM 编造数字
2. LLM 失败时优雅降级（返回 None），不影响基础报告
3. 剥离 M3 的 <think>...</think> 思考标签，只保留正文
4. 输出结构化 dict，由 daily_review 渲染成 HTML
"""
import json
import os
import re
from typing import Optional

from llm_client import load_llm_from_config, LLMConfigError


def _strip_think(text: str) -> str:
    """剥离 MiniMax M3 的 <think>...</think> 思考标签。"""
    if not text:
        return ""
    # 去掉所有 <think>...</think> 块
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    return cleaned.strip()


def _fmt_pct(v, digits=2):
    if v is None:
        return "—"
    return f"{v:+.{digits}f}%"


def _fmt_num(v, digits=2):
    if v is None:
        return "—"
    if isinstance(v, float):
        if abs(v) >= 1000:
            return f"{v:,.0f}"
        return f"{v:.{digits}f}"
    return str(v)


def build_prompt(data: dict) -> str:
    """把 daily_review 抓到的数据聚合成给 LLM 的 prompt。"""
    lines = []
    lines.append(f"日期：{data.get('report_date', '今日')}")
    lines.append("")

    # 1. 指数
    indices = data.get("indices") or []
    if indices:
        lines.append("## 一、A股主要指数")
        for idx in indices:
            lines.append(
                f"- {idx.get('name')}: {_fmt_num(idx.get('price'))} "
                f"({_fmt_pct(idx.get('change_pct'))})"
            )
        lines.append("")

    # 2. 市场宽度
    stats = data.get("stats") or {}
    if stats:
        lines.append("## 二、自选股市场宽度")
        lines.append(
            f"上涨 {stats.get('up_count')} / 下跌 {stats.get('down_count')} / "
            f"平盘 {stats.get('flat_count')} · 赚钱效应 {stats.get('up_ratio')}% · "
            f"总成交 {stats.get('total_amount_yi')} 亿"
        )
        lines.append("")

    # 3. 自选股涨跌榜
    top10 = data.get("top10") or []
    bottom10 = data.get("bottom10") or []
    if top10:
        lines.append("## 三、自选股涨幅前 5")
        for s in top10[:5]:
            lines.append(f"- {s.get('name')}({s.get('code')}): {_fmt_pct(s.get('change_pct'))} 板块:{s.get('sector')}")
        lines.append("")
    if bottom10:
        lines.append("## 四、自选股跌幅前 5")
        for s in bottom10[:5]:
            lines.append(f"- {s.get('name')}({s.get('code')}): {_fmt_pct(s.get('change_pct'))} 板块:{s.get('sector')}")
        lines.append("")

    # 4. 板块行情阶段对比
    sc = data.get("sector_compare") or {}
    if sc.get("items"):
        lines.append("## 五、行业板块阶段（今日涨跌幅 + 阶段判断）")
        for item in sc["items"][:10]:
            lines.append(
                f"- {item.get('name')}: 今日{_fmt_pct(item.get('change_1d'))} [{item.get('stage')}]"
            )
        lines.append("")

    # 5. 跨市场联动
    cm = data.get("cross_market") or {}
    if cm.get("items"):
        lines.append("## 六、跨市场联动")
        for item in cm["items"]:
            lines.append(f"- {item.get('name')}: {_fmt_num(item.get('price'))} ({_fmt_pct(item.get('change_pct'))})")
        lines.append("")

    # 6. 重点 ETF
    etf = data.get("key_etfs") or {}
    if etf.get("items"):
        lines.append("## 七、重点 ETF")
        for item in etf["items"][:8]:
            lines.append(
                f"- {item.get('name')}({_safe_code(item)}): {_fmt_pct(item.get('change_pct'))} "
                f"成交{_fmt_num(item.get('amount_yi'))}亿"
            )
        lines.append("")

    # 7. 筹码结构
    chip = data.get("chip") or {}
    if chip.get("converging"):
        lines.append("## 八、筹码收敛（股东户数降幅最大，主力控盘信号）")
        for item in chip["converging"][:5]:
            lines.append(f"- {item.get('name')}({_safe_code(item)}): 户数变化 {_fmt_pct(item.get('holder_change_pct'))}")
        lines.append("")
    if chip.get("diverging"):
        lines.append("## 九、筹码发散（股东户数增幅最大，散户进场信号）")
        for item in chip["diverging"][:5]:
            lines.append(f"- {item.get('name')}({_safe_code(item)}): 户数变化 +{_fmt_pct(item.get('holder_change_pct'))}")
        lines.append("")

    # 8. 风险信号
    risk = data.get("risk_signals") or []
    if risk:
        lines.append("## 十、自选股风险信号")
        for r in risk[:8]:
            lines.append(f"- {r.get('name')}({_safe_code(r)}): {_fmt_pct(r.get('change_pct'))} · {r.get('signals')}")
        lines.append("")

    return "\n".join(lines)


def _safe_code(item: dict) -> str:
    return str(item.get("code") or "")


SYSTEM_PROMPT = """你是一位严谨的 A 股复盘分析师。基于用户提供的真实市场数据，写一份盘后复盘解读。

铁律（必须遵守）：
1. 只使用用户提供的数据，绝不编造任何数字、事件、日期、股价、资金流。
2. 不知道的事件不要提；没有数据支撑的判断不要说"因为美联储/因为政策"。
3. 区分事实与推测：事实直接陈述，推测必须标注"推测"或"可能"。
4. 不做买卖指令，只做观察建议；涉及具体操作时说"关注"而非"买入/卖出"。
5. A股惯例：涨=红，跌=绿。

输出格式（严格按此结构，用 Markdown）：
## 今日市场一句话
（一句概括，不超过 40 字）

## 大盘定调
（指数 + 市场宽度 + 跨市场联动的综合判断，2-3 句）

## 板块阶段解读
（哪些板块主升浪/退潮/超跌反弹，基于数据，2-4 句）

## 资金面观察
（ETF 成交 + 筹码收敛/发散信号，2-3 句）

## 自选股焦点
（涨幅榜/跌幅榜/风险信号里值得关注的 2-3 只，每只 1 句）

## 明日观察要点
（3 条以内，每条一句话，基于数据的延续性观察，不是操作建议）

## 风险提示
（1-2 句，数据缺口或异常信号）"""


EVENT_SYSTEM_PROMPT = """你是一位严谨的 A 股事件分析师。用户提供新浪财经 7x24 快讯原始列表和当前 A 股自选股/板块上下文。

铁律（必须遵守）：
1. 只使用用户提供的快讯原文，绝不编造事件、数字、日期、人物发言。
2. 不要重复快讯原文，要用 1-2 句话概括事件核心，再用 1-2 句话分析对 A 股/相关板块/自选股的影响。
3. 区分事件类型：央行货币/海外宏观/地缘贸易/政策产业/大宗商品/公司公告/其他。
4. 按对 A 股的实际影响排序（不是按时间顺序）。海外纯公司新闻（如某美股财报）如果对 A 股无传导，直接丢弃。
5. 不做买卖指令，只做"关注/警惕/利好/利空"的中性判断。
6. A股惯例：涨=红，跌=绿。影响用"利好/利空/中性"标注。

输出格式（严格按此 Markdown 结构）：
## 今日重大事件 Top N（N ≤ 10）
（按对 A 股影响从大到小排列）

### 1. [事件类型] 事件标题
**时间**：YYYY-MM-DD HH:MM
**核心**：1-2 句话概括
**影响**：对 A 股/相关板块/自选股的影响分析，标注【利好/利空/中性】
**关联**：涉及的相关板块或自选股名称（如有）

### 2. ...
（同上结构）

## 海外宏观速览
（如果有美联储/美股/地缘事件，汇总 1-2 句；没有就写"今日无重大海外宏观事件"）

## 政策与产业动态
（如果有政策/产业事件，汇总 1-2 句；没有就写"今日无重大政策产业事件"）

## 事件信号总结
（1-2 句话概括今天事件面对 A 股的整体信号：偏多/偏空/中性/分歧）"""


def _build_event_prompt(feed_items: list, context: dict) -> str:
    """把快讯列表 + 自选股/板块上下文打包成给 LLM 的 prompt。"""
    lines = []
    lines.append("## 当前 A 股上下文")
    watchlist = context.get("watchlist") or []
    if watchlist:
        lines.append(f"自选股（{len(watchlist)} 只）：")
        for s in watchlist[:30]:
            name = s.get("name") or ""
            sector = s.get("sector") or ""
            lines.append(f"- {name}（{sector}）" if sector else f"- {name}")
    sectors = context.get("sectors") or []
    if sectors:
        lines.append(f"\n关注板块：{'、'.join(sectors[:20])}")
    lines.append("")
    lines.append("=" * 60)
    lines.append("")
    lines.append(f"## 今日 7x24 快讯原文（共 {len(feed_items)} 条，按时间倒序）")
    lines.append("")
    for i, item in enumerate(feed_items, 1):
        time_str = item.get("time") or ""
        text = item.get("text") or ""
        stocks = item.get("related_stocks") or []
        stock_names = "、".join(s.get("name", "") for s in stocks if s.get("name"))
        related = f" [关联:{stock_names}]" if stock_names else ""
        lines.append(f"{i}. [{time_str}]{related} {text}")
    return "\n".join(lines)


def generate_event_analysis(feed_items: list, context: dict, config_path: str = None) -> Optional[dict]:
    """
    调 MiniMax M3 分析快讯，筛选 + 解读重大事件。
    feed_items: news_fetch.fetch_sina_feed 返回的 items 列表
    context: {"watchlist": [...], "sectors": [...]} 自选股/板块上下文
    返回 {"text": Markdown, "model": ..., "prompt_chars": int, "feed_count": int} 或 None（失败降级）。
    """
    if not feed_items:
        return None
    if config_path is None:
        here = os.path.dirname(os.path.abspath(__file__))
        config_path = os.path.join(os.path.dirname(here), "config.yaml")
    try:
        client = load_llm_from_config(config_path)
    except Exception as exc:
        print(f"  [llm-event] 配置加载失败: {exc}")
        return None
    if not client.is_configured():
        print("  [llm-event] 未配置 api_key，跳过事件溯源")
        return None

    prompt = _build_event_prompt(feed_items, context)
    print(f"  [llm-event] 调 {client.model} 筛选+解读事件（{len(feed_items)} 条快讯，prompt {len(prompt)} 字符）...")
    try:
        raw = client.chat(prompt, system=EVENT_SYSTEM_PROMPT)
    except Exception as exc:
        print(f"  [llm-event] 调用失败: {exc}")
        return None

    text = _strip_think(raw)
    if not text:
        print("  [llm-event] 返回为空")
        return None
    return {
        "text": text,
        "model": client.model,
        "prompt_chars": len(prompt),
        "feed_count": len(feed_items),
    }


def generate_report(data: dict, config_path: str = None) -> Optional[dict]:
    """
    调 MiniMax M3 生成复盘解读。
    返回 {"text": 研报记者, "model": ..., "tokens": ...} 或 None（失败降级）。
    """
    if config_path is None:
        here = os.path.dirname(os.path.abspath(__file__))
        config_path = os.path.join(os.path.dirname(here), "config.yaml")
    try:
        client = load_llm_from_config(config_path)
    except Exception as exc:
        print(f"  [llm] 配置加载失败: {exc}")
        return None
    if not client.is_configured():
        print("  [llm] 未配置（config.yaml 的 llm.api_key 为空），跳过 AI 解读")
        return None

    prompt = build_prompt(data)
    if not prompt.strip():
        print("  [llm] 无可用数据，跳过")
        return None

    print(f"  [llm] 调 {client.model} 生成复盘解读（prompt {len(prompt)} 字符）...")
    try:
        raw = client.chat(prompt, system=SYSTEM_PROMPT)
    except LLMConfigError as exc:
        print(f"  [llm] 配置错误: {exc}")
        return None
    except RuntimeError as exc:
        print(f"  [llm] 调用失败: {exc}")
        return None

    text = _strip_think(raw)
    if not text:
        print("  [llm] 返回为空")
        return None
    return {
        "text": text,
        "model": client.model,
        "prompt_chars": len(prompt),
    }


def _md_inline(text: str) -> str:
    """处理行内 Markdown：**粗体** 和 *斜体*，先转义 HTML 再替换。"""
    import html as _html
    escaped = _html.escape(text)
    # **粗体**（先处理，避免和 *斜体* 冲突）
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    # *斜体*
    escaped = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<em>\1</em>", escaped)
    return escaped


def render_llm_html(llm_result: dict) -> str:
    """把 LLM 研报渲染成 HTML 片段（嵌进 daily_review 报告）。"""
    if not llm_result or not llm_result.get("text"):
        return ""
    text = llm_result["text"]
    lines = text.split("\n")
    html_parts = []
    list_state = None  # None / "ul" / "ol"

    def close_list():
        nonlocal list_state
        if list_state == "ul":
            html_parts.append("</ul>")
        elif list_state == "ol":
            html_parts.append("</ol>")
        list_state = None

    for raw in lines:
        line = raw.strip()
        if not line:
            close_list()
            continue
        if line.startswith("### "):
            close_list()
            html_parts.append(f"<h4>{_md_inline(line[4:])}</h4>")
        elif line.startswith("## "):
            close_list()
            html_parts.append(f"<h3>{_md_inline(line[3:])}</h3>")
        elif line.startswith("- "):
            if list_state != "ul":
                close_list()
                html_parts.append("<ul>")
                list_state = "ul"
            html_parts.append(f"<li>{_md_inline(line[2:])}</li>")
        elif re.match(r"^\d+\.\s", line):
            if list_state != "ol":
                close_list()
                html_parts.append("<ol>")
                list_state = "ol"
            content = line[line.index(".") + 1:].strip()
            html_parts.append(f"<li>{_md_inline(content)}</li>")
        else:
            close_list()
            html_parts.append(f"<p>{_md_inline(line)}</p>")
    close_list()
    body = "\n".join(html_parts)
    return (
        '<section class="llm-section">'
        '<h2>🤖 AI 复盘解读（MiniMax M3）</h2>'
        f'<div class="llm-body">{body}</div>'
        f'<p style="color:var(--text2);font-size:11px;margin-top:10px;">'
        f'由 {llm_result.get("model", "LLM")} 基于本报告数据生成，仅为观察参考，不构成投资建议。'
        f'</p></section>'
    )


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "event":
        # 事件溯源自测
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from news_fetch import fetch_sina_feed
        feed = fetch_sina_feed(200)
        print(f"抓到 {feed['total']} 条快讯，错误 {len(feed['errors'])}")
        ctx = {
            "watchlist": [{"name": "贵州茅台", "sector": "白酒"}, {"name": "中芯国际", "sector": "半导体"}],
            "sectors": ["半导体设备", "军工", "医药"],
        }
        result = generate_event_analysis(feed["items"], ctx)
        if result:
            print("=== 事件溯源生成成功 ===")
            print(result["text"][:1500])
        else:
            print("事件溯源生成失败")
        sys.exit(0)

    # 复盘自测：构造一个最小数据包
    test_data = {
        "report_date": "2026-07-21",
        "indices": [
            {"name": "上证指数", "price": 3864.37, "change_pct": 1.79},
            {"name": "创业板指", "price": 3685.97, "change_pct": 7.05},
        ],
        "stats": {"up_count": 30, "down_count": 5, "flat_count": 4, "up_ratio": 76.9, "total_amount_yi": 520},
        "top10": [{"name": "测试股", "code": "300001", "change_pct": 10.5, "sector": "半导体"}],
        "bottom10": [],
        "sector_compare": {"items": [{"name": "半导体设备", "change_1d": 14.75, "stage": "超跌反弹"}]},
        "cross_market": {"items": [{"name": "纳斯达克", "price": 22484, "change_pct": 0.44}]},
        "key_etfs": {"items": [{"name": "科创50ETF", "code": "588000", "change_pct": 11.07, "amount_yi": 173}]},
        "chip": {"converging": [{"name": "中国电信", "code": "601728", "holder_change_pct": -69.45}], "diverging": []},
        "risk_signals": [],
    }
    result = generate_report(test_data)
    if result:
        print("=== 生成成功 ===")
        print(result["text"][:800])
        print("\n=== HTML ===")
        print(render_llm_html(result)[:500])
    else:
        print("生成失败（降级）")
