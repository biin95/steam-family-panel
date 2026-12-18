"""本地网页面板的后端（纯标准库 ThreadingHTTPServer，无第三方依赖）。"""
import json
import os
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app import db, scoring, refresh, steam_session

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"

CONFIG_PATH = ROOT / "config.json"


def load_cfg():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


CFG = load_cfg()
DB_PATH = str(ROOT / CFG.get("db_path", "data/library.db"))

_STATE_LOCK = threading.Lock()
STATE = {"busy": False, "scope": None, "started_at": None, "last_result": None}


def _connect():
    return db.connect(DB_PATH)


# ------------------------------------------------------------------ helpers
def _fmt_app(a):
    """把一行 DB 记录整理成前端用的对象。"""
    return {
        "appid": a["appid"],
        "name": a.get("name") or "",
        "playable": a.get("playable"),
        "app_type": a.get("app_type"),
        "exclude_reason": a.get("exclude_reason"),
        "owners": a.get("owner_steamids") or [],
        "owner_count": len(a.get("owner_steamids") or []),
        "rt_playtime": a.get("rt_playtime") or 0,
        "rt_time_acquired": a.get("rt_time_acquired") or 0,
        "rt_last_played": a.get("rt_last_played") or 0,
        "playtime_forever": a.get("playtime_forever"),
        "genres": a.get("genres") or [],
        "categories": a.get("categories") or [],
        "header_image": a.get("header_image") or "",
        "capsule_filename": a.get("capsule_filename") or "",
        "img_icon_hash": a.get("img_icon_hash") or "",
        "cover_url": (a.get("header_image")
                      or ("https://cdn.steamstatic.com/steam/apps/%s/header.jpg" % a["appid"])),
        "release_date": a.get("release_date") or "",
        "developers": a.get("developers") or "",
        "publishers": a.get("publishers") or "",
        "metacritic": a.get("metacritic"),
        "recommendations_total": a.get("recommendations_total"),
        "total_positive": a.get("total_positive"),
        "total_negative": a.get("total_negative"),
        "review_score": a.get("review_score"),
        "review_score_desc": a.get("review_score_desc") or "",
        "total_positive_ratio": a.get("total_positive_ratio"),
        "recent_positive_ratio": a.get("recent_positive_ratio"),
        "review_count": a.get("review_count"),
        "review_label": a.get("review_label") or "",
        "current_price": a.get("current_price"),
        "original_price": a.get("original_price"),
        "discount_pct": a.get("discount_pct") or 0,
        "lowest_price": a.get("lowest_price"),
        "is_lowest": a.get("is_lowest"),
        "price_source": a.get("price_source") or "",
    }


def _all_apps(con):
    """家庭库可玩 apps + 用 global_deals 的 Steam 好评率补足评分（家庭库 ∩ 全站折扣）。"""
    gd = {int(r["appid"]): dict(r) for r in con.execute(
        "SELECT appid,total_positive_ratio,recent_positive_ratio,review_count,review_label FROM global_deals")}
    out = []
    for a in db.load_apps(con, playable_only=True):
        d = _fmt_app(a)
        g = gd.get(int(a["appid"]))
        if g and d.get("total_positive_ratio") is None:
            d["total_positive_ratio"] = g.get("total_positive_ratio")
            d["recent_positive_ratio"] = g.get("recent_positive_ratio")
            d["review_count"] = g.get("review_count")
            d["review_label"] = g.get("review_label") or ""
        out.append(d)
    return out


