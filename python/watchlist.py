#!/usr/bin/env python3
"""Validated, atomic storage for the user-managed A-share watchlist."""

import json
import os
import re
import shutil
import tempfile
from datetime import datetime


PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_WATCHLIST_PATH = os.path.join(PROJECT_DIR, "watchlist.json")


class WatchlistValidationError(ValueError):
    pass


def normalize_code(value) -> str:
    raw = str(value or "").strip()
    if "." in raw:
        raw = raw.split(".", 1)[0]
    for prefix in ("sh", "sz", "bj", "SH", "SZ", "BJ"):
        if raw.startswith(prefix):
            raw = raw[len(prefix):]
            break
    if not raw.isdigit() or len(raw) > 6:
        return ""
    code = raw.zfill(6)
    return code if code != "000000" else ""


def load_watchlist(path: str = None) -> dict:
    path = path or DEFAULT_WATCHLIST_PATH
    if not os.path.exists(path):
        return {"sectors": {}, "watchlist": [], "meta": {"error": f"文件不存在: {path}"}}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            raise ValueError("根节点必须是对象")
        return data
    except (json.JSONDecodeError, ValueError) as exc:
        return {"sectors": {}, "watchlist": [], "meta": {"error": f"JSON 解析失败: {exc}"}}
    except Exception as exc:
        return {"sectors": {}, "watchlist": [], "meta": {"error": f"读取失败: {exc}"}}


def get_sector_stocks(data: dict, sector_name: str) -> list:
    return ((data.get("sectors") or {}).get(sector_name) or {}).get("stocks") or []


def get_all_codes(data: dict) -> list:
    return data.get("watchlist") or []


def get_all_with_meta(data: dict) -> list:
    output = []
    for sector_name, sector in (data.get("sectors") or {}).items():
        for stock in sector.get("stocks") or []:
            output.append({
                "code": stock.get("code"),
                "name": stock.get("name"),
                "sector": sector_name,
                "tag": stock.get("tag", ""),
            })
    return output


def get_sector_summary(data: dict) -> dict:
    return {
        sector_name: {
            "count": len(sector.get("stocks") or []),
            "description": sector.get("description", ""),
            "stocks": [
                {"code": stock.get("code"), "name": stock.get("name")}
                for stock in (sector.get("stocks") or [])
            ],
        }
        for sector_name, sector in (data.get("sectors") or {}).items()
    }


def validate_watchlist(data: dict) -> dict:
    errors = []
    warnings = []
    sectors = data.get("sectors")
    if not isinstance(sectors, dict):
        errors.append("sectors 必须是对象")
        sectors = {}

    grouped_codes = []
    seen = {}
    for sector_name, sector in sectors.items():
        if not str(sector_name).strip():
            errors.append("存在空板块名称")
            continue
        if not isinstance(sector, dict):
            errors.append(f"板块 {sector_name} 的内容必须是对象")
            continue
        stocks = sector.get("stocks") or []
        if not isinstance(stocks, list):
            errors.append(f"板块 {sector_name} 的 stocks 必须是数组")
            continue
        if not stocks:
            warnings.append(f"板块 {sector_name} 暂无股票")
        for index, stock in enumerate(stocks, 1):
            if not isinstance(stock, dict):
                errors.append(f"板块 {sector_name} 第 {index} 项不是对象")
                continue
            code = normalize_code(stock.get("code"))
            name = str(stock.get("name") or "").strip()
            if not code:
                errors.append(f"板块 {sector_name} 第 {index} 项代码无效")
                continue
            if not name:
                errors.append(f"股票 {code} 缺少名称")
            if code in seen:
                errors.append(f"股票 {code} 同时出现在 {seen[code]} 和 {sector_name}")
            else:
                seen[code] = sector_name
            grouped_codes.append(code)

    flat_raw = data.get("watchlist") or []
    if not isinstance(flat_raw, list):
        errors.append("watchlist 必须是数组")
        flat_raw = []
    flat_codes = []
    for value in flat_raw:
        code = normalize_code(value)
        if not code:
            errors.append(f"watchlist 包含无效代码: {value}")
        else:
            flat_codes.append(code)
    if len(flat_codes) != len(set(flat_codes)):
        errors.append("watchlist 包含重复代码")
    missing = sorted(set(grouped_codes) - set(flat_codes))
    orphaned = sorted(set(flat_codes) - set(grouped_codes))
    if missing:
        errors.append("分组中存在但 watchlist 缺少: " + ", ".join(missing))
    if orphaned:
        errors.append("watchlist 中存在但未分组: " + ", ".join(orphaned))

    totals = data.get("totals") or {}
    if totals.get("stocks_count") not in (None, len(grouped_codes)):
        warnings.append("totals.stocks_count 与实际数量不一致，将在保存时修正")
    if totals.get("sectors_count") not in (None, len(sectors)):
        warnings.append("totals.sectors_count 与实际数量不一致，将在保存时修正")
    return {
        "status": "READY" if not errors else "ERROR",
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "stocks": len(grouped_codes),
            "sectors": len(sectors),
            "flat_codes": len(flat_codes),
        },
    }


