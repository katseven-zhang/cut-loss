#!/usr/bin/env python3
"""Local one-click dashboard for the A-share research scripts."""

import argparse
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
REPORTS_DIR = ROOT / "reports"
PYTHON_DIR = ROOT / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

import data_fetch
import watchlist as watchlist_store


WATCHLIST_PATH = ROOT / "watchlist.json"
JOBS = {}
JOBS_LOCK = threading.Lock()
JOB_PROCESSES = {}
WATCHLIST_LOCK = threading.Lock()
TERMINAL_STATUSES = {"done", "failed", "cancelled", "timed_out"}
REPORT_ACTIONS_TAG = '<script src="/static/report-actions.js" defer></script>'
REPORT_WATCHLIST_SECTOR = "报告加入"


def inject_report_actions(html):
    if REPORT_ACTIONS_TAG in html:
        return html
    if "</body>" in html:
        return html.replace("</body>", REPORT_ACTIONS_TAG + "\n</body>")
    # 无 </body> 的异常报告：直接追加到末尾
    return html + "\n" + REPORT_ACTIONS_TAG


def report_inventory():
    reports = []
    if REPORTS_DIR.exists():
        for path in REPORTS_DIR.glob("*/*.html"):
            stat = path.stat()
            reports.append({
                "name": path.stem,
                "date": path.parent.name,
                "url": "/reports/" + path.relative_to(REPORTS_DIR).as_posix(),
                "updated_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "size_kb": round(stat.st_size / 1024, 1),
            })
    return sorted(reports, key=lambda item: item["updated_at"], reverse=True)[:30]


TRASH_DIR = ROOT / ".trash"


def delete_report(date_folder, name):
    """删除单个报告文件。只允许删除 reports/YYYY-MM-DD/xxx.html，防止路径穿越。
    删除方式：移动到项目内 .trash/ 目录（可恢复，也避免沙箱回收站兼容问题）。"""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_folder or ""):
        raise watchlist_store.WatchlistValidationError("日期格式无效")
    if not re.fullmatch(r"[\w\-一-龥]+", name or ""):
        raise watchlist_store.WatchlistValidationError("报告名无效")
    target = (REPORTS_DIR / date_folder / f"{name}.html").resolve()
    try:
        target.relative_to(REPORTS_DIR.resolve())
    except ValueError:
        raise watchlist_store.WatchlistValidationError("路径越界")
    if not target.exists():
        raise KeyError(f"报告不存在: {date_folder}/{name}.html")
    # 移动到 .trash/（保留日期子目录结构，重名时加时间戳）
    TRASH_DIR.mkdir(exist_ok=True)
    trash_target = TRASH_DIR / date_folder / f"{name}.html"
    trash_target.parent.mkdir(parents=True, exist_ok=True)
    if trash_target.exists():
        stamp = datetime.now().strftime("%H%M%S")
        trash_target = trash_target.with_name(f"{name}.{stamp}.html")
    import shutil
    shutil.move(str(target), str(trash_target))
    # 清理空日期目录
    try:
        target.parent.rmdir()
    except OSError:
        pass
    return {"deleted": f"{date_folder}/{name}.html", "reports": report_inventory()}


def watchlist_status():
    try:
        path = WATCHLIST_PATH
        data = watchlist_store.load_watchlist(str(path))
        if (data.get("meta") or {}).get("error"):
            raise ValueError(data["meta"]["error"])
        sectors = []
        for name, sector in (data.get("sectors") or {}).items():
            stocks = [
                {
                    "code": item.get("code"),
                    "name": item.get("name"),
                    "tag": item.get("tag", ""),
                }
                for item in (sector.get("stocks") or [])
            ]
            sectors.append({
                "name": name,
                "description": sector.get("description", ""),
                "count": len(stocks),
                "stocks": stocks,
            })
        meta = data.get("meta") or {}
        validation = watchlist_store.validate_watchlist(data)
        return {
            "stocks": len(data.get("watchlist") or []),
            "sectors": len(sectors),
            "sector_list": sectors,
            "source_file": "watchlist.json",
            "source_report": meta.get("initial_source") or meta.get("source", ""),
            "source": meta.get("source", ""),
            "created": meta.get("created", ""),
            "updated": meta.get("updated", ""),
            "note": meta.get("note", ""),
            "updated_at": datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "validation": validation,
            "error": None,
        }
    except Exception as exc:
        return {"stocks": 0, "sectors": 0, "error": str(exc)}


