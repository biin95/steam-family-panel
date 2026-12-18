"""Steam 公开 HTTP 接口（Store API / Steam Web API）访问，纯标准库 urllib。"""
import json
import time
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
STORE = "https://store.steampowered.com"
WEBAPI = "https://api.steampowered.com"


def http_json(url, timeout=8, tries=1, sleep=0.8):
    """GET 一个返回 JSON 的 URL；失败返回 None（不抛）。默认快速失败。"""
    last = None
    for i in range(max(1, tries)):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                try:
                    return json.loads(raw.decode("utf-8", "replace"))
                except Exception:
                    return None
        except Exception as e:  # noqa
            last = e
            if i + 1 < max(1, tries):
                time.sleep(sleep)
    return None


# ------------------------------------------------------- price_overview
def fetch_price_overview(appids, lang="schinese", batch=40, pause=0.5,
                         budget_seconds=90, max_fail=2, progress=None):
    """批量拉 price_overview（appdetails 支持逗号分隔多 appid）。

    返回 {appid: {currency, current_price, original_price, discount_pct, ...}}（单位：分）
    - budget_seconds: 整个阶段的墙钟预算，超时即停（避免"刷新一直没反应"）
    - max_fail: 连续失败几次直接放弃（网络不通时快速返回）
    - progress: 可选回调 progress(done, total)
    """
    out = {}
    ids = [int(x) for x in appids]
    t0 = time.time()
    fails = 0
    for i in range(0, len(ids), batch):
        if time.time() - t0 > budget_seconds:
            break
        chunk = ids[i:i + batch]
        url = (STORE + "/api/appdetails?appids=" + ",".join(map(str, chunk))
               + "&filters=price_overview&l=" + lang)
        d = http_json(url, timeout=8, tries=1)
        if d is None:
            fails += 1
            if fails >= max_fail:
                break
            continue
        fails = 0
        if isinstance(d, dict):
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
        if progress:
            try:
                progress(min(i + batch, len(ids)), len(ids))
            except Exception:
                pass
        time.sleep(pause)
    return out


# ------------------------------------------------------- store metadata
def fetch_store_meta(appids, lang="schinese", batch=8, pause=0.5,
                     budget_seconds=60, max_fail=2):
    """批量拉 appdetails 的 genres/categories/header_image/release_date/...（无 filter，响应较大）。"""
    out = []
    ids = [int(x) for x in appids]
    t0 = time.time()
    fails = 0
    for i in range(0, len(ids), batch):
        if time.time() - t0 > budget_seconds:
            break
        chunk = ids[i:i + batch]
        url = STORE + "/api/appdetails?appids=" + ",".join(map(str, chunk)) + "&l=" + lang
        d = http_json(url, timeout=10, tries=1)
        if d is None:
            fails += 1
            if fails >= max_fail:
                break
            continue
        fails = 0
        if isinstance(d, dict):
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
        time.sleep(pause)
    return out


# ------------------------------------------------------- reviews
def fetch_reviews(appid, lang="all"):
    """Steam 官方 appreviews 接口（可能被 302 拦，失败返回 None）。"""
    url = (STORE + "/appreviews/" + str(appid)
           + "?json=1&filter=all&language=" + lang + "&purchase_type=all&num_per_page=1")
    d = http_json(url, timeout=20, tries=1)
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


# ------------------------------------------------------- Steam Web API（key）
def fetch_player_summaries(steamids, api_key):
    ids = ",".join(map(str, steamids))
    url = (WEBAPI + "/ISteamUser/GetPlayerSummaries/v2/?key=" + api_key
           + "&steamids=" + ids)
    d = http_json(url, timeout=20)
    out = {}
    if isinstance(d, dict):
        for p in ((d.get("response") or {}).get("players") or []):
            out[str(p.get("steamid"))] = {
                "personaname": p.get("personaname", ""),
                "avatar": p.get("avatarfull") or p.get("avatarmedium") or "",
            }
    return out


def fetch_owned_games(steamid, api_key):
    """这个账号自己拥有的游戏的时长（用于「我未玩过」判断）。"""
    url = (WEBAPI + "/IPlayerService/GetOwnedGames/v1/?key=" + api_key
           + "&steamid=" + str(steamid)
           + "&include_appinfo=0&include_played_free_games=1")
    d = http_json(url, timeout=30)
    out = []
    if isinstance(d, dict):
        for g in ((d.get("response") or {}).get("games") or []):
            out.append({
                "appid": g.get("appid"),
                "playtime_forever": g.get("playtime_forever", 0),
                "playtime_2weeks": g.get("playtime_2weeks", 0),
            })
    return out
