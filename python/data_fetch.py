#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
data_fetch.py — 数据抓取层（包装 vendor/ashare-analysis）

设计原则：
1. ashare 是 stdlib only 的 A 股实时数据源，无需 API key
2. 通过 sys.path 注入 scripts/ 目录，直接 import ashare_core
3. 提供统一的 dict 输出（业务层不直接接触 ashare 内部结构）
4. 调用失败时返回 None 并记录 errors[]，禁止编造数据

ashare 字段映射（2026-07 验证）：
- realtime 返回字段：code/name/source/price/high/low/open/prevclose/vol/amount/
  vol_ratio/up_limit/down_limit/pe/pb/turnover/chg/chg_pct
- build_tech 返回：n/ma5/ma10/ma20/ma60/rsi14/atr14/macd/boll/swing_high_20/swing_low_20/
  swing_high_60/swing_low_60/close/recent_close
  - macd 是 dict：{dif, dea, bar} 或类似
  - boll 是 dict：{upper, mid, lower}
"""
import os
import sys
import json
import time
import subprocess
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Optional


# === 路径注入：让 ashare 的 scripts/ 可被 import ===
def _get_ashare_path() -> str:
    project_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    default = os.path.join(project_dir, "vendor", "ashare-analysis", "scripts")
    cfg_path = os.path.join(project_dir, "config.yaml")
    if os.path.exists(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                for line in f:
                    s = line.strip()
                    if s.startswith("ashare_path:"):
                        v = s.split(":", 1)[1].strip().strip('"').strip("'")
                        v = v.replace("\\\\", "\\")
                        return v if os.path.isabs(v) else os.path.join(project_dir, v)
        except Exception:
            pass
    return default


ASHARE_PATH = _get_ashare_path()
_ASHARE_PATH_LOCK = __import__("threading").Lock()


def _ensure_ashare_path():
    """线程安全地把 ashare scripts/ 注入 sys.path（只在首次调用时执行）。"""
    with _ASHARE_PATH_LOCK:
        if ASHARE_PATH not in sys.path:
            sys.path.insert(0, ASHARE_PATH)


def normalize_code(code: str) -> str:
    """统一 6 位代码，去掉 sh/sz/bj 前缀"""
    code = str(code).strip()
    if "." in code:
        code = code.split(".")[0]
    for prefix in ("sh", "sz", "bj", "SH", "SZ", "BJ"):
        if code.startswith(prefix):
            code = code[len(prefix):]
            break
    digits = "".join(ch for ch in code if ch.isdigit())
    return digits.zfill(6)


def is_valid_code(code: str) -> bool:
    """接受沪深北 6 位证券代码，拒绝空值和任意文本。"""
    normalized = normalize_code(code)
    return bool(re.fullmatch(r"\d{6}", normalized)) and normalized != "000000"


# 兼容旧调用方。
_normalize_code = normalize_code


def _ashare_core():
    _ensure_ashare_path()
    import ashare_core
    return ashare_core


def fetch_realtime(code: str) -> dict:
    """
    单只股票实时行情（对齐 ashare 字段命名，业务层用统一中文别名）。
    返回 dict，含 code/name/price/open/high/low/prevclose/change/change_pct/volume/
    turnover/amount/pe_ttm/pb/limit_status/up_limit/down_limit/vol_ratio。
    """
    code = normalize_code(code)
    if not is_valid_code(code):
        return {"code": code, "errors": ["无效的 A 股代码"], "source": "ashare"}
    errors = []
    try:
        ac = _ashare_core()
        rt = ac.realtime(code, errors)
        if rt:
            return {
                "code": code,
                "name": rt.get("name"),
                "price": rt.get("price"),
                "open": rt.get("open"),
                "high": rt.get("high"),
                "low": rt.get("low"),
                "prev_close": rt.get("prevclose"),
                "change": rt.get("chg"),
                "change_pct": rt.get("chg_pct"),
                "volume": rt.get("vol"),
                "turnover": rt.get("turnover"),       # 换手率 %
                "amount": rt.get("amount"),           # 成交额（元）
                "vol_ratio": rt.get("vol_ratio"),     # 量比
                "up_limit": rt.get("up_limit"),
                "down_limit": rt.get("down_limit"),
                "pe_ttm": rt.get("pe"),
                "pb": rt.get("pb"),
                # 涨跌停状态（业务层计算）
                "limit_status": _compute_limit_status(
                    rt.get("price"), rt.get("up_limit"), rt.get("down_limit")
                ),
                "source": rt.get("source", "ashare"),
                "errors": errors,
            }
    except Exception as e:
        errors.append(f"realtime exception: {type(e).__name__}: {e}")
    return {"code": code, "errors": errors, "source": "ashare"}


def _compute_limit_status(price, up_limit, down_limit):
    """业务层计算涨跌停状态"""
    if not all([price, up_limit, down_limit]) or price <= 0:
        return None
    du = (up_limit - price) / price * 100
    dd = (price - down_limit) / price * 100
    if price >= up_limit * 0.999:
        return "封涨停"
    if du < 2:
        return f"逼近涨停(距{du:.1f}%)"
    if price <= down_limit * 1.001:
        return "封跌停"
    if dd < 2:
        return f"逼近跌停(距{dd:.1f}%)"
    return f"距涨停{du:.1f}%/跌停{dd:.1f}%"


def fetch_kline(code: str, period: str = "day", limit: int = 60) -> Optional[list]:
    """
    获取 K 线。period: '60m' / 'day' / 'week' / 'month'
    返回 list of dict：{date, open, close, high, low, volume, amount}
    """
    code = normalize_code(code)
    klt_map = {"60m": 60, "day": 101, "week": 102, "month": 103}
    klt = klt_map.get(period, 101)
    errors = []
    try:
        ac = _ashare_core()
        kd = ac.kline(code, klt, limit, errors)
        if kd and kd.get("klines"):
            return kd["klines"]
    except Exception as e:
        errors.append(f"kline exception: {type(e).__name__}: {e}")
    return None


def fetch_fund_flow(code: str, days: int = 20) -> dict:
    """
    资金流数据。
    ashare 的 fflow 返回 list[{date,main,small,mid,big,xbig}]（东财口径）
    或 list[{date,main,xbig}]（新浪口径，无大小单）。
    """
    code = normalize_code(code)
    errors = []
    try:
        ac = _ashare_core()
        ff = ac.fflow(code, days, errors)
        if ff:
            return {
                "code": code,
                "recent": ff,                # list 按日期升序
                "today": ff[-1] if ff else None,
                "source": ff[-1].get("source", "ashare") if ff else None,
                "errors": errors,
            }
    except Exception as e:
        errors.append(f"fflow exception: {type(e).__name__}: {e}")
    return {"code": code, "errors": errors}


def fetch_technical(code: str, period: str = "day") -> dict:
    """
    技术指标。
    返回 dict: ma5/ma10/ma20/ma60/rsi14/atr14/macd/boll/swing_high_20/swing_low_20/
    swing_high_60/swing_low_60/close/recent_close
    """
    code = normalize_code(code)
    klt_map = {"60m": 60, "day": 101, "week": 102, "month": 103}
    klt = klt_map.get(period, 101)
    errors = []
    try:
        ac = _ashare_core()
        kd = ac.kline(code, klt, 120, errors)
        if kd and kd.get("klines"):
            tech = ac.build_tech(kd)
            if tech:
                boll = tech.get("boll") or {}
                macd = tech.get("macd") or {}
                return {
                    "code": code,
                    "period": period,
                    "close": tech.get("close"),
                    "ma5": tech.get("ma5"),
                    "ma10": tech.get("ma10"),
                    "ma20": tech.get("ma20"),
                    "ma60": tech.get("ma60"),
                    "rsi14": tech.get("rsi14"),
                    "atr14": tech.get("atr14"),
                    "macd_dif": macd.get("dif") if isinstance(macd, dict) else None,
                    "macd_dea": macd.get("dea") if isinstance(macd, dict) else None,
                    "macd_bar": macd.get("bar") if isinstance(macd, dict) else None,
                    "boll_upper": boll.get("upper") if isinstance(boll, dict) else None,
                    "boll_mid": boll.get("mid") if isinstance(boll, dict) else None,
                    "boll_lower": boll.get("lower") if isinstance(boll, dict) else None,
                    "swing_high_20": tech.get("swing_high_20"),
                    "swing_low_20": tech.get("swing_low_20"),
                    "swing_high_60": tech.get("swing_high_60"),
                    "swing_low_60": tech.get("swing_low_60"),
                    "recent_close": tech.get("recent_close"),
                    "source": "ashare",
                    "errors": errors,
                }
    except Exception as e:
        errors.append(f"technical exception: {type(e).__name__}: {e}")
    return {"code": code, "errors": errors}


def fetch_full(code: str) -> dict:
    """
    一站式获取：实时 + 技术 + 资金流 + 龙虎榜。
    """
    code = normalize_code(code)
    rt = fetch_realtime(code)
    tech = fetch_technical(code, "day")
    ff = fetch_fund_flow(code, 20)
    errors = []
    lhb_info = None
    try:
        ac = _ashare_core()
        lhb_info = ac.lhb(code, errors)
    except Exception:
        pass

    return {
        "code": code,
        "name": rt.get("name"),
        "realtime": rt,
        "technical": tech,
        "fund_flow": ff,
        "lhb": lhb_info,
        "errors": rt.get("errors", []) + tech.get("errors", []) + ff.get("errors", []) + errors,
    }


def fetch_market_scan(top_n: int = 15) -> dict:
    """
    全市场扫描：调用 ashare 的 scan.py。
    返回 raw_output + 简易解析的 codes 列表。
    """
    script = os.path.join(ASHARE_PATH, "scan.py")
    if not os.path.exists(script):
        return {"errors": [f"scan.py 不存在: {script}"], "source": "ashare"}
    try:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        result = subprocess.run(
            [sys.executable, script, str(top_n)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
            cwd=os.path.dirname(ASHARE_PATH),
            env=env,
        )
        out = result.stdout
        if result.returncode != 0:
            message = (result.stderr or out or "scan 执行失败").strip()
            return {"errors": [message[-1000:]], "source": "ashare", "raw_output": out}
        codes = re.findall(r"\b\d{6}\b", out)
        return {
            "raw_output": out,
            "codes_detected": list(dict.fromkeys(codes))[:top_n],
            "source": "ashare",
        }
    except subprocess.TimeoutExpired:
        return {"errors": ["scan 超时(>180s)"], "source": "ashare"}
    except Exception as e:
        return {"errors": [f"scan 异常: {e}"], "source": "ashare"}


def fetch_batch_realtime(codes: list, delay: float = 0.15, workers: int = 4) -> list:
    """受控并发抓取实时行情，保持输入顺序并限制请求并发。"""
    workers = max(1, min(int(workers), 6, len(codes) or 1))

    def fetch_one(item):
        index, code = item
        if delay:
            time.sleep((index % workers) * delay)
        return fetch_realtime(code)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        return list(executor.map(fetch_one, enumerate(codes)))


# === 指数专用抓取（绕过 ashare 的 secid bug） ===
# 东财指数 secid 规则：上海 1.000xxx，深圳 0.399xxx
INDEX_MAP = {
    "上证指数": ("1.000001", "sh000001"),
    "深证成指": ("0.399001", "sz399001"),
    "创业板指": ("0.399006", "sz399006"),
    "科创50":   ("1.000688", "sh000688"),
    "沪深300":  ("1.000300", "sh000300"),
    "中证500":  ("1.000905", "sh000905"),
    "中证1000": ("1.000852", "sh000852"),
    "中证2000": ("0.932000", "sz932000"),
}


def _fetch_index_tencent(name: str) -> dict:
    """腾讯指数接口（单只，作为东财失败时的回退）。"""
    _secid, code = INDEX_MAP[name]
    try:
        ac = _ashare_core()
        txt, e = ac.get_text(f"https://qt.gtimg.cn/q={code}", "gbk")
        if e or not txt or '"' not in txt:
            return {"name": name, "code": code, "errors": [f"腾讯指数: {e or '空响应'}"], "source": "tencent-index"}
        f = txt.split('"')[1].split("~")
        if len(f) < 40:
            return {"name": name, "code": code, "errors": ["腾讯指数: 字段不足"], "source": "tencent-index"}
        num = ac.num
        price, prev = num(f[3]), num(f[4])
        high, low = num(f[33]), num(f[34])
        return {
            "name": f[1] or name,
            "code": code,
            "price": price,
            "high": high,
            "low": low,
            "open": num(f[5]),
            "prev_close": prev,
            "volume": num(f[6]),
            "amount": (num(f[37]) or 0) * 10000,
            "change": (price - prev) if price is not None and prev is not None else None,
            "change_pct": num(f[32]),
            "amplitude": _calc_amplitude(high, low, prev),
            "source": "tencent-index",
            "errors": [],
        }
    except Exception as ex:
        return {"name": name, "code": code, "errors": [f"腾讯指数异常: {type(ex).__name__}: {ex}"], "source": "tencent-index"}


def fetch_index_realtime(name: str) -> dict:
    """
    抓取指定指数的实时行情。东财优先，腾讯回退（东财对频繁请求会 RemoteDisconnected）。
    """
    if name not in INDEX_MAP:
        return {"name": name, "errors": [f"未知指数: {name}"], "source": "eastmoney-index"}
    secid, code = INDEX_MAP[name]
    url = (
        f"https://push2.eastmoney.com/api/qt/stock/get?secid={secid}"
        f"&fields=f43,f44,f45,f46,f47,f48,f50,f57,f58,f60,f169,f170,f168"
    )
    try:
        ac = _ashare_core()
        d, e = ac.get(url, tries=1)
        if not e and d and d.get("data"):
            x = d["data"]
            def v(k, div=100):
                n = x.get(k)
                try:
                    if n in (None, "-", ""):
                        return None
                    return float(n) / div
                except (TypeError, ValueError):
                    return None
            return {
                "name": x.get("f58") or name,
                "code": code,
                "price": v("f43"),
                "high": v("f44"),
                "low": v("f45"),
                "open": v("f46"),
                "prev_close": v("f60"),
                "volume": x.get("f47"),
                "amount": x.get("f48"),
                "change": v("f169"),
                "change_pct": v("f170"),
                "amplitude": _calc_amplitude(v("f44"), v("f45"), v("f60")),
                "source": "eastmoney-index",
                "errors": [],
            }
        em_err = e or "空数据"
    except Exception as ex:
        em_err = f"{type(ex).__name__}: {ex}"
    # 东财失败 → 腾讯回退
    result = _fetch_index_tencent(name)
    if result.get("price") is None:
        result["errors"] = [f"东财指数: {em_err}"] + result.get("errors", [])
    return result


def _calc_amplitude(high, low, prev_close):
    """计算振幅：(high-low)/prev_close * 100%"""
    if not all([high, low, prev_close]) or prev_close <= 0:
        return None
    return (high - low) / prev_close * 100


def fetch_index_panel(names: list = None) -> list:
    """批量抓取指数（并行，避免 5 个指数串行重试导致接口超时）"""
    if names is None:
        names = ["上证指数", "深证成指", "创业板指", "科创50", "沪深300"]
    with ThreadPoolExecutor(max_workers=min(len(names), 5)) as executor:
        return list(executor.map(fetch_index_realtime, names))


# === 自测 ===
if __name__ == "__main__":
    import sys
    code = sys.argv[1] if len(sys.argv) > 1 else "300308"
    print(f"=== 实时行情 {code} ===")
    rt = fetch_realtime(code)
    for k, v in rt.items():
        print(f"  {k}: {v}")
    print(f"\n=== 技术指标 {code} ===")
    tech = fetch_technical(code)
    for k, v in tech.items():
        if k != "recent_close":
            print(f"  {k}: {v}")
    print(f"\n=== 资金流 {code} (前 3 条) ===")
    ff = fetch_fund_flow(code, 5)
    for row in (ff.get("recent") or [])[:3]:
        print(f"  {row}")


# =====================================================================
# 研报级数据扩展（2026-07-21 新增）
# =====================================================================

# ---- 跨市场联动（新浪 int_/hf_/fx_ 接口） ----
CROSS_MARKET_MAP = [
    # (新浪代码, 显示名, 类别, 价格字段索引, 涨跌%字段索引)
    ("int_nasdaq", "纳斯达克", "美股", 1, 3),
    ("int_sp500", "标普500", "美股", 1, 3),
    ("int_dji", "道琼斯", "美股", 1, 3),
    ("int_nikkei", "日经225", "亚太", 1, 3),
    ("int_hangseng", "恒生指数", "亚太", 1, 3),
]


def fetch_cross_market_indices() -> list:
    """抓全球股指（新浪 int_ 接口，批量一次请求）。"""
    codes = ",".join(item[0] for item in CROSS_MARKET_MAP)
    try:
        ac = _ashare_core()
        txt, e = ac.get_text(
            f"https://hq.sinajs.cn/list={codes}", "gbk",
            referer="https://finance.sina.com.cn/",
        )
        if e or not txt:
            return [{"errors": [f"跨市场股指: {e or '空响应'}"], "source": "sina-int"}]
        results = []
        for line in txt.strip().split(";"):
            line = line.strip()
            if not line or '"' not in line:
                continue
            content = line.split('"')[1]
            if not content:
                continue
            f = content.split(",")
            # 找到对应的名字（按返回顺序对应 CROSS_MARKET_MAP 顺序不可靠，用字段数判断）
            # int_ 格式: name, price, change, chg_pct, ...
            if len(f) < 4:
                continue
            name = f[0]
            def _n(v):
                try:
                    return float(v) if v not in (None, "", "-") else None
                except (TypeError, ValueError):
                    return None
            results.append({
                "name": name,
                "price": _n(f[1]),
                "change": _n(f[2]),
                "change_pct": _n(f[3]),
                "category": "股指",
                "source": "sina-int",
            })
        return results
    except Exception as ex:
        return [{"errors": [f"跨市场股指异常: {type(ex).__name__}: {ex}"], "source": "sina-int"}]


def fetch_cross_market_commodities() -> list:
    """抓黄金/原油/离岸人民币（新浪 hf_/fx_ 接口，字段格式不同，逐个查）。"""
    items = [
        ("hf_GC", "COMEX黄金", "商品"),
        ("hf_CL", "NYMEX原油", "商品"),
        ("fx_susdcnh", "离岸人民币", "汇率"),
    ]
    results = []
    for sym, name, category in items:
        try:
            ac = _ashare_core()
            txt, e = ac.get_text(
                f"https://hq.sinajs.cn/list={sym}", "gbk",
                referer="https://finance.sina.com.cn/",
            )
            if e or not txt or '"' not in txt:
                results.append({"name": name, "category": category, "errors": [f"{name}: {e or '空'}"], "source": "sina-hf"})
                continue
            content = txt.split('"')[1]
            if not content:
                results.append({"name": name, "category": category, "errors": [f"{name}: 空数据"], "source": "sina-hf"})
                continue
            f = content.split(",")
            def _n(v):
                try:
                    return float(v) if v not in (None, "", "-") else None
                except (TypeError, ValueError):
                    return None
            if sym.startswith("hf_"):
                # hf 格式: price, ?, prev_close, ...（无直接涨跌幅，用 (price-prev)/prev 算）
                price = _n(f[0])
                prev = _n(f[2])
                chg_pct = ((price - prev) / prev * 100) if price is not None and prev not in (None, 0) else None
                results.append({"name": name, "category": category, "price": price, "prev_close": prev, "change_pct": chg_pct, "source": "sina-hf"})
            elif sym.startswith("fx_"):
                # fx 格式: time, buy, sell, ..., prev_close（索引 8 是昨收）
                price = _n(f[1])
                prev = _n(f[8]) if len(f) > 8 else None
                chg_pct = ((price - prev) / prev * 100) if price is not None and prev not in (None, 0) else None
                results.append({"name": name, "category": category, "price": price, "prev_close": prev, "change_pct": chg_pct, "source": "sina-fx"})
        except Exception as ex:
            results.append({"name": name, "category": category, "errors": [f"{name}异常: {type(ex).__name__}: {ex}"], "source": "sina-hf"})
    return results


def fetch_cross_market() -> dict:
    """跨市场联动总览：全球股指 + 商品 + 汇率。"""
    indices = fetch_cross_market_indices()
    commodities = fetch_cross_market_commodities()
    all_items = indices + commodities
    errors = [err for item in all_items for err in (item.get("errors") or [])]
    valid = [item for item in all_items if item.get("price") is not None]
    return {
        "items": valid,
        "errors": errors,
        "total": len(all_items),
        "valid": len(valid),
        "source": "sina",
    }


# ---- 重点 ETF 涨跌幅（宽基 + 行业，作为 ETF 资金的近似替代） ----
KEY_ETFS = [
    ("510300", "沪深300ETF"),
    ("510500", "中证500ETF"),
    ("588000", "科创50ETF"),
    ("512480", "半导体ETF"),
    ("512760", "芯片ETF"),
    ("515790", "光伏ETF"),
    ("512690", "酒ETF"),
    ("512010", "医药ETF"),
    ("512880", "证券ETF"),
    ("518880", "黄金ETF"),
]


def fetch_key_etfs() -> dict:
    """抓重点 ETF 的实时行情（并发，ETF 代码走股票接口）。"""
    codes = [code for code, _name in KEY_ETFS]
    name_map = dict(KEY_ETFS)
    rt_list = fetch_batch_realtime(codes, delay=0.1, workers=5)
    results = []
    for rt in rt_list:
        code = rt.get("code")
        results.append({
            "code": code,
            "name": name_map.get(code, code),
            "price": rt.get("price"),
            "change_pct": rt.get("change_pct"),
            "amount_yi": (rt.get("amount") or 0) / 1e8 if rt.get("amount") else None,
            "source": rt.get("source"),
            "errors": rt.get("errors") or [],
        })
    valid = [r for r in results if r.get("price") is not None]
    errors = [err for r in results for err in r["errors"]]
    return {
        "items": results,
        "valid": len(valid),
        "total": len(results),
        "errors": errors,
        "note": "ETF 资金流专用接口当前限流，此处用重点 ETF 实时涨跌幅 + 成交额作为资金面近似。",
    }


# ---- 筹码股东户数变化（东财 datacenter，未被限流） ----
def fetch_chip_holder_changes(top_n: int = 15) -> dict:
    """抓股东户数变化榜（东财 datacenter RPT_HOLDERNUMLATEST）。
    户数大幅减少 = 筹码收敛（主力控盘）；户数大幅增加 = 筹码发散（散户进场）。
    注意：东财此接口数据更新频率低（约季度），报告会标注数据截止日。"""
    url = (
        "https://datacenter-web.eastmoney.com/api/data/v1/get"
        "?reportName=RPT_HOLDERNUMLATEST"
        "&columns=SECURITY_CODE,SECURITY_NAME_ABBR,HOLDER_NUM,HOLDER_NUM_CHANGE,HOLDER_NUM_RATIO,END_DATE"
        f"&pageSize={top_n * 2}&sortColumns=HOLDER_NUM_RATIO&sortTypes=1"
    )
    try:
        ac = _ashare_core()
        d, e = ac.get(url, tries=2)
        if e or not d:
            return {"errors": [f"筹码户数: {e or '空'}"], "source": "eastmoney-dc"}
        rows = ((d or {}).get("result") or {}).get("data") or []
        items = []
        latest_date = ""
        for r in rows:
            ratio = r.get("HOLDER_NUM_RATIO")
            if ratio is None:
                continue
            end_date = (r.get("END_DATE") or "")[:10]
            if end_date > latest_date:
                latest_date = end_date
            items.append({
                "code": r.get("SECURITY_CODE"),
                "name": r.get("SECURITY_NAME_ABBR"),
                "holder_num": r.get("HOLDER_NUM"),
                "holder_change": r.get("HOLDER_NUM_CHANGE"),
                "holder_change_pct": ratio,
                "end_date": end_date,
            })
        converging = [i for i in items if (i["holder_change_pct"] or 0) < 0][:top_n]
        diverging = sorted([i for i in items if (i["holder_change_pct"] or 0) > 0],
                           key=lambda x: -x["holder_change_pct"])[:top_n]
        return {
            "converging": converging,
            "diverging": diverging,
            "total": len(items),
            "data_end_date": latest_date,
            "errors": [],
            "source": "eastmoney-dc",
        }
    except Exception as ex:
        return {"errors": [f"筹码户数异常: {type(ex).__name__}: {ex}"], "source": "eastmoney-dc"}


# ---- 板块内部对比（今日 vs 5 日 vs 20 日） ----
def fetch_sector_comparison(sector_names: list = None) -> dict:
    """对自选股涉及的行业板块，计算今日/5日/20日涨跌幅，标注行情阶段。
    阶段规则（纯模板，不用 LLM）：
      今日>0 且 5日>3% 且 20日>8% → 主升浪延续
      今日<0 且 5日>3% → 高位分歧
      今日<0 且 5日<-3% 且 20日<-8% → 退潮/补跌
      今日>0 且 5日<-2% → 超跌反弹
      其他 → 震荡"""
    if sector_names is None:
        # 默认抓东财行业板块涨幅前 15 + 跌幅前 15，覆盖主流方向
        sector_names = []
    result = {}
    # 板块今日行情（用 stock-sector-recommend 的东财板块接口）
    try:
        from importlib import import_module
        sector_mod = import_module("stock-sector-recommend.scripts.main") if False else None
    except Exception:
        sector_mod = None
    # 直接内联抓东财板块（避免跨 skill import 的复杂度）
    def _fetch_em_sectors(fs_filter, top_n=20):
        url = (
            f"https://push2delay.eastmoney.com/api/qt/clist/get?pn=1&pz={top_n}&po=1&np=1"
            f"&fs={fs_filter}&fields=f12,f14,f3,f62&fid=f3"
        )
        ac = _ashare_core()
        d, e = ac.get(url, tries=2)
        if e or not d:
            return []
        rows = ((d or {}).get("data") or {}).get("diff") or []
        out = []
        for r in rows:
            try:
                pct = float(r.get("f3")) / 100 if r.get("f3") not in (None, "-", "") else None
            except (TypeError, ValueError):
                pct = None
            out.append({"code": r.get("f12"), "name": r.get("f14"), "change_pct": pct})
        return out

    sectors = _fetch_em_sectors("m:90+t:2", 30)
    if not sectors:
        return {"errors": ["板块行情接口限流"], "source": "eastmoney-sector"}

    # 5 日 / 20 日涨跌幅：用东财板块 K 线（并发，否则 20 板块 × 2 周期串行太慢）
    def _sector_kline_change(code, days):
        url = (
            f"https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=90.{code}"
            f"&klt=101&fqt=1&lmt={days + 1}&end=20500101&fields1=f1,f2,f3&fields2=f51,f53"
        )
        ac = _ashare_core()
        d, e = ac.get(url, tries=3)
        if e or not d:
            return None
        rows = ((d or {}).get("data") or {}).get("klines") or []
        closes = []
        for r in rows:
            p = r.split(",") if isinstance(r, str) else []
            if len(p) >= 2:
                try:
                    closes.append(float(p[1]))
                except (TypeError, ValueError):
                    pass
        if len(closes) < 2:
            return None
        return (closes[-1] - closes[0]) / closes[0] * 100

    def _enrich_one(s):
        chg_1d = s["change_pct"]
        chg_5d = _sector_kline_change(s["code"], 5) if s.get("code") else None
        chg_20d = _sector_kline_change(s["code"], 20) if s.get("code") else None
        # 阶段判断
        stage = "震荡"
        if chg_1d is not None and chg_5d is not None and chg_20d is not None:
            if chg_1d > 0 and chg_5d > 3 and chg_20d > 8:
                stage = "主升浪延续"
            elif chg_1d < 0 and chg_5d > 3:
                stage = "高位分歧"
            elif chg_1d < 0 and chg_5d < -3 and chg_20d < -8:
                stage = "退潮/补跌"
            elif chg_1d > 0 and chg_5d < -2:
                stage = "超跌反弹"
        return {
            "code": s["code"],
            "name": s["name"],
            "change_1d": chg_1d,
            "change_5d": chg_5d,
            "change_20d": chg_20d,
            "stage": stage,
        }

    with ThreadPoolExecutor(max_workers=5) as executor:
        enriched = list(executor.map(_enrich_one, sectors[:20]))
    return {
        "items": enriched,
        "errors": [],
        "source": "eastmoney-sector",
        "note": "阶段判断基于今日/5日/20日涨跌幅的固定规则，非 LLM 生成。",
    }
