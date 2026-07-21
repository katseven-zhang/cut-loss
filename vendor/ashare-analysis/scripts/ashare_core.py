#!/usr/bin/env python3
"""
ashare_core :: A股(沪深北) 多空分析の共有ライブラリ。
実データ元 = 東方財富(eastmoney) 公開JSON: 実時行情 / K線(日周月/分) / 主力資金流。
API key 不要・依存なし(stdlib urllib)。捏造禁止: 取得失敗は errors[] に記録。
"""
import calendar
from datetime import datetime, timedelta, timezone
import json, urllib.request, time
import math

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
_SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")

def get(url, tries=4, referer="https://quote.eastmoney.com/"):
    """East money throttles bursts -> retry w/ backoff + browser-ish headers + politeness gap."""
    last = None
    for i in range(tries):
        try:
            time.sleep(0.18)  # politeness gap (avoids RemoteDisconnected on rapid calls)
            req = urllib.request.Request(url, headers={
                "User-Agent": _UA, "Referer": referer,
                "Accept": "application/json, text/plain, */*", "Connection": "close"})
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.loads(r.read().decode("utf-8", "ignore")), None
        except Exception as e:
            last = f"{type(e).__name__}: {e}"
            time.sleep(0.7 * (i + 1))  # backoff before retry
    return None, last

def get_text(url, encoding="utf-8", tries=3, referer="https://gu.qq.com/"):
    """Raw-text fetch (for Tencent qt.gtimg GBK, non-JSON)."""
    last = None
    for i in range(tries):
        try:
            time.sleep(0.15)
            req = urllib.request.Request(url, headers={
                "User-Agent": _UA, "Referer": referer, "Connection": "close"})
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.read().decode(encoding, "ignore"), None
        except Exception as e:
            last = f"{type(e).__name__}: {e}"; time.sleep(0.5 * (i + 1))
    return None, last

def tencent_sym(code):
    sid, c = secid(code)
    if c[:1] in ("8", "4") or c[:3] == "920": return "bj" + c
    return ("sh" if sid.startswith("1.") else "sz") + c

def num(x):
    try:
        if x in ("-", "", None): return None
        value = float(x)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None
def pct(a, b): return None if a is None or b in (None, 0) else (a - b) / b * 100.0


def _valid_ohlc(open_price, close, high, low):
    values = (open_price, close, high, low)
    return (None not in values and all(value > 0 for value in values)
            and low <= min(open_price, close) <= max(open_price, close) <= high)

# ---------- 代码 -> 东财 secid (1.=沪 0.=深/北) ----------
def secid(code):
    c = "".join(ch for ch in str(code).lower() if ch.isdigit())
    if c.startswith("920"):
        return f"0.{c}", c
    if c[:1] in ("6", "5", "9") or c[:2] in ("11", "68", "51", "58"):
        return f"1.{c}", c
    return f"0.{c}", c


def kline_bar_closed(value, klt, now=None):
    """Conservatively infer whether a provider's last A-share bar has closed."""
    if not value:
        return False
    text = str(value).strip()
    parsed = None
    for candidate in (text, text.replace("/", "-")):
        try:
            parsed = datetime.fromisoformat(candidate)
            break
        except ValueError:
            continue
    if parsed is None:
        return False

    current = now or datetime.now(_SHANGHAI)
    if current.tzinfo is not None:
        current = current.astimezone(_SHANGHAI).replace(tzinfo=None)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(_SHANGHAI).replace(tzinfo=None)

    if klt == 60:
        if parsed.date() < current.date():
            return True
        if parsed.date() > current.date():
            return False
        if " " not in text and "T" not in text:
            return current.hour >= 15
        return current >= parsed
    if klt == 101:
        return parsed.date() < current.date() or (
            parsed.date() == current.date() and (current.hour, current.minute) >= (15, 0)
        )
    if klt == 102:
        parsed_week = parsed.date().isocalendar()[:2]
        current_week = current.date().isocalendar()[:2]
        if parsed_week < current_week:
            return True
        return parsed_week == current_week and (
            current.weekday() > 4 or (current.weekday() == 4 and (current.hour, current.minute) >= (15, 0))
        )
    if klt == 103:
        parsed_month = (parsed.year, parsed.month)
        current_month = (current.year, current.month)
        if parsed_month < current_month:
            return True
        last_day = calendar.monthrange(current.year, current.month)[1]
        return parsed_month == current_month and current.day == last_day and (current.hour, current.minute) >= (15, 0)
    return parsed <= current


def annotate_kline(kline, klt, now=None):
    if not kline or not kline.get("date"):
        return kline
    out = dict(kline)
    out["timeframe_code"] = klt
    out["last_bar_time"] = str(kline["date"][-1])
    out["last_bar_closed"] = kline_bar_closed(out["last_bar_time"], klt, now=now)
    return out