def diagnostics_status():
    watchlist_data = watchlist_store.load_watchlist(str(WATCHLIST_PATH))
    validation = watchlist_store.validate_watchlist(watchlist_data)
    checks = [
        {
            "name": "股票池一致性",
            "status": validation["status"],
            "detail": "；".join(validation["errors"]) if validation["errors"] else
                      f"{validation['stats']['sectors']} 个板块、{validation['stats']['stocks']} 只股票，分组与代码列表一致",
        },
        {
            "name": "单股分析内核",
            "status": "READY" if (ROOT / "vendor/ashare-analysis/scripts/analyze.py").exists() else "ERROR",
            "detail": "vendor/ashare-analysis/scripts/analyze.py",
        },
        {
            "name": "报告模板",
            "status": "READY" if (ROOT / "python/templates/base.html").exists() else "ERROR",
            "detail": "python/templates/base.html",
        },
        {
            "name": "报告目录",
            "status": "READY" if REPORTS_DIR.exists() and os.access(REPORTS_DIR, os.W_OK) else "ERROR",
            "detail": str(REPORTS_DIR),
        },
        {
            "name": "Python 运行环境",
            "status": "READY" if sys.version_info >= (3, 10) else "ERROR",
            "detail": f"Python {sys.version.split()[0]} · {sys.executable}",
        },
    ]
    return {
        "status": "READY" if all(item["status"] == "READY" for item in checks) else "ERROR",
        "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "checks": checks,
        "watchlist_validation": validation,
    }


def _load_mutable_watchlist():
    data = watchlist_store.load_watchlist(str(WATCHLIST_PATH))
    error = (data.get("meta") or {}).get("error")
    if error:
        raise watchlist_store.WatchlistValidationError(error)
    return data


def _mutate_watchlist(mutator):
    with WATCHLIST_LOCK:
        data = _load_mutable_watchlist()
        mutator(data)
        watchlist_store.save_watchlist_atomic(data, str(WATCHLIST_PATH))
    return watchlist_status()


def _find_stock(data, code):
    normalized = watchlist_store.normalize_code(code)
    for sector_name, sector in (data.get("sectors") or {}).items():
        for index, stock in enumerate(sector.get("stocks") or []):
            if watchlist_store.normalize_code(stock.get("code")) == normalized:
                return sector_name, index, stock
    return None


def add_sector(payload):
    name = str(payload.get("name") or "").strip()
    description = str(payload.get("description") or "").strip()
    if not name:
        raise watchlist_store.WatchlistValidationError("板块名称不能为空")

    def mutate(data):
        sectors = data.setdefault("sectors", {})
        if name in sectors:
            raise watchlist_store.WatchlistValidationError(f"板块已存在: {name}")
        sectors[name] = {"description": description, "stocks": []}
    return _mutate_watchlist(mutate)


def update_sector(original_name, payload):
    new_name = str(payload.get("name") or original_name).strip()
    description = str(payload.get("description") or "").strip()
    if not new_name:
        raise watchlist_store.WatchlistValidationError("板块名称不能为空")

    def mutate(data):
        sectors = data.setdefault("sectors", {})
        if original_name not in sectors:
            raise KeyError(f"板块不存在: {original_name}")
        if new_name != original_name and new_name in sectors:
            raise watchlist_store.WatchlistValidationError(f"板块已存在: {new_name}")
        updated = {}
        for name, sector in sectors.items():
            if name == original_name:
                updated[new_name] = {**sector, "description": description}
            else:
                updated[name] = sector
        data["sectors"] = updated
    return _mutate_watchlist(mutate)


