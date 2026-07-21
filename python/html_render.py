#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
html_render.py — HTML 报告渲染器（stdlib only，无 Jinja2 依赖）

设计：
- 模板存放在 templates/ 目录，文件名 = 模板名
- 模板语法：{var_name} 占位（用 string.Template）
- 自动 HTML 转义用户输入的字符串（防 XSS）
- 支持 4 套内置模板：daily_review / sector_recommend / theme_analysis / quant_validation

模板列表（可由 skill 动态指定）：
- daily_review.html       每日盘后复盘
- sector_recommend.html   板块推荐
- theme_analysis.html     主题深度研究
- quant_validation.html   多维量化验证
- base.html               通用基类（包含 head/css，其他模板可继承片段）
"""
import html
import os
import sys
import string
from datetime import datetime
from typing import Optional


def _get_templates_dir() -> str:
    """获取模板目录路径"""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, "templates")


def _safe(text) -> str:
    """HTML 转义（处理 None / 数字 / 字符串）"""
    if text is None:
        return ""
    if isinstance(text, (int, float)):
        return str(text)
    return html.escape(str(text))


class SafeDict(dict):
    """支持嵌套 . 取值的字典（用于模板 {a.b.c} 占位）"""
    def __missing__(self, key):
        return ""


def _resolve(value, path: str):
    """按点路径取嵌套值，例如 resolve(obj, 'a.b.c') → obj['a']['b']['c']"""
    cur = value
    for p in path.split("."):
        if cur is None:
            return None
        if isinstance(cur, dict):
            cur = cur.get(p)
        else:
            cur = getattr(cur, p, None)
    return cur


class HtmlRenderer:
    def __init__(self, templates_dir: str = None):
        self.templates_dir = templates_dir or _get_templates_dir()

    def render(self, template_name: str, context: dict) -> str:
        """
        渲染模板。
        - 模板里 {var} 会被替换为 context[var]（自动转义）
        - 模板里 {=var} 表示不转义（用于可信 HTML 片段）
        - 模板里 {var.attr} 或 {var.0.name} 支持嵌套取值
        """
        tpl_path = os.path.join(self.templates_dir, template_name)
        if not os.path.exists(tpl_path):
            return f"<h1>模板缺失: {template_name}</h1><p>{tpl_path}</p>"
        with open(tpl_path, "r", encoding="utf-8") as f:
            tpl = f.read()

        # 构造替换字典
        # 规则：title/subtitle/report_date/generated_at 等标量字段自动转义；
        #       body 是调用方渲染好的 HTML 片段，不转义（避免 _looks_safe_html 猜测）。
        RAW_KEYS = {"body"}
        flat = {}
        for k, v in context.items():
            if k in RAW_KEYS:
                flat[k] = v
            elif isinstance(v, str):
                flat[k] = _safe(v)
            else:
                flat[k] = v  # 数字/列表/dict 保持原样

        # 1. 处理 {=var} 不转义（必须有空白 var 边界）
        import re
        def repl_raw(m):
            var = m.group(1)
            return str(_resolve(context, var) or "")
        tpl = re.sub(r"\{=([\w\.]+)\}", repl_raw, tpl)

        # 2. 处理 {var} / {var.path}（自动转义字符串）
        def repl_esc(m):
            var = m.group(1)
            val = _resolve(context, var)
            if val is None:
                return ""
            if isinstance(val, str):
                return _safe(val)
            return str(val)
        tpl = re.sub(r"\{([\w\.]+)\}", repl_esc, tpl)

        return tpl

    def render_inline(self, template_str: str, context: dict) -> str:
        """渲染字符串模板（无需文件）"""
        flat = {}
        for k, v in context.items():
            if isinstance(v, str):
                flat[k] = _safe(v)
            else:
                flat[k] = v
        import re
        tpl = re.sub(r"\{=([\w\.]+)\}",
                     lambda m: str(_resolve(context, m.group(1)) or ""),
                     template_str)
        tpl = re.sub(r"\{([\w\.]+)\}",
                     lambda m: str(_safe(_resolve(context, m.group(1))) if isinstance(_resolve(context, m.group(1)), str) else (_resolve(context, m.group(1)) or "")),
                     tpl)
        return tpl


def write_html(html_content: str, output_path: str) -> str:
    """写入 HTML 文件并返回路径"""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html_content)
    return output_path


def make_report_path(base_dir: str, date_str: str, filename: str) -> str:
    """构造报告路径：base_dir/YYYY-MM-DD/filename.html"""
    folder = os.path.join(base_dir, date_str)
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, filename)


def now_iso() -> str:
    """当前时间 ISO 格式（带时区）"""
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z")


def now_date_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


# === 自测 ===
if __name__ == "__main__":
    r = HtmlRenderer()
    tpl_files = [f for f in os.listdir(r.templates_dir) if f.endswith(".html")] if os.path.exists(r.templates_dir) else []
    print(f"模板目录: {r.templates_dir}")
    print(f"可用模板: {tpl_files}")
    if "base.html" in tpl_files:
        out = r.render("base.html", {"title": "测试报告", "report_date": "2026-07-15"})
        print(f"\n=== base.html 渲染前 500 字 ===\n{out[:500]}")