def closed_kline(kline):
    """Return a copy ending at the latest inferred closed bar."""
    if not kline or not kline.get("date"):
        return None
    out = dict(kline)
    out["raw_last_bar_time"] = kline.get("last_bar_time", str(kline["date"][-1]))
    out["raw_last_bar_closed"] = kline.get("last_bar_closed")
    if kline.get("last_bar_closed") is False:
        length = len(kline["date"])
        for key, value in kline.items():
            if isinstance(value, list) and len(value) == length:
                out[key] = value[:-1]
    if not out.get("date"):
        return None
    out["last_bar_time"] = str(out["date"][-1])
    out["last_bar_closed"] = True
    return out

# ---------- indicators ----------
def ema(vals, p):
    if not vals: return None
    k = 2/(p+1); e = vals[0]
    for v in vals[1:]: e = v*k + e*(1-k)
    return e
def ema_series(vals, p):
    if not vals: return []
    k = 2/(p+1); out = [vals[0]]
    for v in vals[1:]: out.append(v*k + out[-1]*(1-k))
    return out
def ma(closes, n): return sum(closes[-n:])/n if len(closes) >= n else None
def rsi(closes, p=14):
    if len(closes) < p+1: return None
    g = l = 0.0
    for i in range(1, p+1):
        d = closes[i]-closes[i-1]; g += max(d, 0); l += max(-d, 0)
    ag, al = g/p, l/p
    for i in range(p+1, len(closes)):
        d = closes[i]-closes[i-1]
        ag = (ag*(p-1)+max(d, 0))/p; al = (al*(p-1)+max(-d, 0))/p
    return 100.0 if al == 0 else 100 - 100/(1+ag/al)
def atr(highs, lows, closes, p=14):
    n = len(closes)
    if n < p+1: return None
    trs = [max(highs[i]-lows[i], abs(highs[i]-closes[i-1]), abs(lows[i]-closes[i-1])) for i in range(1, n)]
    a = sum(trs[:p])/p
    for i in range(p, len(trs)): a = (a*(p-1)+trs[i])/p
    return a
def macd(closes):
    if len(closes) < 27: return None
    e12, e26 = ema_series(closes, 12), ema_series(closes, 26)
    dif = [a-b for a, b in zip(e12, e26)]
    dea = ema_series(dif, 9)
    cross = ("金叉" if dif[-1] > dea[-1] and dif[-2] <= dea[-2]
             else "死叉" if dif[-1] < dea[-1] and dif[-2] >= dea[-2]
             else "多头" if dif[-1] > dea[-1] else "空头")
    return {"dif": dif[-1], "dea": dea[-1], "bar": 2*(dif[-1]-dea[-1]), "cross": cross}
def boll(closes, n=20, k=2):
    if len(closes) < n: return None
    w = closes[-n:]; mid = sum(w)/n
    sd = (sum((x-mid)**2 for x in w)/n) ** 0.5
    up, low = mid+k*sd, mid-k*sd
    return {"mid": mid, "up": up, "low": low, "pos": (closes[-1]-low)/(up-low) if up > low else 0.5}
def wtrend(series):
    s = [x for x in series if x is not None]
    if len(s) < 2: return 0
    d = s[-1]-s[0]; base = abs(s[0]) or 1
    return 1 if d/base > 0.0005 else -1 if d/base < -0.0005 else 0

# ---------- 东财 fetchers ----------
# ---- 实时行情: 东财优先, 腾讯回退 ----
def _em_realtime(code):
    sid, _ = secid(code)
    d, e = get(f"https://push2.eastmoney.com/api/qt/stock/get?secid={sid}"
               "&fields=f43,f44,f45,f46,f47,f48,f50,f51,f52,f57,f58,f60,f162,f167,f168,f169,f170")
    if e: return None, e
    x = (d or {}).get("data")
    if not x: return None, "空(代码或休市?)"
    def v(k, div=100):
        n = num(x.get(k)); return n/div if n is not None else None
    return {"code": x.get("f57"), "name": x.get("f58"), "source": "东财",
            "price": v("f43"), "high": v("f44"), "low": v("f45"), "open": v("f46"), "prevclose": v("f60"),
            "vol": num(x.get("f47")), "amount": num(x.get("f48")),
            "vol_ratio": v("f50"), "up_limit": v("f51"), "down_limit": v("f52"),
            "pe": v("f162"), "pb": v("f167"), "turnover": v("f168"),
            "chg": v("f169"), "chg_pct": v("f170")}, None