# ------------------------------------------------------------------ API impl
def api_global_deals(con, qs):
    """全站打折/史低（global_deals 表），与家庭库解耦；in_family 仅作可选过滤。"""
    rows = db.load_global_deals(con)
    fam = {int(a["appid"]) for a in db.load_apps(con, playable_only=True)}
    for r in rows:
        r["in_family"] = int(r["appid"]) in fam

    fetched = len(rows)
    lowest = sum(1 for r in rows if r.get("is_lowest") == 1)
    in_family = sum(1 for r in rows if r.get("in_family"))

    q = (qs.get("q") or [""])[0].strip().lower()
    if q:
        rows = [r for r in rows if q in (r.get("name") or "").lower()]
    if (qs.get("only_lowest") or ["0"])[0] == "1":
        rows = [r for r in rows if r.get("is_lowest") == 1]
    fm = (qs.get("family_mode") or [""])[0].strip().lower()
    if fm == "yes" or (fm == "" and (qs.get("only_family") or ["0"])[0] == "1"):
        rows = [r for r in rows if r.get("in_family")]
    elif fm == "no":
        rows = [r for r in rows if not r.get("in_family")]
    try:
        min_ratio = float(qs.get("min_ratio", ["0"])[0] or 0)
    except Exception:
        min_ratio = 0
    if min_ratio > 0:
        rows = [r for r in rows if (r.get("total_positive_ratio") or 0) >= min_ratio]
    try:
        min_disc = int(qs.get("discount_min", ["0"])[0] or 0)
    except Exception:
        min_disc = 0
    if min_disc > 0:
        rows = [r for r in rows if (r.get("discount_pct") or 0) >= min_disc]

    sort = (qs.get("sort") or ["score"])[0]
    rows = scoring.sort_global_deals(rows, sort)
    for r in rows:
        r["score"] = scoring.score_global_deal(r)

    limit = int(qs.get("limit", ["300"])[0])
    return {
        "items": rows[:limit],
        "count": len(rows),
        "counts": {"fetched": fetched, "lowest": lowest, "in_family": in_family,
                   "not_in_family": fetched - in_family},
        "total_global": int(db.get_meta(con, "global_deals_total", "0") or 0),
        "updated_at": db.get_meta(con, "global_deals_updated_at", ""),
        "pages": int(db.get_meta(con, "global_deals_pages", "0") or 0),
    }


def api_status(con):
    fam = db.load_family(con) or {}
    members = db.load_members(con)
    apps = db.load_apps(con, playable_only=True)
    discounted = sum(1 for a in apps if (a.get("discount_pct") or 0) > 0)
    lowest = sum(1 for a in apps if a.get("is_lowest") == 1)
    return {
        "steamid": CFG.get("steamid"),
        "family": {"family_groupid": fam.get("family_groupid"),
                   "name": fam.get("name", ""),
                   "free_spots": fam.get("free_spots", 0),
                   "fetched_at": fam.get("fetched_at", ""),
                   "members": members},
        "counts": {"playable": len(apps), "discounted": discounted, "lowest": lowest},
        "global_deals": {
            "fetched": con.execute("SELECT COUNT(*) AS c FROM global_deals").fetchone()["c"],
            "updated_at": db.get_meta(con, "global_deals_updated_at", ""),
            "total_global": int(db.get_meta(con, "global_deals_total", "0") or 0),
        },
        "meta": {
            "family_fetched_at": db.get_meta(con, "family_fetched_at", ""),
            "price_updated_at": db.get_meta(con, "price_updated_at", ""),
            "last_refresh_at": db.get_meta(con, "last_refresh_at", ""),
            "last_refresh_ok": db.get_meta(con, "last_refresh_ok", ""),
        },
        "steam_login": {
            "status": db.get_meta(con, "steam_login", "unknown"),
            "checked_at": db.get_meta(con, "steam_login_checked_at", ""),
            "collector": CFG.get("collector", "seed"),
        },
        "refresh": dict(STATE, progress=refresh.get_progress()),
    }