def delete_sector(sector_name, payload):
    move_to = str(payload.get("move_to") or "").strip()

    def mutate(data):
        sectors = data.setdefault("sectors", {})
        if sector_name not in sectors:
            raise KeyError(f"板块不存在: {sector_name}")
        stocks = sectors[sector_name].get("stocks") or []
        if stocks:
            if not move_to:
                raise watchlist_store.WatchlistValidationError("板块不为空，请先指定股票迁移到哪个板块")
            if move_to == sector_name or move_to not in sectors:
                raise watchlist_store.WatchlistValidationError("迁移目标板块无效")
            sectors[move_to].setdefault("stocks", []).extend(stocks)
        del sectors[sector_name]
    return _mutate_watchlist(mutate)


def add_stock(payload):
    code = watchlist_store.normalize_code(payload.get("code"))
    name = str(payload.get("name") or "").strip()
    sector_name = str(payload.get("sector") or "").strip()
    tag = str(payload.get("tag") or "").strip()
    if not code:
        raise watchlist_store.WatchlistValidationError("请输入有效的 6 位 A 股代码")
    if not name:
        raise watchlist_store.WatchlistValidationError("股票名称不能为空，可先点击查询")

    def mutate(data):
        sectors = data.setdefault("sectors", {})
        if sector_name not in sectors:
            raise watchlist_store.WatchlistValidationError("请选择有效板块")
        if _find_stock(data, code):
            raise watchlist_store.WatchlistValidationError(f"股票 {code} 已在股票池中")
        sectors[sector_name].setdefault("stocks", []).append({"code": code, "name": name, "tag": tag})
    return _mutate_watchlist(mutate)


def _lookup_stock_sector(code):
    """从东财实时行情接口读股票所属行业板块，用于报告加自选时自动归类。
    失败返回 None（调用方回退到“报告加入”分组）。"""
    try:
        secid, _c = data_fetch._ashare_core().secid(code)
        url = (f"https://push2.eastmoney.com/api/qt/stock/get?secid={secid}"
               f"&fields=f57,f58,f127")
        ac = data_fetch._ashare_core()
        d, e = ac.get(url, tries=1)
        if e or not d or not d.get("data"):
            return None
        industry = d["data"].get("f127")
        return industry.strip() if isinstance(industry, str) and industry.strip() else None
    except Exception:
        return None


def quick_add_report_stock(payload):
    code = watchlist_store.normalize_code(payload.get("code"))
    name = str(payload.get("name") or "").strip()
    if not code:
        raise watchlist_store.WatchlistValidationError("报告中的股票代码无效")
    if not name:
        raise watchlist_store.WatchlistValidationError("报告中的股票名称为空")

    with WATCHLIST_LOCK:
        data = _load_mutable_watchlist()
        found = _find_stock(data, code)
        if found:
            sector_name, _index, stock = found
            added = False
            saved_name = stock.get("name") or name
        else:
            # 自动按行业板块归类；识别失败回退到“报告加入”
            sector_name = _lookup_stock_sector(code) or REPORT_WATCHLIST_SECTOR
            sectors = data.setdefault("sectors", {})
            sector = sectors.setdefault(sector_name, {
                "description": ("从分析报告一键加入" if sector_name != REPORT_WATCHLIST_SECTOR
                                else "从分析报告一键加入的待研究股票"),
                "stocks": [],
            })
            sector.setdefault("stocks", []).append({
                "code": code,
                "name": name,
                "tag": "报告加入",
            })
            watchlist_store.save_watchlist_atomic(data, str(WATCHLIST_PATH))
            saved_name = name
            added = True
    status = watchlist_status()
    return {
        "added": added,
        "duplicate": not added,
        "code": code,
        "name": saved_name,
        "sector": sector_name,
        "stocks": status.get("stocks", 0),
        "sectors": status.get("sectors", 0),
    }