def _tc_realtime(code):
    txt, e = get_text(f"https://qt.gtimg.cn/q={tencent_sym(code)}", "gbk")
    if e or not txt or '"' not in txt: return None, e or "空响应"
    try:
        f = txt.split('"')[1].split("~")   # 索引经实值核对确定
        if len(f) < 53: return None, "字段不足"
        return {"code": f[2], "name": f[1], "source": "腾讯", "price": num(f[3]),
                "high": num(f[33]), "low": num(f[34]), "open": num(f[5]), "prevclose": num(f[4]),
                "vol": num(f[6]), "amount": (num(f[37]) or 0)*10000,
                "vol_ratio": num(f[49]), "up_limit": num(f[47]), "down_limit": num(f[48]),
                "pe": num(f[52]), "pb": num(f[46]), "turnover": num(f[38]),
                "chg": num(f[31]), "chg_pct": num(f[32])}, None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _sina_realtime(code):
    txt, e = get_text(
        f"https://hq.sinajs.cn/list={tencent_sym(code)}", "gbk",
        referer="https://finance.sina.com.cn/",
    )
    if e or not txt or '"' not in txt:
        return None, e or "空响应"
    try:
        fields = txt.split('"')[1].split(",")
        if len(fields) < 32 or not fields[0]:
            return None, "字段不足"
        price, previous = num(fields[3]), num(fields[2])
        change = price - previous if price is not None and previous is not None else None
        return {
            "code": secid(code)[1], "name": fields[0], "source": "新浪",
            "price": price, "high": num(fields[4]), "low": num(fields[5]),
            "open": num(fields[1]), "prevclose": previous,
            "vol": num(fields[8]), "amount": num(fields[9]),
            "vol_ratio": None, "up_limit": None, "down_limit": None,
            "pe": None, "pb": None, "turnover": None,
            "chg": change, "chg_pct": pct(price, previous),
        }, None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def realtime(code, errors):
    d, e = _em_realtime(code)
    if d: return d
    t, te = _tc_realtime(code)
    if t:
        errors.append(f"行情源: 东财失败({e})→腾讯")
        return t
    s, se = _sina_realtime(code)
    if s:
        errors.append(f"行情源: 东财失败({e})；腾讯失败({te})→新浪")
        return s
    errors.append(f"实时行情全部失败: 东财={e}；腾讯={te}；新浪={se}")
    return None

# ---- K线: 东财优先, 腾讯回退(日/周/月) ----
def _em_kline(code, klt, lmt):
    sid, _ = secid(code)
    d, e = get(f"https://push2his.eastmoney.com/api/qt/stock/kline/get?secid={sid}"
               f"&klt={klt}&fqt=1&lmt={lmt}&end=20500101&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57,f61")
    if e: return None, e
    rows = ((d or {}).get("data") or {}).get("klines")
    if not rows: return None, "空"
    dates, o, c, h, l, vol, amt, tov = [], [], [], [], [], [], [], []
    malformed = 0
    for r in rows:
        p = r.split(",") if isinstance(r, str) else []
        if len(p) < 7:
            malformed += 1
            continue
        open_price, close, high, low = (num(p[1]), num(p[2]), num(p[3]), num(p[4]))
        if not p[0] or not _valid_ohlc(open_price, close, high, low):
            malformed += 1
            continue
        dates.append(p[0]); o.append(open_price); c.append(close); h.append(high); l.append(low)
        vol.append(num(p[5])); amt.append(num(p[6])); tov.append(num(p[7]) if len(p) > 7 else None)
    if not c:
        return None, "无有效K线"
    return {"date": dates, "open": o, "close": c, "source": "东财", "high": h, "low": l,
            "vol": vol, "amount": amt, "turnover": tov, "malformed_rows": malformed}, None
def _tc_kline(code, klt, lmt):
    sym = tencent_sym(code)
    if klt == 60:
        period = "m60"
        d, e = get(f"https://ifzq.gtimg.cn/appstock/app/kline/mkline?param={sym},{period},,{lmt}")
    else:
        period = {101: "day", 102: "week", 103: "month"}.get(klt)
        if not period:
            return None, "不支持该周期"
        d, e = get(f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},{period},,,{lmt},qfq")
    if e:
        return None, e
    node = ((d or {}).get("data") or {}).get(sym) or {}
    arr = node.get("m60") if klt == 60 else None
    for key in ("qfq"+period, period, "qfqday", "day") if arr is None else ():
        if isinstance(node.get(key), list) and node[key]: arr = node[key]; break
    if arr is None:
        for vv in node.values():
            if isinstance(vv, list) and vv and isinstance(vv[0], list): arr = vv; break
    if not arr:
        return None, "空响应"
    dates, o, c, h, l, vol = [], [], [], [], [], []   # [date,open,close,high,low,volume,...]
    malformed = 0
    for r in arr:
        if not isinstance(r, (list, tuple)) or len(r) < 5:
            malformed += 1
            continue
        open_price, close, high, low = (num(r[1]), num(r[2]), num(r[3]), num(r[4]))
        if not r[0] or not _valid_ohlc(open_price, close, high, low):
            malformed += 1
            continue
        raw_date = str(r[0])
        if klt == 60 and len(raw_date) == 12 and raw_date.isdigit():
            raw_date = (f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:8]} "
                        f"{raw_date[8:10]}:{raw_date[10:12]}:00")
        dates.append(raw_date); o.append(open_price); c.append(close); h.append(high); l.append(low)
        vol.append(num(r[5]) if len(r) > 5 else None)
    if not c:
        return None, "无有效K线"
    return ({"date": dates, "open": o, "close": c, "high": h, "low": l, "vol": vol,
             "amount": [None]*len(c), "turnover": [None]*len(c), "source": "腾讯",
             "malformed_rows": malformed}, None)


