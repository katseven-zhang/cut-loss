"""
新浪财经 7x24 快讯抓取。

只依赖新浪财经的 zhibo feed 接口（公开 JSON，无需鉴权，已验证稳定）。
失败时返回 errors 字段，调用方负责降级。
"""

import json
import urllib.request
import urllib.error
from typing import List, Dict, Optional

SINA_FEED_URL = (
    "https://zhibo.sina.com.cn/api/zhibo/feed"
    "?page={page}&page_size={size}&zhibo_id=152&tag_id=0"
)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
REFERER = "https://finance.sina.com.cn/"


def _fetch_page(page: int, size: int, timeout: int = 10) -> dict:
    """抓单页。返回 (data_dict, error_str)。"""
    url = SINA_FEED_URL.format(page=page, size=size)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": REFERER})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
        return json.loads(body), None
    except urllib.error.HTTPError as e:
        return {}, f"HTTP {e.code}"
    except urllib.error.URLError as e:
        return {}, f"URL {e.reason}"
    except json.JSONDecodeError as e:
        return {}, f"JSON {e}"
    except Exception as e:
        return {}, f"{type(e).__name__}: {e}"


def _parse_item(item: dict) -> Optional[Dict]:
    """把新浪原始 item 转成我们需要的精简结构。"""
    text = (item.get("rich_text") or "").strip()
    if not text:
        return None
    # ext 里的关联股票
    related = []
    ext_raw = item.get("ext") or ""
    if ext_raw:
        try:
            ext = json.loads(ext_raw)
            for s in (ext.get("stocks") or []):
                key = (s.get("key") or "").strip()
                sym = (s.get("symbol") or "").strip()
                market = (s.get("market") or "").strip()
                if key:
                    related.append({"name": key, "symbol": sym, "market": market})
        except json.JSONDecodeError:
            pass
    # 标签
    tags = []
    for t in (item.get("tag") or []):
        if isinstance(t, dict):
            name = (t.get("name") or "").strip()
            if name:
                tags.append(name)
    return {
        "id": item.get("id"),
        "time": (item.get("create_time") or "")[:19],  # "YYYY-MM-DD HH:MM:SS"
        "text": text,
        "related_stocks": related,
        "tags": tags,
        "url": item.get("docurl") or "",
    }


def fetch_sina_feed(total: int = 200, page_size: int = 50) -> Dict:
    """
    抓新浪 7x24 快讯 total 条（默认 200，约覆盖过去 12-24 小时）。

    返回：
      - items: List[Dict]，按时间倒序
      - total: 实际抓到的条数
      - errors: List[str]
      - source: 标识
    """
    if total <= 0:
        return {"items": [], "total": 0, "errors": [], "source": "sina-7x24"}

    errors = []
    items: List[Dict] = []
    page = 1
    max_page = (total + page_size - 1) // page_size + 2  # 预留冗余

    while len(items) < total and page <= max_page:
        d, err = _fetch_page(page, page_size)
        if err:
            errors.append(f"page{page}: {err}")
            page += 1
            continue
        lst = (((d or {}).get("result") or {}).get("data") or {}).get("feed", {}).get("list") or []
        if not lst:
            break
        for raw in lst:
            parsed = _parse_item(raw)
            if parsed:
                items.append(parsed)
        page += 1

    return {
        "items": items[:total],
        "total": len(items),
        "errors": errors,
        "source": "sina-7x24",
    }


if __name__ == "__main__":
    import sys
    result = fetch_sina_feed(50)
    print(f"抓到 {result['total']} 条，错误 {len(result['errors'])}")
    for it in result["items"][:10]:
        stocks = ",".join(s["name"] for s in it["related_stocks"]) if it["related_stocks"] else "-"
        print(f"[{it['time']}] [{stocks}] {it['text'][:60]}")