def update_stock(original_code, payload):
    code = watchlist_store.normalize_code(payload.get("code") or original_code)
    name = str(payload.get("name") or "").strip()
    sector_name = str(payload.get("sector") or "").strip()
    tag = str(payload.get("tag") or "").strip()
    if not code or not name:
        raise watchlist_store.WatchlistValidationError("代码和名称不能为空")

    def mutate(data):
        found = _find_stock(data, original_code)
        if not found:
            raise KeyError(f"股票不存在: {original_code}")
        old_sector, old_index, _stock = found
        if sector_name not in (data.get("sectors") or {}):
            raise watchlist_store.WatchlistValidationError("请选择有效板块")
        duplicate = _find_stock(data, code)
        if duplicate and watchlist_store.normalize_code(original_code) != code:
            raise watchlist_store.WatchlistValidationError(f"股票 {code} 已在股票池中")
        data["sectors"][old_sector]["stocks"].pop(old_index)
        data["sectors"][sector_name].setdefault("stocks", []).append({"code": code, "name": name, "tag": tag})
    return _mutate_watchlist(mutate)


def delete_stock(code):
    def mutate(data):
        found = _find_stock(data, code)
        if not found:
            raise KeyError(f"股票不存在: {code}")
        sector_name, index, _stock = found
        data["sectors"][sector_name]["stocks"].pop(index)
    return _mutate_watchlist(mutate)


def clear_watchlist():
    def mutate(data):
        data["sectors"] = {}
        data["watchlist"] = []
    return _mutate_watchlist(mutate)


def build_commands(action, payload):
    python = sys.executable
    sector_type = payload.get("sector_type", "both")
    if sector_type not in {"industry", "concept", "both"}:
        raise ValueError("无效的板块类型，必须是 industry / concept / both")
    commands = {
        "daily": [[python, "-u", str(ROOT / "skills/stock-daily-review/scripts/main.py")]],
        "sector": [[python, "-u", str(ROOT / "skills/stock-sector-recommend/scripts/main.py"), "--sector-type", sector_type]],
        "theme": [[python, "-u", str(ROOT / "skills/stock-theme-analysis/scripts/main.py"), "--theme", "hbm"]],
    }
    if action == "deep":
        code = "".join(ch for ch in str(payload.get("code", "")) if ch.isdigit()).zfill(6)
        if len(code) != 6 or code == "000000":
            raise ValueError("请输入有效的 6 位 A 股代码")
        profile = payload.get("profile", "conservative")
        if profile not in {"conservative", "balanced", "active"}:
            raise ValueError("无效的分析档位")
        return [[python, "-u", str(ROOT / "python/deep_analysis.py"), code, "--profile", profile]]
    if action == "quant":
        command = [python, "-u", str(ROOT / "skills/stock-quant-validation/scripts/main.py")]
        codes = str(payload.get("codes", "")).strip()
        if codes:
            command += ["--codes", codes]
        elif not (_load_mutable_watchlist().get("watchlist") or []):
            raise ValueError("股票池为空，请先在“股票池”中添加股票，再运行全池筛选")
        return [command]
    if action == "all":
        result = commands["daily"] + commands["sector"]
        if _load_mutable_watchlist().get("watchlist") or []:
            result += [[python, "-u", str(ROOT / "skills/stock-quant-validation/scripts/main.py")]]
        return result
    if action in commands:
        return commands[action]
    raise ValueError("未知任务")


def _update_job(job_id, **updates):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if job:
            job.update(updates)
        else:
            print(f"[job] 警告：尝试更新不存在的任务 {job_id}，更新内容已丢弃: {list(updates.keys())}")


def _terminate_process_tree(process):
    if not process or process.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                timeout=10,
            )
        else:
            process.terminate()
    except Exception:
        timeout_timer = None
        try:
            process.kill()
        except Exception:
            pass