def _sina_kline(code, klt, lmt):
    scale = {101: 240, 60: 60, 30: 30, 15: 15, 5: 5}.get(klt)   # 周/月 新浪不支持
    if not scale:
        return None, "不支持该周期"
    d, e = get(f"https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
               f"CN_MarketData.getKLineData?symbol={tencent_sym(code)}&scale={scale}&ma=no&datalen={lmt}",
               referer="https://finance.sina.com.cn")
    if e:
        return None, e
    if not isinstance(d, list) or not d:
        return None, "空响应"
    dates, o, c, h, l, vol = [], [], [], [], [], []
    malformed = 0
    for r in d:                                   # 新浪已是 旧→新
        if not isinstance(r, dict):
            malformed += 1
            continue
        open_price, close, high, low = (num(r.get("open")), num(r.get("close")),
                                        num(r.get("high")), num(r.get("low")))
        if not r.get("day") or not _valid_ohlc(open_price, close, high, low):
            malformed += 1
            continue
        dates.append(r.get("day")); o.append(open_price); c.append(close); h.append(high); l.append(low)
        vol.append(num(r.get("volume")))
    if not c:
        return None, "无有效K线"
    return ({"date": dates, "open": o, "close": c, "high": h, "low": l, "vol": vol,
             "amount": [None]*len(c), "turnover": [None]*len(c), "source": "新浪",
             "malformed_rows": malformed}, None)


def _aggregate_daily_kline(daily, klt, lmt):
    groups = []
    current_key = None
    current = None
    length = len(daily.get("date") or [])
    for index in range(length):
        try:
            parsed = datetime.fromisoformat(str(daily["date"][index])[:10])
        except (TypeError, ValueError):
            continue
        key = parsed.isocalendar()[:2] if klt == 102 else (parsed.year, parsed.month)
        row = {
            "date": daily["date"][index], "open": daily["open"][index],
            "close": daily["close"][index], "high": daily["high"][index],
            "low": daily["low"][index], "vol": daily["vol"][index],
            "amount": daily["amount"][index], "turnover": daily["turnover"][index],
        }
        if key != current_key:
            current_key = key
            current = row
            groups.append(current)
            continue
        current["date"] = row["date"]
        current["close"] = row["close"]
        current["high"] = max(current["high"], row["high"])
        current["low"] = min(current["low"], row["low"])
        for field in ("vol", "amount", "turnover"):
            values = (current.get(field), row.get(field))
            current[field] = sum(value for value in values if value is not None) if any(value is not None for value in values) else None
    groups = groups[-lmt:]
    label = "周线" if klt == 102 else "月线"
    return {
        field: [row[field] for row in groups]
        for field in ("date", "open", "close", "high", "low", "vol", "amount", "turnover")
    } | {"source": f"搜狐日线聚合{label}", "malformed_rows": daily.get("malformed_rows", 0)}


