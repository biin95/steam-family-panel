"""全站打折/史低采集：解析 Steam 官方 specials 搜索结果 HTML。

数据来源:
  https://store.steampowered.com/search/results/?specials=1&json=1
  results_html 里每条 search_result_row 自带:
    appid / 名称 / 封面 / 折扣% / 现价 / 好评率(总+近期) / 评测数 / 评级文案
"""
import html as _html
import re

_ROW_RE = re.compile(r'<a\b[^>]*?class="[^"]*search_result_row[^"]*"[^>]*>.*?</a>', re.S)
_APPID = re.compile(r'data-ds-appid="(\d+)"')
_TITLE = re.compile(r'<span class="title">(.*?)</span>', re.S)
_IMG = re.compile(r'<div class="search_capsule"><img src="([^"]+)"')
_DISC = re.compile(r'data-discount="(\d+)"')
_PRICE = re.compile(r'data-price-final="(\d+)"')
_TOOL = re.compile(r'data-tooltip-html="([^"]*)"')

# 中文 tooltip: "此游戏的 128,838 篇用户评测中有 95% 为好评。"
_ALL_RE = re.compile(r'([\d,]+)\s*篇用户评测中有\s*(\d+)%\s*为好评')
# "过去 30 天内的 1,468 篇用户评测中有 97% 为好评"
_RECENT_RE = re.compile(r'过去\s*30\s*天.*?([\d,]+)\s*篇用户评测中有\s*(\d+)%\s*为好评')
# 英文兜底: "128,838 user reviews ... 95% ... positive"
_ALL_EN = re.compile(r'([\d,]+)\s*user reviews?.*?(\d+)%\s*(?:of (?:them|which) are )?positive', re.I)


def _to_int(s):
    try:
        return int(str(s).replace(",", "").strip())
    except Exception:
        return None


def _parse_review(tip):
    """→ (ratio, recent_ratio, count, label)"""
    if not tip:
        return None, None, None, ""
    t = _html.unescape(tip)
    label = t.split("<br>")[0].strip()
    m = _ALL_RE.search(t) or _ALL_EN.search(t)
    if not m:
        return None, None, None, label
    count = _to_int(m.group(1))
    ratio = float(m.group(2)) if m.group(2) else None
    r = _RECENT_RE.search(t)
    recent = float(r.group(2)) if r and r.group(2) else None
    return ratio, recent, count, label


def parse_results_html(results_html):
    rows = []
    for block in _ROW_RE.findall(results_html or ""):
        am = _APPID.search(block)
        if not am:
            continue
        appid = int(am.group(1))
        tm = _TITLE.search(block)
        im = _IMG.search(block)
        dm = _DISC.search(block)
        pm = _PRICE.search(block)
        tool = _TOOL.search(block)
        disc = int(dm.group(1)) if dm else 0
        cur = int(pm.group(1)) if pm else None
        orig = round(cur * 100.0 / (100 - disc)) if (cur is not None and 0 < disc < 100) else cur
        ratio, recent, count, label = _parse_review(tool.group(1) if tool else "")
        rows.append({
            "appid": appid,
            "name": _html.unescape(tm.group(1)).strip() if tm else "",
            "capsule_image": _html.unescape(im.group(1)) if im else "",
            "discount_pct": disc,
            "current_price": cur,
            "original_price": orig,
            "total_positive_ratio": ratio,
            "recent_positive_ratio": recent,
            "review_count": count,
            "review_label": label,
        })
    return rows


def collect(fetch_json, max_pages=20, page_size=100, lang="schinese", progress=None):
    """分页拉全站打折搜索（走 BrowserNet.fetch_json 之类）。"""
    rows = []
    total = 0
    pages = 0
    for p in range(max_pages):
        start = p * page_size
        path = ("/search/results/?query&start=%d&count=%d&sort_by=_ASC&specials=1"
                "&infinite=1&json=1&l=%s" % (start, page_size, lang))
        d = fetch_json(path)
        if not isinstance(d, dict) or not d.get("success"):
            break
        total = d.get("total_count") or total
        page_rows = parse_results_html(d.get("results_html", ""))
        if not page_rows:
            break
        rows.extend(page_rows)
        pages += 1
        if progress:
            try:
                progress(pages, max_pages, len(rows), total)
            except Exception:
                pass
        if start + page_size >= total:
            break

    byid = {}
    for r in rows:
        byid[r["appid"]] = r
    return {"rows": list(byid.values()), "total_count": total, "pages": pages}