def cancel_job(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return None, 404
        if job.get("status") in TERMINAL_STATUSES:
            return dict(job), 200
        job.update({
            "cancel_requested": True,
            "current_step": "正在停止任务...",
            "heartbeat_at": time.time(),
        })
        process = JOB_PROCESSES.get(job_id)
        response = dict(job)
    if process:
        _terminate_process_tree(process)
    return response, 202


def run_job(job_id, commands):
    started_at = time.time()
    with JOBS_LOCK:
        notice = JOBS.get(job_id, {}).get("notice", "")
    initial_log = f"{notice}\n" if notice else ""
    _update_job(
        job_id,
        status="running",
        started_at=started_at,
        heartbeat_at=started_at,
        current_step="任务已开始",
        log=initial_log + "任务已开始\n",
    )
    logs = [initial_log] if initial_log else []
    success = True
    for index, command in enumerate(commands, 1):
        with JOBS_LOCK:
            if JOBS[job_id].get("cancel_requested"):
                success = False
                break
        command_title = Path(command[2]).stem if len(command) > 2 else "analysis"
        header = f"\n=== 子任务 {index}/{len(commands)}: {command_title} ===\n"
        logs.append(header)
        _update_job(
            job_id,
            log="".join(logs)[-50000:],
            progress=round((index - 1) / len(commands) * 100),
            current_step=f"正在启动子任务 {index}/{len(commands)}",
            heartbeat_at=time.time(),
        )
        try:
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            process = subprocess.Popen(
                command,
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                bufsize=1,
                creationflags=creationflags,
            )
            with JOBS_LOCK:
                JOB_PROCESSES[job_id] = process
            def stop_on_timeout():
                if process.poll() is None:
                    _update_job(
                        job_id,
                        timed_out=True,
                        current_step="任务超过 15 分钟，正在停止",
                        heartbeat_at=time.time(),
                    )
                    _terminate_process_tree(process)

            timeout_timer = threading.Timer(900, stop_on_timeout)
            timeout_timer.daemon = True
            timeout_timer.start()
            for line in iter(process.stdout.readline, ""):
                logs.append(line)
                stripped = line.strip()
                stage_match = re.search(r"\[(\d+)/(\d+)\]", stripped)
                if stage_match:
                    stage, stage_total = map(int, stage_match.groups())
                    within_command = min(stage / max(stage_total, 1), 0.95)
                    progress = round(((index - 1) + within_command) / len(commands) * 100)
                else:
                    progress = round((index - 1) / len(commands) * 100)
                _update_job(
                    job_id,
                    log="".join(logs)[-50000:],
                    progress=progress,
                    current_step=stripped or f"子任务 {index}/{len(commands)} 运行中",
                    heartbeat_at=time.time(),
                )
                with JOBS_LOCK:
                    cancel_requested = JOBS[job_id].get("cancel_requested")
                if cancel_requested:
                    _terminate_process_tree(process)
                    break
            return_code = process.wait(timeout=15)
            timeout_timer.cancel()
            with JOBS_LOCK:
                JOB_PROCESSES.pop(job_id, None)
                cancelled = JOBS[job_id].get("cancel_requested")
                timed_out = JOBS[job_id].get("timed_out")
            if cancelled or timed_out:
                success = False
                break
            if return_code:
                success = False
                logs.append(f"\n子任务 {index} 失败，退出码: {return_code}\n")
        except subprocess.TimeoutExpired:
            if timeout_timer:
                timeout_timer.cancel()
            success = False
            logs.append("\n停止进程超时。\n")
        except Exception as exc:
            if timeout_timer:
                timeout_timer.cancel()
            success = False
            logs.append(f"\n任务异常: {type(exc).__name__}: {exc}\n")
            with JOBS_LOCK:
                process = JOB_PROCESSES.pop(job_id, None)
            _terminate_process_tree(process)
        with JOBS_LOCK:
            JOBS[job_id]["log"] = "".join(logs)[-50000:]
            JOBS[job_id]["progress"] = round(index / len(commands) * 100)
            JOBS[job_id]["heartbeat_at"] = time.time()
    with JOBS_LOCK:
        job = JOBS[job_id]
        if job.get("cancel_requested"):
            final_status = "cancelled"
            final_step = "任务已停止"
            logs.append("\n任务已由用户停止。\n")
        elif job.get("timed_out"):
            final_status = "timed_out"
            final_step = "任务超时，已停止"
            logs.append("\n任务超过 15 分钟，已停止。\n")
        elif success:
            final_status = "done"
            final_step = "任务完成"
        else:
            final_status = "failed"
            final_step = "任务失败，请查看日志"
        JOB_PROCESSES.pop(job_id, None)
        job.update({
            "status": final_status,
            "progress": 100 if final_status == "done" else job.get("progress", 0),
            "current_step": final_step,
            "log": "".join(logs)[-50000:],
            "finished_at": time.time(),
            "heartbeat_at": time.time(),
            "reports": report_inventory(),
        })


class Handler(BaseHTTPRequestHandler):
    server_version = "AResearch/2.0"

    def log_message(self, fmt, *args):
        print(f"[web] {self.address_string()} {fmt % args}")

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length > 65536:
            raise ValueError("请求过大")
        if not length:
            return {}
        return json.loads(self.rfile.read(length))

    def send_api_error(self, exc):
        if isinstance(exc, KeyError):
            message = str(exc).strip("'")
            return self.send_json({"error": message}, 404)
        if isinstance(exc, (ValueError, json.JSONDecodeError, watchlist_store.WatchlistValidationError)):
            return self.send_json({"error": str(exc)}, 400)
        print(f"[api] {type(exc).__name__}: {exc}")
        return self.send_json({"error": f"服务器错误: {type(exc).__name__}"}, 500)

    def send_file(self, path):
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            self.send_error(404)
            return
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_report_file(self, path):
        try:
            html = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            self.send_error(404)
            return
        except UnicodeDecodeError:
            return self.send_file(path)
        html = inject_report_actions(html)
        data = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/":
            return self.send_file(WEB_DIR / "index.html")
        if parsed.path.startswith("/static/"):
            relative = unquote(parsed.path[len("/static/"):])
            target = (WEB_DIR / relative).resolve()
            try:
                target.relative_to(WEB_DIR.resolve())
            except ValueError:
                return self.send_error(403)
            return self.send_file(target)
        if parsed.path == "/watchlist.json":
            return self.send_file(ROOT / "watchlist.json")
        if parsed.path == "/api/watchlist":
            return self.send_json(watchlist_status())
        if parsed.path == "/api/diagnostics":
            return self.send_json(diagnostics_status())
        if parsed.path == "/api/indices":
            return self.send_json({"indices": data_fetch.fetch_index_panel()})
        if parsed.path == "/api/stocks/lookup":
            code = watchlist_store.normalize_code((parse_qs(parsed.query).get("code") or [""])[0])
            if not code:
                return self.send_json({"error": "请输入有效的 6 位 A 股代码"}, 400)
            result = data_fetch.fetch_realtime(code)
            if not result.get("name"):
                return self.send_json({
                    "error": "未查询到股票名称，请检查代码或稍后重试",
                    "details": result.get("errors") or [],
                }, 502)
            return self.send_json({
                "code": code,
                "name": result.get("name"),
                "price": result.get("price"),
                "change_pct": result.get("change_pct"),
                "source": result.get("source"),
                "errors": result.get("errors") or [],
            })
        if parsed.path == "/api/status":
            with JOBS_LOCK:
                jobs = list(JOBS.values())[-10:]
            return self.send_json({
                "date": datetime.now().strftime("%Y-%m-%d"),
                "watchlist": watchlist_status(),
                "reports": report_inventory(),
                "jobs": jobs,
            })
        if parsed.path.startswith("/api/jobs/"):
            job_id = parsed.path.rsplit("/", 1)[-1]
            with JOBS_LOCK:
                job = JOBS.get(job_id)
            return self.send_json(job or {"error": "任务不存在"}, 200 if job else 404)
        if parsed.path.startswith("/reports/"):
            relative = unquote(parsed.path[len("/reports/"):])
            target = (REPORTS_DIR / relative).resolve()
            try:
                target.relative_to(REPORTS_DIR.resolve())
            except ValueError:
                return self.send_error(403)
            return self.send_report_file(target)
        self.send_error(404)

    def do_POST(self):
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/api/watchlist/sectors":
                return self.send_json(add_sector(self.read_json()), 201)
            if parsed.path == "/api/watchlist/stocks/quick-add":
                return self.send_json(quick_add_report_stock(self.read_json()))
            if parsed.path == "/api/watchlist/stocks":
                return self.send_json(add_stock(self.read_json()), 201)
        except Exception as exc:
            return self.send_api_error(exc)
        if parsed.path.startswith("/api/jobs/") and parsed.path.endswith("/cancel"):
            parts = parsed.path.strip("/").split("/")
            if len(parts) != 4:
                return self.send_error(404)
            job, status = cancel_job(parts[2])
            return self.send_json(job or {"error": "任务不存在"}, status)
        if parsed.path != "/api/run":
            return self.send_error(404)
        try:
            payload = self.read_json()
            action = payload.get("action")
            commands = build_commands(action, payload)
            notice = ("股票池为空：已跳过股票池筛选，本次只运行盘后复盘和全市场板块观察。"
                      if action == "all" and len(commands) == 2 else "")
            with JOBS_LOCK:
                active = next(
                    (item for item in reversed(list(JOBS.values()))
                     if item.get("status") in {"starting", "running"}),
                    None,
                )
            if active:
                return self.send_json({
                    "error": "已有任务正在运行，请等待完成或先停止任务。",
                    "job_id": active["id"],
                }, 409)
            job_id = uuid.uuid4().hex[:12]
            job = {
                "id": job_id,
                "action": action,
                "status": "starting",
                "progress": 0,
                "current_step": "正在启动任务...",
                "log": "正在启动任务...\n",
                "cancel_requested": False,
                "notice": notice,
                "created_at": time.time(),
                "heartbeat_at": time.time(),
            }
            with JOBS_LOCK:
                JOBS[job_id] = job
            threading.Thread(target=run_job, args=(job_id, commands), daemon=True).start()
            return self.send_json(job, 202)
        except (ValueError, json.JSONDecodeError) as exc:
            return self.send_json({"error": str(exc)}, 400)

    def do_PUT(self):
        parsed = urlparse(self.path)
        try:
            if parsed.path.startswith("/api/watchlist/sectors/"):
                name = unquote(parsed.path[len("/api/watchlist/sectors/"):])
                return self.send_json(update_sector(name, self.read_json()))
            if parsed.path.startswith("/api/watchlist/stocks/"):
                code = unquote(parsed.path[len("/api/watchlist/stocks/"):])
                return self.send_json(update_stock(code, self.read_json()))
            return self.send_error(404)
        except Exception as exc:
            return self.send_api_error(exc)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/api/watchlist":
                return self.send_json(clear_watchlist())
            if parsed.path.startswith("/api/reports/"):
                # /api/reports/YYYY-MM-DD/<name>
                parts = parsed.path[len("/api/reports/"):].split("/", 1)
                if len(parts) != 2:
                    return self.send_error(404)
                date_folder, name = unquote(parts[0]), unquote(parts[1])
                if name.endswith(".html"):
                    name = name[:-5]
                return self.send_json(delete_report(date_folder, name))
            if parsed.path.startswith("/api/watchlist/sectors/"):
                name = unquote(parsed.path[len("/api/watchlist/sectors/"):])
                return self.send_json(delete_sector(name, self.read_json()))
            if parsed.path.startswith("/api/watchlist/stocks/"):
                code = unquote(parsed.path[len("/api/watchlist/stocks/"):])
                return self.send_json(delete_stock(code))
            return self.send_error(404)
        except Exception as exc:
            return self.send_api_error(exc)


def main():
    parser = argparse.ArgumentParser(description="A股研究台")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    server = None
    for port in range(args.port, args.port + 20):
        try:
            server = ThreadingHTTPServer((args.host, port), Handler)
            break
        except OSError:
            continue
    if server is None:
        raise SystemExit("8765-8784 端口均被占用")
    url = f"http://{args.host}:{server.server_port}/"
    print(f"A股研究台已启动: {url}")
    print("关闭此窗口即可停止。")
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