def _sohu_kline(code, klt, lmt):
    if klt not in (101, 102, 103):
        return None, "不支持该周期"
    days = max(lmt * {101: 3, 102: 10, 103: 40}[klt], {101: 365, 102: 800, 103: 2500}[klt])
    end = datetime.now().strftime("%Y%m%d")
    start = (datetime.now() - timedelta(days=days)).strftime("%Y%m%d")
    _, normalized = secid(code)
    url = (f"https://q.stock.sohu.com/hisHq?code=cn_{normalized}&start={start}&end={end}"
           "&stat=1&order=D&period=d&callback=historySearchHandler&rt=jsonp")
    text, error = get_text(url, referer="https://q.stock.sohu.com/")
    if error:
        return None, error
    try:
        payload = (text or "").strip()
        prefix = "historySearchHandler("
        if not payload.startswith(prefix):
            return None, "响应格式异常"
        payload = payload[len(prefix):]
        if payload.endswith(");"):
            payload = payload[:-2]
        elif payload.endswith(")"):
            payload = payload[:-1]
        document = json.loads(payload)
        node = document[0] if isinstance(document, list) and document else {}
        rows = node.get("hq") or []
    except (ValueError, TypeError, KeyError) as exc:
        return None, f"解析失败: {type(exc).__name__}: {exc}"
    dates, o, c, h, l, vol, amount, turnover = [], [], [], [], [], [], [], []
    malformed = 0
    for row in reversed(rows):
        if not isinstance(row, list) or len(row) < 9:
            malformed += 1
            continue
        open_price, close, low, high = num(row[1]), num(row[2]), num(row[5]), num(row[6])
        if not row[0] or not _valid_ohlc(open_price, close, high, low):
            malformed += 1
            continue
        dates.append(row[0]); o.append(open_price); c.append(close); h.append(high); l.append(low)
        vol.append((num(row[7]) or 0) * 100)
        amount.append((num(row[8]) or 0) * 10000)
        turnover.append(num(str(row[9]).rstrip("%")) if len(row) > 9 else None)
    if not c:
        return None, "无有效K线"
    daily = {"date": dates, "open": o, "close": c, "high": h, "low": l,
             "vol": vol, "amount": amount, "turnover": turnover,
             "source": "搜狐", "malformed_rows": malformed}
    if klt == 101:
        result = {key: value[-lmt:] if isinstance(value, list) else value for key, value in daily.items()}
        return result, None
    return _aggregate_daily_kline(daily, klt, lmt), None


def kline(code, klt, lmt, errors):
    sources = [("东财", _em_kline), ("腾讯", _tc_kline)]
    if klt in (60, 101):
        sources.append(("新浪", _sina_kline))
    if klt in (101, 102, 103):
        sources.append(("搜狐", _sohu_kline))
    failures = []
    for name, fetcher in sources:
        data, error = fetcher(code, klt, lmt)
        if not data:
            failures.append(f"{name}={error or '空响应'}")
            continue
        if failures:
            errors.append(f"K线{klt}: {'；'.join(failures)}→{name}")
        if data.get("malformed_rows"):
            errors.append(f"K线{klt}: {name}跳过{data['malformed_rows']}条无效记录")
        return annotate_kline(data, klt)
    errors.append(f"K线{klt}全部失败: {'；'.join(failures)}")
    return None

def _em_fflow(code, lmt):
    """东财主力资金流(日). 每行 date,主力,小单,中单,大单,超大单 (净流入元)."""
    sid, _ = secid(code)
    d, e = get(f"https://push2.eastmoney.com/api/qt/stock/fflow/kline/get?secid={sid}"
               f"&lmt={lmt}&klt=101&fields1=f1,f2,f3,f7&fields2=f51,f52,f53,f54,f55,f56")
    if e: return None
    rows = ((d or {}).get("data") or {}).get("klines")
    if not rows: return None
    out = []
    for r in rows:
        if not isinstance(r, str):
            continue
        p = r.split(",")
        if len(p) < 6 or not p[0]:
            continue
        out.append({"date": p[0], "main": num(p[1]), "small": num(p[2]),
                    "mid": num(p[3]), "big": num(p[4]), "xbig": num(p[5]), "source": "东财"})
    return out or None
def _sina_fflow(code, lmt):
    """新浪资金流(口径不同): netamount=主力净流入, r0_net=超大单净流入."""
    d, e = get(f"https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
               f"MoneyFlow.ssl_qsfx_zjlrqs?daima={tencent_sym(code)}&num={lmt}&sort=opendate&asc=0",
               referer="https://finance.sina.com.cn")
    if e or not isinstance(d, list) or not d: return None
    out = []
    for r in reversed(d):                          # 新浪 新→旧, 反转成 旧→新
        if not isinstance(r, dict) or not r.get("opendate"):
            continue
        out.append({"date": (r.get("opendate") or "")[:10], "main": num(r.get("netamount")),
                    "xbig": num(r.get("r0_net")), "big": None, "mid": None, "small": None,
                    "source": "新浪"})
    return out or None
def fflow(code, lmt, errors):
    d = _em_fflow(code, lmt)
    if d: return d
    s = _sina_fflow(code, lmt)
    if s: errors.append("主力资金流: 东财不可用→新浪(口径不同)"); return s
    errors.append("主力资金流: 东财+新浪均失败"); return None

