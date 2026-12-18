"""Playwright 浏览器通道：在 store.steampowered.com 页面上下文里做同源 fetch。

用于绕过命令行直连 store.steampowered.com 超时（浏览器网络栈可被 UU 等浏览器加速接管）。
需要：pip install playwright && python -m playwright install chromium
"""
import html as _h
import json
import re

STORE = "https://store.steampowered.com"

_JS_FETCH = r"""
async (p) => {
  const r = await fetch(p, {credentials: 'include'});
  const t = await r.text();
  return {status: r.status, contentType: r.headers.get('content-type') || '', text: t, len: t.length};
}
"""


class BrowserNet:
    def __init__(self, profile_dir, headless=False, timeout_ms=60000, browsers_path=None):
        self.profile_dir = str(profile_dir)
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.browsers_path = browsers_path
        self._pw = None
        self._ctx = None
        self.page = None

    def __enter__(self):
        import os
        if self.browsers_path:
            os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(self.browsers_path))
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self._ctx = self._pw.chromium.launch_persistent_context(
            user_data_dir=self.profile_dir, headless=self.headless,
            viewport={"width": 1280, "height": 900})
        self.page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        self.page.goto(STORE + "/", wait_until="domcontentloaded", timeout=self.timeout_ms)
        return self

    def __exit__(self, *exc):
        try:
            if self._ctx is not None:
                self._ctx.close()
        finally:
            if self._pw is not None:
                self._pw.stop()

    def fetch_text(self, path):
        return self.page.evaluate(_JS_FETCH, path)

    def fetch_json(self, path):
        r = self.fetch_text(path)
        if not r or r.get("status") != 200:
            return None
        try:
            return json.loads(r.get("text") or "")
        except Exception:
            return None


# --------------------------------------------------- 与 steam_api 同构的解析
def _parse_price_overview(d):
    out = {}
    if not isinstance(d, dict):
        return out
    for k, v in d.items():
        if not isinstance(v, dict) or not v.get("success"):
            continue
        po = (v.get("data") or {}).get("price_overview")
        if po:
            out[int(k)] = {
                "currency": po.get("currency", ""),
                "current_price": po.get("final"),
                "original_price": po.get("initial"),
                "discount_pct": po.get("discount_percent", 0),
                "initial_formatted": po.get("initial_formatted", ""),
                "final_formatted": po.get("final_formatted", ""),
            }
    return out


def _parse_store_meta(d):
    out = []
    if not isinstance(d, dict):
        return out
    for k, v in d.items():
        if not isinstance(v, dict) or not v.get("success"):
            continue
        data = v.get("data") or {}
        if not data:
            continue
        out.append({
            "appid": int(k),
            "genres": [g.get("description", "") for g in (data.get("genres") or [])],
            "categories": [c.get("description", "") for c in (data.get("categories") or [])],
            "header_image": data.get("header_image", ""),
            "release_date": (data.get("release_date") or {}).get("date", ""),
            "developers": ", ".join(data.get("developers") or []),
            "publishers": ", ".join(data.get("publishers") or []),
            "metacritic": (data.get("metacritic") or {}).get("score"),
            "recommendations_total": (data.get("recommendations") or {}).get("total"),
        })
    return out


def browser_price_overview(bn, appids, lang="schinese", batch=40):
    out = {}
    ids = [int(x) for x in appids]
    for i in range(0, len(ids), batch):
        chunk = ids[i:i + batch]
        p = "/api/appdetails?appids=" + ",".join(map(str, chunk)) + "&filters=price_overview&l=" + lang
        out.update(_parse_price_overview(bn.fetch_json(p)))
    return out


def browser_store_meta(bn, appids, lang="schinese", batch=1):
    out = []
    ids = [int(x) for x in appids]
    for i in range(0, len(ids), batch):
        chunk = ids[i:i + batch]
        p = "/api/appdetails?appids=" + ",".join(map(str, chunk)) + "&l=" + lang
        out.extend(_parse_store_meta(bn.fetch_json(p)))
    return out


def browser_review(bn, appid):
    p = ("/appreviews/" + str(appid) +
         "?json=1&filter=all&language=all&purchase_type=all&num_per_page=1")
    d = bn.fetch_json(p)
    if not isinstance(d, dict):
        return None
    q = d.get("query_summary") or {}
    if not q:
        return None
    return {
        "appid": int(appid),
        "total_positive": q.get("total_positive", 0),
        "total_negative": q.get("total_negative", 0),
        "review_score": q.get("review_score", 0),
        "review_score_desc": q.get("review_score_desc", ""),
    }


def browser_app_page_review(bn, appid, lang="schinese"):
    """打开 Steam 商店 app 页，解析 data-tooltip-html 里的 Steam 好评率。

    页面里会给 2-3 条 tooltip：
      "您语言的 30,452 篇用户评测中有 98% 为好评。"  → 总好评率
      "过去 30 天内的 1,469 篇用户评测中有 97% 为好评。" → 近期
    返回 {appid,total_positive_ratio,recent_positive_ratio,review_count,review_label}
    """
    bn.page.goto(STORE + "/app/%s/?l=%s" % (appid, lang),
                 wait_until="domcontentloaded", timeout=bn.timeout_ms)
    html = bn.page.content()
    tips = [_h.unescape(t) for t in re.findall(r'data-tooltip-html="([^"]*)"', html)]
    all_ratio = None
    recent = None
    count = None
    for t in tips:
        if "篇用户评测" not in t:
            continue
        m = re.search(r'([\d,]+)\s*篇用户评测中有\s*(\d+)%\s*为好评', t)
        if not m:
            continue
        c = int(m.group(1).replace(",", ""))
        p = float(m.group(2))
        if "过去" in t:
            recent = p
        else:
            all_ratio = p
            count = c
    if all_ratio is None:
        return None
    label = ""
    mm = re.search(r'class="game_review_summary[^"]*"[^>]*>\s*([^<]{1,30}?)\s*<', html)
    if mm:
        label = mm.group(1).strip()
    return {
        "appid": int(appid),
        "total_positive_ratio": all_ratio,
        "recent_positive_ratio": recent,
        "review_count": count,
        "review_label": label,
    }