def api_recommend(con, qs):
    apps = _all_apps(con)
    q = (qs.get("q") or [""])[0].strip().lower()
    genre = (qs.get("genre") or [""])[0]
    only_unplayed = (qs.get("unplayed") or ["0"])[0] == "1"

    if q:
        apps = [a for a in apps if q in (a["name"] or "").lower()]
    if genre:
        apps = [a for a in apps if genre in (a["genres"] or [])]
    if only_unplayed:
        apps = [a for a in apps if a.get("playtime_forever") == 0]

    apps = scoring.sort_recommend(apps)
    out = []
    for a in apps[: int(qs.get("limit", ["500"])[0])]:
        a = dict(a)
        a["score"] = scoring.score_recommend(a)
        out.append(a)

    genres = sorted({g for a in _all_apps(con) for g in (a.get("genres") or [])})
    return {"items": out, "count": len(apps), "genres": genres}


def api_deals(con, qs):
    apps = _all_apps(con)
    discounted = [a for a in apps if (a.get("discount_pct") or 0) > 0]
    lowest = [a for a in discounted if a.get("is_lowest") == 1]

    mode = (qs.get("mode") or ["lowest"])[0]
    items = lowest if mode == "lowest" else discounted
    items = scoring.sort_deals(items)
    for a in items:
        a["score"] = scoring.score_deal(a)

    price_source_ready = any((a.get("is_lowest") == 1) for a in apps)
    return {
        "mode": mode,
        "items": items[: int(qs.get("limit", ["500"])[0])],
        "counts": {"discounted": len(discounted), "lowest": len(lowest)},
        "price_source_ready": price_source_ready,
        "price_updated_at": db.get_meta(con, "price_updated_at", ""),
    }


def api_games(con, qs):
    apps = _all_apps(con)
    q = (qs.get("q") or [""])[0].strip().lower()
    if q:
        apps = [a for a in apps if q in (a["name"] or "").lower()]
    return {"items": apps, "count": len(apps)}


def api_random(con, qs):
    apps = _all_apps(con)
    seed = qs.get("seed", [None])[0]
    seed = int(seed) if seed not in (None, "") else None
    item = scoring.pick_random(apps, seed)
    if item:
        item = dict(item)
        item["score"] = scoring.score_recommend(item)
    return {"item": item}


def _do_refresh_thread(scope):
    con = None
    try:
        con = _connect()
        res = refresh.run_refresh(con, CFG, scope=scope)
        with _STATE_LOCK:
            STATE["last_result"] = res
    except Exception as e:  # noqa
        with _STATE_LOCK:
            STATE["last_result"] = {"ok": False, "message": repr(e), "scope": scope}
    finally:
        if con is not None:
            con.close()
        with _STATE_LOCK:
            STATE["busy"] = False
            STATE["ended_at"] = time.strftime("%Y-%m-%d %H:%M:%S")