def lhb(code, errors):
    """龙虎榜(东财datacenter-web, 与push2不同源常可用). 返回最近一次上榜信息."""
    _, c = secid(code)
    url = ("https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_DAILYBILLBOARD_DETAILSNEW"
           "&columns=SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_DATE,EXPLANATION,EXPLAIN,CHANGE_RATE,"
           "BILLBOARD_NET_AMT,BILLBOARD_BUY_AMT,BILLBOARD_SELL_AMT&source=DataCenter"
           f"&sortColumns=TRADE_DATE&sortTypes=-1&pageSize=3&filter=(SECURITY_CODE=%22{c}%22)")
    d, e = get(url)
    if e: errors.append(f"龙虎榜: {e}"); return None
    rows = ((d or {}).get("result") or {}).get("data")
    if not rows: return {"on_list": False}
    r = rows[0]
    return {"on_list": True, "date": (r.get("TRADE_DATE") or "")[:10],
            "reason": r.get("EXPLANATION"), "detail": r.get("EXPLAIN"),
            "net_amt": num(r.get("BILLBOARD_NET_AMT")), "buy": num(r.get("BILLBOARD_BUY_AMT")),
            "sell": num(r.get("BILLBOARD_SELL_AMT")), "change_rate": num(r.get("CHANGE_RATE"))}

def build_tech(kd):
    """日K dict -> 技术指标. """
    if not kd: return None
    cleaned = [(close, high, low) for close, high, low in zip(
        kd.get("close", []), kd.get("high", []), kd.get("low", []))
        if None not in (close, high, low) and low <= close <= high and low > 0]
    if not cleaned:
        return None
    c, h, l = (list(values) for values in zip(*cleaned)); n = len(c)
    return {"n": n, "ma5": ma(c, 5), "ma10": ma(c, 10), "ma20": ma(c, 20), "ma60": ma(c, 60),
            "rsi14": rsi(c), "atr14": atr(h, l, c), "macd": macd(c), "boll": boll(c),
            "swing_high_20": max(h[-20:]) if n >= 20 else None,
            "swing_low_20": min(l[-20:]) if n >= 20 else None,
            "swing_high_60": max(h[-60:]) if n >= 60 else None,
            "swing_low_60": min(l[-60:]) if n >= 60 else None,
            "close": c[-1], "recent_close": [round(x, 2) for x in c[-10:]]}

# ---------- 信号打标 ----------
def _t_limit(rt):
    p, up, dn = rt.get("price"), rt.get("up_limit"), rt.get("down_limit")
    if None in (p, up, dn) or p <= 0: return ("—", 0)
    du, dd = (up-p)/p*100, (p-dn)/p*100
    if p >= up*0.999:  return ("封涨停·极强(次日博弈)", 1.5)
    if du < 2:         return (f"逼近涨停(距{du:.1f}%)·强", 1.2)
    if p <= dn*1.001:  return ("封跌停·极弱", -1.5)
    if dd < 2:         return (f"逼近跌停(距{dd:.1f}%)·弱", -1.2)
    return (f"距涨停{du:.1f}%/跌停{dd:.1f}%·中性区", 0)
def _t_mainflow(today, amount):
    if today is None or not amount: return ("—", 0)
    r = today/amount
    if r > 0.10:  return (f"主力大幅净流入({today/1e8:+.2f}亿)", 1.5)
    if r > 0.03:  return (f"主力净流入({today/1e8:+.2f}亿)", 0.8)
    if r < -0.10: return (f"主力大幅净流出({today/1e8:+.2f}亿)", -1.5)
    if r < -0.03: return (f"主力净流出({today/1e8:+.2f}亿)", -0.8)
    return (f"主力资金基本平衡({today/1e8:+.2f}亿)", 0)
def _t_mainflow5(rows):
    if not rows: return ("—", 0)
    values = [x.get("main") for x in rows[-5:] if isinstance(x, dict) and x.get("main") is not None]
    if not values:
        return ("—缺近5日有效资金流", 0)
    cum = sum(values)
    tr = wtrend(values)
    direction = "净流入" if cum > 0 else "净流出" if cum < 0 else "净额持平"
    tag = "近5日累计" + direction + f"{cum/1e8:+.2f}亿"
    return (tag + ("·增势" if tr > 0 else "·减势" if tr < 0 else ""),
            0.7 if cum > 0 else -0.7 if cum < 0 else 0)
def _t_volprice(chg_pct, vol_ratio):
    if chg_pct is None or vol_ratio is None: return ("—", 0)
    up = chg_pct > 0
    if vol_ratio > 1.2:
        return ("量价齐升·健康", 1.2) if up else ("放量下跌·出货嫌疑", -1.2)
    if vol_ratio < 0.8:
        return ("缩量上涨·上攻乏力", 0.3) if up else ("缩量回调·抛压不重", -0.2)
    return ("量能平稳", 0.2 if up else -0.2)
