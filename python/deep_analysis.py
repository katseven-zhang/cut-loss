#!/usr/bin/env python3
"""Generate an auditable single-stock HTML report from the vendored engine."""

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYTHON_DIR = os.path.join(PROJECT_DIR, "python")
VENDOR_SCRIPT = os.path.join(PROJECT_DIR, "vendor", "ashare-analysis", "scripts", "analyze.py")
sys.path.insert(0, PYTHON_DIR)

import data_fetch
import html_render
import research_utils
from html_render import HtmlRenderer


def run_engine(code: str, profile: str) -> tuple[dict, str, int]:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        [sys.executable, VENDOR_SCRIPT, code, "--profile", profile],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240,
        env=env,
    )
    marker = "----- JSON -----"
    if marker not in result.stdout:
        raise RuntimeError((result.stderr or result.stdout or "分析内核无输出")[-1200:])
    payload_text = result.stdout.rsplit(marker, 1)[1].strip().splitlines()[0]
    return json.loads(payload_text), result.stdout, result.returncode


def fmt(value, digits=2):
    return research_utils.number(value, digits=digits)


def render_body(data: dict) -> str:
    esc = research_utils.esc
    quality = data.get("data_quality") or {}
    instrument = data.get("instrument") or {}
    realtime = data.get("realtime") or {}
    status = quality.get("status", "NO_TRADE")
    color = "var(--green)" if status == "READY" else "var(--red)"
    body = [
        f'<div class="verdict" style="border-left:4px solid {color};">',
        f'<h2>{esc(instrument.get("name") or "数据不可用")} {esc(instrument.get("code") or "")}</h2>',
        f'<p>数据质量 {esc(status)} · {esc(quality.get("status_label") or "核心数据缺失")}</p>',
        f'<p>现价 {fmt(realtime.get("price"))} · 涨跌 {fmt(realtime.get("chg_pct"))}% · '
        f'换手 {fmt(realtime.get("turnover"))}% · 量比 {fmt(realtime.get("vol_ratio"))}</p>',
        '</div>',
    ]
    missing = (quality.get("core_missing") or []) + (quality.get("optional_missing") or [])
    if missing:
        body.append('<section><h2>数据缺口</h2><ul>')
        body.extend(f'<li>{esc(item)}</li>' for item in missing)
        body.append('</ul></section>')

    body.append('<section><h2>多周期状态</h2>')
    body.append(f'<p><strong>{esc(data.get("resonance") or "不可判定")}</strong></p>')
    body.append('<table><thead><tr><th>周期</th><th>方向</th><th>RSI</th><th>K线时间</th><th>来源</th></tr></thead><tbody>')
    directions = {1: "偏多", 0: "中性", -1: "偏空", None: "不可用"}
    for item in data.get("mtf") or []:
        body.append(
            f'<tr><td>{esc(item.get("tf"))}</td><td>{directions.get(item.get("dir"), "不可用")}</td>'
            f'<td>{fmt(item.get("rsi"), 0)}</td><td>{esc(item.get("time") or "-")}</td>'
            f'<td>{esc(item.get("source") or "-")}</td></tr>'
        )
    body.append('</tbody></table></section>')

    levels = data.get("reference_levels") or {}
    body.append('<section><h2>参考位</h2><table><thead><tr><th>类型</th><th>名称</th><th>价格</th></tr></thead><tbody>')
    for kind, label in (("resistance", "压力"), ("support", "支撑")):
        for item in levels.get(kind) or []:
            body.append(f'<tr><td>{label}</td><td>{esc(item.get("name"))}</td><td>{fmt(item.get("value"))}</td></tr>')
    body.append('</tbody></table><p style="color:var(--text2);font-size:12px;">参考位不是触发条件，也不保证成交。</p></section>')

    candidates = data.get("candidates") or []
    body.append('<section><h2>条件情景</h2>')
    if not data.get("can_form_direction") or not candidates:
        reasons = "；".join(data.get("no_trade_reasons") or []) or "当前证据未达到情景门槛"
        body.append(f'<p style="color:var(--red);">已停用：{esc(reasons)}</p>')
    else:
        body.append('<table><thead><tr><th>情景</th><th>方向</th><th>收盘确认</th><th>参考</th><th>失效</th><th>目标</th></tr></thead><tbody>')
        for item in candidates:
            targets = " -> ".join(fmt(x) for x in item.get("targets") or [])
            body.append(
                f'<tr><td>{esc(item.get("name"))}</td><td>{esc(item.get("side"))}</td>'
                f'<td>{esc(item.get("trigger"))}</td><td>{fmt(item.get("entry"))}</td>'
                f'<td>{fmt(item.get("stop"))}</td><td>{targets}</td></tr>'
            )
        body.append('</tbody></table>')
    body.append('</section>')

    errors = data.get("errors") or []
    if errors:
        body.append('<section><h2>数据源错误与回退</h2><ul>')
        body.extend(f'<li>{esc(item)}</li>' for item in errors)
        body.append('</ul></section>')
    return "\n".join(body)


def main() -> int:
    parser = argparse.ArgumentParser(description="个股深度条件分析")
    parser.add_argument("code")
    parser.add_argument("--profile", choices=["conservative", "balanced", "active"], default="conservative")
    parser.add_argument("--output-base", default=os.path.join(PROJECT_DIR, "reports"))
    args = parser.parse_args()
    code = data_fetch.normalize_code(args.code)
    if not data_fetch.is_valid_code(code):
        parser.error("请输入有效的 6 位 A 股代码")
    print("[1/3] 获取实时行情与多周期数据...", flush=True)
    data, raw_output, engine_code = run_engine(code, args.profile)
    print("[2/3] 组装数据质量与条件情景...", flush=True)
    report_date = datetime.now().strftime("%Y-%m-%d")
    renderer = HtmlRenderer()
    name = (data.get("instrument") or {}).get("name") or code
    final_html = renderer.render("base.html", {
        "title": f"{name}({code}) 个股深度分析",
        "subtitle": f"{args.profile} 档位 · 条件情景，不是交易指令",
        "report_date": report_date,
        "generated_at": html_render.now_iso(),
        "body": render_body(data),
    })
    print("[3/3] 写入 HTML 报告...", flush=True)
    path = html_render.make_report_path(args.output_base, report_date, f"deep_{code}.html")
    html_render.write_html(final_html, path)
    print(f"报告已生成: {path}")
    print(f"数据质量: {(data.get('data_quality') or {}).get('status', 'NO_TRADE')}")
    if engine_code:
        print("分析内核返回数据不足；报告已保留错误详情并停用方向判断。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