def canonicalize_watchlist(data: dict) -> dict:
    sectors_out = {}
    seen = set()
    codes_out = []
    for raw_name, raw_sector in (data.get("sectors") or {}).items():
        sector_name = str(raw_name or "").strip()
        if not sector_name:
            raise WatchlistValidationError("板块名称不能为空")
        if sector_name in sectors_out:
            raise WatchlistValidationError(f"板块名称重复: {sector_name}")
        raw_sector = raw_sector or {}
        stocks_out = []
        for raw_stock in raw_sector.get("stocks") or []:
            code = normalize_code(raw_stock.get("code"))
            name = str(raw_stock.get("name") or "").strip()
            tag = str(raw_stock.get("tag") or "").strip()
            if not code:
                raise WatchlistValidationError(f"无效的 A 股代码: {raw_stock.get('code')}")
            if not name:
                raise WatchlistValidationError(f"股票 {code} 必须填写名称")
            if code in seen:
                raise WatchlistValidationError(f"股票 {code} 不能出现在多个板块")
            seen.add(code)
            codes_out.append(code)
            stocks_out.append({"code": code, "name": name, "tag": tag})
        sectors_out[sector_name] = {
            "description": str(raw_sector.get("description") or "").strip(),
            "stocks": stocks_out,
        }

    meta = dict(data.get("meta") or {})
    if meta.get("source") and not meta.get("initial_source"):
        meta["initial_source"] = meta["source"]
    meta.update({
        "version": "2.0",
        "source": "用户维护的 watchlist.json",
        "updated": datetime.now().astimezone().isoformat(timespec="seconds"),
    })
    meta.setdefault("created", datetime.now().strftime("%Y-%m-%d"))
    output = {
        "meta": meta,
        "sectors": sectors_out,
        "watchlist": codes_out,
        "totals": {"sectors_count": len(sectors_out), "stocks_count": len(seen)},
    }
    validation = validate_watchlist(output)
    if validation["errors"]:
        raise WatchlistValidationError("；".join(validation["errors"]))
    return output


def save_watchlist_atomic(data: dict, path: str = None) -> dict:
    path = os.path.abspath(path or DEFAULT_WATCHLIST_PATH)
    canonical = canonicalize_watchlist(data)
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    if os.path.exists(path):
        shutil.copy2(path, path + ".bak")
    fd, temp_path = tempfile.mkstemp(prefix="watchlist-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(canonical, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)
    return canonical


def save_watchlist(data: dict, path: str = None) -> bool:
    try:
        save_watchlist_atomic(data, path)
        return True
    except Exception as exc:
        print(f"保存失败: {exc}")
        return False


if __name__ == "__main__":
    watchlist = load_watchlist()
    print(json.dumps(validate_watchlist(watchlist), ensure_ascii=False, indent=2))