def _t_ma(t, price):
    m5, m10, m20, m60 = t.get("ma5"), t.get("ma10"), t.get("ma20"), t.get("ma60")
    if None in (m5, m10, m20): return ("—", 0)
    if m5 > m10 > m20 and (m60 is None or m20 > m60): return ("均线多头排列", 1.2)
    if m5 < m10 < m20 and (m60 is None or m20 < m60): return ("均线空头排列", -1.2)
    return ("均线纠缠·震荡", 0)
def _t_macd(m):
    if not m: return ("—", 0)
    c = m["cross"]; wl = "水上" if m["dif"] > 0 else "水下"
    return {"金叉": (f"MACD金叉({wl})", 1.0), "死叉": (f"MACD死叉({wl})", -1.0),
            "多头": (f"MACD多头({wl})", 0.5), "空头": (f"MACD空头({wl})", -0.5)}[c]
def _t_rsi(t):
    r = t.get("rsi14")
    if r is None: return ("—", 0)
    if r >= 70: return (f"RSI{r:.0f} 超买", -0.5)
    if r >= 55: return (f"RSI{r:.0f} 偏强", 0.5)
    if r > 45:  return (f"RSI{r:.0f} 中性", 0)
    if r > 30:  return (f"RSI{r:.0f} 偏弱", -0.5)
    return (f"RSI{r:.0f} 超卖", 1)
def _t_turnover(tv):
    if tv is None: return ("—", 0)
    if tv > 15: return (f"换手{tv:.1f}%·过热(游资博弈)", -0.3)
    if tv >= 3: return (f"换手{tv:.1f}%·活跃", 0.3)
    if tv < 1:  return (f"换手{tv:.1f}%·清淡", -0.2)
    return (f"换手{tv:.1f}%·温和", 0)
def _t_boll(t):
    b = t.get("boll")
    if not b: return ("—", 0)
    p = b["pos"]
    if p > 0.9: return ("触BOLL上轨·超买", -0.3)
    if p < 0.1: return ("触BOLL下轨·超卖", 0.5)
    return (f"BOLL中位({p*100:.0f}%)", 0)

def _fmt(x, nd=2):
    return "—" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))
def bias_emoji(s):
    if s >= 1:  return "偏多✅"
    if s > 0:   return "偏多"
    if s <= -1: return "偏空🔻"
    if s < 0:   return "偏空⚠️"
    return "中性➖"

def _t_lhb(info):
    if not info or not info.get("on_list"): return None
    net, detail = info.get("net_amt"), info.get("detail") or ""
    # EXPLAIN is a provider description, not a verified investor-identity feed.
    # Keep the original fact visible, but do not turn a keyword into a conclusion.
    seat_note = "原始说明含“机构”字样（未核验）" if "机构" in detail else "席位属性未核验"
    if net and net > 0: return (f"龙虎榜净买{net/1e8:+.2f}亿·{seat_note}", 0.8)
    if net and net < 0: return (f"龙虎榜净卖{net/1e8:+.2f}亿·{seat_note}", -0.8)
    return (f"龙虎榜上榜·{seat_note}", 0)

def signal_rows(rt, tech, ff_today, ff5, lhb=None, lhb_today=False):
    amount = rt.get("amount")
    rows = [
        ("涨跌停状态", _fmt_price(rt.get("price")), *_t_limit(rt)),
        ("主力资金(今)", (f"{ff_today/1e8:+.2f}亿" if ff_today is not None else "—缺数据"), *_t_mainflow(ff_today, amount)),
        ("主力资金(5日)", "", *_t_mainflow5(ff5)),
        ("量价", f"量比{_fmt(rt.get('vol_ratio'))}", *_t_volprice(rt.get("chg_pct"), rt.get("vol_ratio"))),
        ("均线排列", f"MA20 {_fmt(tech.get('ma20'))}", *_t_ma(tech, rt.get("price"))),
        ("MACD", "", *_t_macd(tech.get("macd"))),
        ("RSI14", _fmt(tech.get("rsi14"), 0), *_t_rsi(tech)),
        ("换手率", f"{_fmt(rt.get('turnover'))}%", *_t_turnover(rt.get("turnover"))),
        ("BOLL位置", "", *_t_boll(tech)),
    ]
    if lhb_today:
        t = _t_lhb(lhb)
        if t: rows.append(("龙虎榜", f"{(lhb.get('net_amt') or 0)/1e8:+.2f}亿", *t))
    total = sum(r[3] for r in rows)
    if total >= 3:    bias = "偏多"
    elif total >= 1:  bias = "中性偏多"
    elif total > -1:  bias = "中性/震荡"
    elif total > -3:  bias = "中性偏空"
    else:             bias = "偏空"
    return rows, round(total, 2), bias
def _fmt_price(p): return "—" if p is None else f"{p:.2f}"