def start_refresh(scope):
    with _STATE_LOCK:
        if STATE["busy"]:
            return {"started": False, "reason": "busy", "state": dict(STATE)}
        STATE.update({"busy": True, "scope": scope,
                      "started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "last_result": None})
    t = threading.Thread(target=_do_refresh_thread, args=(scope,), daemon=True)
    t.start()
    return {"started": True, "scope": scope}


def api_diag():
    """3 秒网络自检：store / webapi / cdn 三个目标是否可达。"""
    import urllib.request as _u
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) steam-family-panel/1.0"
    targets = {
        "store": "https://store.steampowered.com/api/appdetails?appids=10&filters=price_overview&l=schinese",
        "webapi": ("https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v2/?key=%s&steamids=%s"
                   % (CFG.get("steam_api_key", ""), CFG.get("steamid", ""))),
        "cdn": "https://cdn.steamstatic.com/steam/apps/10/header.jpg",
    }
    out = {}
    for k, u in targets.items():
        t0 = time.time()
        try:
            req = _u.Request(u, headers={"User-Agent": ua})
            with _u.urlopen(req, timeout=5) as r:
                r.read(64)
                code = getattr(r, "status", 200)
            out[k] = {"ok": True, "status": code, "ms": int((time.time() - t0) * 1000)}
        except Exception as e:  # noqa
            out[k] = {"ok": False, "error": repr(e)[:200], "ms": int((time.time() - t0) * 1000)}
    return {"targets": out,
            "hint": "store 不通时用 collector=playwright 的浏览器通道（同源 fetch）或配置代理"}


# ------------------------------------------------------------------ HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "SteamFamilyPanel/1.0"

    def log_message(self, fmt, *args):  # quieter
        pass

    # --- helpers
    def _send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path):
        if not path.exists():
            self.send_error(404)
            return
        data = path.read_bytes()
        ext = path.suffix.lower()
        ct = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
              ".css": "text/css; charset=utf-8", ".png": "image/png", ".json": "application/json"}.get(ext, "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        path = url.path
        qs = urllib.parse.parse_qs(url.query)

        try:
            if path == "/" or path == "/index.html":
                return self._send_file(STATIC / "index.html")
            if path == "/app.js":
                return self._send_file(STATIC / "app.js")
            if path == "/style.css":
                return self._send_file(STATIC / "style.css")

            if path.startswith("/api/"):
                con = _connect()
                try:
                    if path == "/api/status":
                        return self._send_json(api_status(con))
                    if path == "/api/recommend":
                        return self._send_json(api_recommend(con, qs))
                    if path == "/api/deals":
                        return self._send_json(api_deals(con, qs))
                    if path == "/api/global_deals":
                        return self._send_json(api_global_deals(con, qs))
                    if path == "/api/games":
                        return self._send_json(api_games(con, qs))
                    if path == "/api/random":
                        return self._send_json(api_random(con, qs))
                    if path == "/api/refresh/status":
                        st = dict(STATE)
                        st["progress"] = refresh.get_progress()
                        return self._send_json(st)
                    if path == "/api/diag":
                        return self._send_json(api_diag())
                    if path == "/api/steam_session":
                        check = (qs.get("check") or ["0"])[0] == "1"
                        r = steam_session.check_login(CFG) if check else None
                        return self._send_json({
                            "logged_in": db.get_meta(con, "steam_login", "unknown"),
                            "checked_at": db.get_meta(con, "steam_login_checked_at", ""),
                            "state": steam_session.get_state(),
                            "check": r,
                        })
                    if path == "/api/steam_login/status":
                        return self._send_json(steam_session.get_state())
                    if path == "/api/refresh_log":
                        rows = con.execute("SELECT * FROM refresh_log ORDER BY id DESC LIMIT 20").fetchall()
                        return self._send_json({"items": [dict(r) for r in rows]})
                    if path == "/api/export":
                        kind = (qs.get("type") or ["recommend"])[0]
                        exp = _all_apps(con)
                        if kind == "deals":
                            exp = [a for a in exp if (a.get("discount_pct") or 0) > 0]
                            exp = scoring.sort_deals(exp)
                            for a in exp:
                                a["score"] = scoring.score_deal(a)
                        else:
                            exp = scoring.sort_recommend(exp)
                            for a in exp:
                                a["score"] = scoring.score_recommend(a)
                        return self._send_json({"type": kind, "count": len(exp), "items": exp})
                    return self._send_json({"error": "not found"}, 404)
                finally:
                    con.close()

            self.send_error(404)
        except Exception as e:  # noqa
            try:
                self._send_json({"error": repr(e)}, 500)
            except Exception:
                pass

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            body = {}

        if url.path == "/api/refresh":
            scope = body.get("scope", "all")
            return self._send_json(start_refresh(scope))
        if url.path == "/api/steam_login":
            return self._send_json(steam_session.start_login(CFG))

        self._send_json({"error": "not found"}, 404)


def serve(host=None, port=None):
    host = host or CFG.get("host", "127.0.0.1")
    port = int(port or CFG.get("port", 8000))
    httpd = ThreadingHTTPServer((host, port), Handler)
    print("[server] http://%s:%d" % (host, port))
    return httpd