# ---------- output policy (pure helpers; no network) ----------
# Profiles change how much confirmation/risk room is shown to the user.  They do
# not turn an unvalidated score into a trading instruction.
PROFILES = {
    "conservative": {
        "confirmed_closes": 2,
        "risk_fraction": 0.50,
        "min_signal_score": 3.0,
        "label": "保守",
        "risk_budget": "较低单标的风险暴露；由用户账户风险预算配置",
        "above_ma20": "仍需日线收盘确认，并检查日/周方向与止损距离后再考虑。",
        "below_ma20": "新开仓以观察为主；等日线收回 MA20 且确认后再评估。",
        "breakout": "要求收盘突破、量能确认；不追封板。",
    },
    "balanced": {
        "confirmed_closes": 1,
        "risk_fraction": 0.75,
        "min_signal_score": 1.0,
        "label": "均衡",
        "risk_budget": "中等单标的风险暴露；由用户账户风险预算配置",
        "above_ma20": "可把回踩或突破列入候选，先确认触发与可承受止损。",
        "below_ma20": "只把反弹列为观察/小试仓候选；需收盘确认，失效即按止损处理。",
        "breakout": "要求收盘站稳并有量能确认；不把盘中触碰当作突破。",
    },
    "active": {
        "confirmed_closes": 1,
        "risk_fraction": 1.00,
        "min_signal_score": 0.25,
        "label": "积极",
        "risk_budget": "较高风险容忍度下的单标的风险暴露；由用户账户风险预算配置",
        "above_ma20": "可更早跟踪候选情景，但仍以明确触发和止损为前提。",
        "below_ma20": "反弹只能视为高风险的小仓候选；不得忽略 MA20、T+1 和止损。",
        "breakout": "可跟踪盘中突破，但应等待可验证的量能/收盘确认，避免追涨停。",
    },
}


def profile_config(profile):
    """Return a copy so callers cannot mutate global profile settings."""
    if profile not in PROFILES:
        raise ValueError(f"unknown profile: {profile}")
    return {"name": profile, **PROFILES[profile]}


def summarize_mtf(mtf):
    """Summarize timeframe availability before assigning a confidence label.

    `dir=None` means data/indicator history is unavailable; it is deliberately
    different from `dir=0` (a usable but neutral timeframe).  Any missing
    timeframe prevents a high-confidence resonance and emits a NO_TRADE gate.
    """
    normalized = []
    for item in mtf:
        if isinstance(item, dict):
            normalized.append(item)
        else:
            label, direction, rsi_value = item[:3]
            normalized.append({"tf": label, "dir": direction, "rsi": rsi_value,
                               "raw_last_bar_closed": True})
    expected = [item["tf"] for item in normalized]
    available = [item["tf"] for item in normalized if item.get("dir") is not None]
    missing = [item["tf"] for item in normalized if item.get("dir") is None]
    unclosed = [item["tf"] for item in normalized if item.get("raw_last_bar_closed") is False]
    dirs = [item["dir"] for item in normalized if item.get("dir") is not None]
    score = sum(dirs)

    if missing:
        resonance = f"⚪数据不完整·不判定共振（缺{'/'.join(missing)}）"
        reasons = [f"多周期数据缺失：{'、'.join(missing)}；不生成进场结论"]
    elif dirs and all(direction > 0 for direction in dirs):
        resonance = "🟢多头共振（各周期同向；仅代表数据完整，不代表已验证胜率）"
        reasons = []
    elif dirs and all(direction < 0 for direction in dirs):
        resonance = "🔴空头共振（各周期同向；仅代表数据完整，不代表已验证胜率）"
        reasons = []
    elif score > 0:
        resonance = "偏多但未完全共振（存在分歧）"
        reasons = []
    elif score < 0:
        resonance = "偏空但未完全共振（存在分歧）"
        reasons = []
    else:
        resonance = "多周期分歧·区间/转折（低信心）"
        reasons = []

    if not missing and unclosed:
        resonance += f"；基于上一已收盘K（当前{'/'.join(unclosed)}仍在形成）"

    status = "NO_TRADE" if missing else ("CAUTION" if unclosed else "READY")

    return {
        "resonance": resonance,
        "data_quality": {
            "status": status,
            "status_label": "不可形成方向" if missing else "盘中降级" if unclosed else "完整",
            "expected_timeframes": expected,
            "available_timeframes": available,
            "missing_timeframes": missing,
            "unclosed_timeframes": unclosed,
            "core_missing": [f"{label}已收盘周期" for label in missing],
            "optional_missing": [f"{label}当前K未收盘；使用上一已收盘K" for label in unclosed],
            "trade_ready": not missing,
        },
        "no_trade": bool(missing),
        "no_trade_reasons": reasons,
    }
