"""刷新总控：家庭库 → 成员 → 我的时长 → 价格/史低 → 元数据/好评率。"""
import datetime
import json
import os
import time

from . import db, deals_global, family_collect, pricing, steam_api


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


# 刷新进度（供 /api/refresh/status 读取）: stage / detail / done / total
_PROGRESS = {"stage": "", "detail": "", "done": 0, "total": 0}


def get_progress():
    return dict(_PROGRESS)


def _set_progress(**kw):
    for k in ("stage", "detail", "done", "total"):
        if k in kw:
            _PROGRESS[k] = kw[k]


def load_config(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# ------------------------------------------------------------------ family
def refresh_family(con, cfg):
    """拉家庭组 + 共享库（playwright 同源 或 已捕获 seed 文件），写库。"""
    steamid = str(cfg.get("steamid", ""))
    data = None
    mode = cfg.get("collector", "seed")

    if mode == "playwright":
        prof = (cfg.get("playwright") or {}).get("profile_dir", "data/browser_profile")
        headless = (cfg.get("playwright") or {}).get("headless", False)
        try:
            data = family_collect.collect_with_playwright(steamid, prof, headless=headless)
            db.set_meta(con, "steam_login", "1")
        except family_collect.LoginRequired:
            db.set_meta(con, "steam_login", "0")
            raise RuntimeError("not_logged_in: Steam 登录已失效，请点「登录 Steam」")
    elif mode == "auto":
        # 有登录态就用 Playwright 拉实时家庭库；未登录/失败就退回 seed 快照
        prof = (cfg.get("playwright") or {}).get("profile_dir", "data/browser_profile")
        headless = (cfg.get("playwright") or {}).get("headless", False)
        try:
            data = family_collect.collect_with_playwright(steamid, prof, headless=headless,
                                                          login_wait=False)
            if data:
                db.set_meta(con, "steam_login", "1")
        except Exception:
            data = None
            db.set_meta(con, "steam_login", "0")
        if not data:
            seed = cfg.get("seed_file")
            if seed and os.path.exists(seed):
                data = family_collect.load_captured_json(seed)
    else:
        seed = cfg.get("seed_file")
        if seed and os.path.exists(seed):
            data = family_collect.load_captured_json(seed)

    if not data or not data.get("family_group"):
        raise RuntimeError("没有可用的家庭库数据源（collector=seed 需要 seed_file；或配置 playwright）")

    ts = now_iso()
    fg = data["family_group"]
    lib = data.get("library") or {"apps": []}
    db.upsert_family(con, fg, ts)
    db.upsert_apps(con, lib.get("apps", []), ts)

    # 成员昵称/头像（Steam Web API key）
    api_key = cfg.get("steam_api_key", "")
    members = db.load_members(con)
    if api_key and members:
        prof = {}
        try:
            prof = steam_api.fetch_player_summaries([m["steamid"] for m in members], api_key)
        except Exception:
            prof = {}
        if not prof:
            fb = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "data", "members_profile.json")
            if os.path.exists(fb):
                try:
                    with open(fb, "r", encoding="utf-8") as f:
                        prof = json.load(f)
                except Exception:
                    prof = {}
        for sid, p in (prof or {}).items():
            db.upsert_member_profile(con, sid, p.get("personaname", ""), p.get("avatar", ""))

        # 我自己拥有的游戏的时长（判断「我未玩过」）
        try:
            og = steam_api.fetch_owned_games(steamid, api_key)
            if og:
                db.upsert_my_playtime(con, og)
        except Exception:
            pass

    db.set_meta(con, "family_fetched_at", ts)
    return {
        "family_groupid": fg.get("family_groupid"),
        "members": len((fg.get("family_group") or {}).get("members", [])),
        "apps": len(lib.get("apps", [])),
        "playable": sum(1 for a in lib.get("apps", [])
                        if int(a.get("app_type", 1)) == 1 and int(a.get("exclude_reason", 0)) == 0),
    }


# ------------------------------------------------------------------ browser 通道
def _browser_net(cfg):
    """打开 store 同源 BrowserNet（api_mode=browser 时使用）。"""
    from .browser_net import BrowserNet
    pw = cfg.get("playwright") or {}
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bp = pw.get("browsers_path") or os.path.join(root, "data", "ms-playwright")
    return BrowserNet(pw.get("profile_dir", "data/browser_profile"),
                      headless=pw.get("headless", False),
                      browsers_path=bp)


# ------------------------------------------------------------------ prices
def refresh_prices(con, cfg):
    """拉全部 playable 游戏的 price_overview，并判史低。"""
    apps = db.load_apps(con, playable_only=True)
    ids = [a["appid"] for a in apps]
    lang = cfg.get("lang", "schinese")
    _set_progress(stage="价格", detail="拉取 price_overview", done=0, total=len(ids))
    if cfg.get("api_mode") == "browser":
        from .browser_net import browser_price_overview
        with _browser_net(cfg) as bn:
            po = browser_price_overview(bn, ids, lang=lang)
    else:
        po = steam_api.fetch_price_overview(
            ids, lang=lang,
            progress=lambda d, t: _set_progress(done=d, total=t),
        )

    if not po:
        _set_progress(stage="价格", detail="未取到价格，已保留旧数据", done=len(ids), total=len(ids))
        # 一条价格都没取到：不要覆盖旧快照 / 不要把 price_updated_at 顶成“刚更新”
        return {"quoted": 0, "discounted": 0, "lowest": 0,
                "note": "price_overview 未取到（网络或接口问题），已保留旧数据"}

    _set_progress(stage="价格", detail="判定史低", done=len(ids), total=len(ids))

    itad_cfg = cfg.get("price_sources") or {}
    itad = pricing.ItadSource(itad_cfg.get("itad_api_key", ""))
    chain = pricing.FallbackLowest([itad] if itad.enabled else [])

    ts = now_iso()
    rows = []
    discounted = 0
    lowest_cnt = 0
    for a in apps:
        appid = int(a["appid"])
        p = po.get(appid)
        if p:
            cur = p.get("current_price")
            orig = p.get("original_price")
            disc = int(p.get("discount_pct") or 0)
        else:
            cur = orig = None
            disc = 0
        if disc > 0:
            discounted += 1

        lowest_price = None
        source = ""
        if disc > 0:
            r = chain.get_lowest(appid)
            if not r:
                r = pricing.local_history_lowest(con, appid)
            if r:
                lowest_price = r.get("lowest_price")
                source = r.get("source", "")
            is_lowest = pricing.judge_lowest(cur, lowest_price)
        else:
            is_lowest = 0

        if is_lowest == 1:
            lowest_cnt += 1
        rows.append({
            "appid": appid,
            "current_price": cur,
            "original_price": orig,
            "discount_pct": disc,
            "lowest_price": lowest_price,
            "is_lowest": is_lowest,
            "source": source,
        })

    db.upsert_price_snapshot(con, rows, ts)
    db.set_meta(con, "price_updated_at", ts)
    db.set_meta(con, "price_lowest_count", lowest_cnt)
    return {"quoted": len(po), "discounted": discounted, "lowest": lowest_cnt}


# ------------------------------------------------------------------ metadata
def refresh_metadata(con, cfg, limit=None):
    """拉 store_meta（分类/标签/发行日/开发商/Metacritic/推荐数）+ 好评率。"""
    apps = db.load_apps(con, playable_only=True)
    ids = [a["appid"] for a in apps]
    if limit:
        ids = ids[:int(limit)]
    # 元数据带 TTL（7 天）：只刷「缺失 / 过期」的，避免每次刷新都跑几百个 appdetails
    if not cfg.get("force_meta"):
        have = {r[0]: r[1] for r in con.execute("SELECT appid, updated_at FROM store_meta")}
        now_dt = datetime.datetime.now().astimezone()

        def _stale(at):
            try:
                return (now_dt - datetime.datetime.fromisoformat(at)).days >= 7
            except Exception:
                return True

        ids = [i for i in ids if (i not in have) or _stale(have.get(i) or "")]
        if not ids:
            return {"meta": 0, "reviews": 0, "note": "store_meta 已是最新（7 天 TTL 内），跳过"}

    lang = cfg.get("lang", "schinese")

    if cfg.get("api_mode") == "browser":
        from .browser_net import browser_store_meta
        with _browser_net(cfg) as bn:
            _set_progress(stage="元数据", detail="(浏览器) 拉取 store_meta", done=0, total=len(ids))
            meta_rows = browser_store_meta(bn, ids, lang=lang)
            ts = now_iso()
            db.upsert_store_meta(con, meta_rows, ts)
            # appdetails 返回 success:false 的（下架/地区不可用）也记一个占位，避免每次刷新重试 253 个
            got = {r["appid"] for r in meta_rows}
            stubs = [{"appid": i} for i in ids if int(i) not in got]
            if stubs:
                db.upsert_store_meta(con, stubs, ts)
            # 注：appreviews 在浏览器里也返回 HTML（非 JSON），好评率暂不抓；
            #   评分先降级用 recommendations_total / metacritic（都来自 store_meta）。
            return {"meta": len(meta_rows), "reviews": 0,
                    "note": "browser 模式不抓好评率（appreviews 返回 HTML），评分暂用评测数/MC"}

    _set_progress(stage="元数据", detail="拉取 store_meta", done=0, total=len(ids))
    meta_rows = steam_api.fetch_store_meta(ids, lang=lang)
    ts = now_iso()
    db.upsert_store_meta(con, meta_rows, ts)

    if not meta_rows:
        # store 不可达：别再对 525 个 appreviews 逐条超时
        return {"meta": 0, "reviews": 0, "note": "store_meta 为空（store 不可达），已跳过好评率"}

    rev_rows = []
    fails = 0
    _set_progress(stage="元数据", detail="拉取好评率", done=0, total=len(ids))
    for n, i in enumerate(ids):
        r = steam_api.fetch_reviews(i)
        if r:
            rev_rows.append(r)
            fails = 0
        else:
            fails += 1
        if n % 5 == 0:
            _set_progress(done=n + 1, total=len(ids))
        if fails >= 3:
            break
        time.sleep(0.3)
    if rev_rows:
        db.upsert_reviews(con, rev_rows, ts)

    return {"meta": len(meta_rows), "reviews": len(rev_rows)}


# ------------------------------------------------------------------ global deals
def refresh_global_deals(con, cfg):
    """全站打折/史低：Steam specials 搜索接口（browser 通道）分页拉取。

    返回的每条含: appid/name/capsule_image/discount_pct/current_price/original_price/
    total_positive_ratio/recent_positive_ratio/review_count/review_label
    """
    max_pages = int(cfg.get("global_deals_pages", 20) or 20)
    page_size = int(cfg.get("global_deals_page_size", 100) or 100)
    lang = cfg.get("lang", "schinese")
    _set_progress(stage="全站史低", detail="拉取 specials 搜索页", done=0, total=max_pages)

    with _browser_net(cfg) as bn:
        def _prog(pages, mp, got, total):
            _set_progress(done=pages, total=mp)

        res = deals_global.collect(bn.fetch_json, max_pages=max_pages, page_size=page_size,
                                   lang=lang, progress=_prog)

    rows = res.get("rows", [])
    ts = now_iso()
    for r in rows:
        r.setdefault("is_lowest", 0)
        r.setdefault("lowest_price", None)
        r.setdefault("source", "unknown")

    # 接入 ITAD：批量查询历史最低，标 is_lowest / lowest_price
    itad = pricing.ItadSource((cfg.get("price_sources") or {}).get("itad_api_key", ""))
    if itad.enabled and rows:
        try:
            _set_progress(stage="全站史低", detail="ITAD 查询历史最低", done=0, total=len(rows))
            candidates = [r["appid"] for r in rows if (r.get("discount_pct") or 0) > 0]
            idmap = {}
            for i in range(0, len(candidates), 200):
                try:
                    idmap.update(itad.lookup_game_ids(candidates[i:i + 200]))
                except Exception:
                    pass
            gids = [g for g in idmap.values() if g]
            lows = {}
            for i in range(0, len(gids), 200):
                try:
                    lows.update(itad.history_low(gids[i:i + 200]))
                except Exception:
                    pass
            for r in rows:
                g = idmap.get("app/%d" % int(r["appid"]))
                if g and g in lows:
                    r["lowest_price"] = lows[g]
                    r["is_lowest"] = pricing.judge_lowest(r.get("current_price"), lows[g])
                    r["source"] = "itad"
        except Exception as e:  # noqa
            _set_progress(stage="全站史低", detail="ITAD 查询失败: %s" % str(e)[:80])

    con.execute("DELETE FROM global_deals")   # 清掉上一轮残留（价格会变）
    con.commit()
    db.upsert_global_deals(con, rows, ts)
    db.set_meta(con, "global_deals_updated_at", ts)
    db.set_meta(con, "global_deals_total", res.get("total_count", 0))
    db.set_meta(con, "global_deals_pages", res.get("pages", 0))
    return {"rows": len(rows), "total": res.get("total_count"), "pages": res.get("pages")}


# ------------------------------------------------------------------ family reviews
def refresh_family_reviews(con, cfg, limit=None):
    """补家庭库缺的 Steam 好评率：Playwright 打开商店 app 页解析 data-tooltip-html。"""
    from .browser_net import browser_app_page_review

    apps = db.load_apps(con, playable_only=True)
    have = set()
    for r in con.execute("SELECT appid FROM reviews WHERE total_positive_ratio IS NOT NULL"):
        have.add(int(r[0]))
    for r in con.execute("SELECT appid FROM global_deals WHERE total_positive_ratio IS NOT NULL"):
        have.add(int(r[0]))
    ids = [int(a["appid"]) for a in apps if int(a["appid"]) not in have]
    if limit:
        ids = ids[:int(limit)]

    _set_progress(stage="家庭库评分", detail="抓商店 app 页好评率", done=0, total=len(ids))
    rows = []
    if ids:
        with _browser_net(cfg) as bn:
            for i, aid in enumerate(ids):
                try:
                    r = browser_app_page_review(bn, aid)
                except Exception:
                    r = None
                if r:
                    rows.append(r)
                if i % 5 == 0:
                    _set_progress(done=i + 1, total=len(ids))
    ts = now_iso()
    if rows:
        db.upsert_review_ratios(con, rows, ts)
    db.set_meta(con, "family_reviews_updated_at", ts)
    return {"requested": len(ids), "ok": len(rows)}


# ------------------------------------------------------------------ entry
def run_refresh(con, cfg, scope="all"):
    """scope: all | family | prices | meta"""
    started = now_iso()
    ok = True
    msg = []
    _set_progress(stage="开始", detail=scope, done=0, total=0)
    try:
        if scope in ("all", "family"):
            r = refresh_family(con, cfg)
            msg.append("family: %s" % json.dumps(r, ensure_ascii=False))
        if scope in ("all", "prices"):
            r = refresh_prices(con, cfg)
            msg.append("prices: %s" % json.dumps(r))
        if scope in ("all", "meta"):
            r = refresh_metadata(con, cfg, limit=(cfg.get("meta_limit") or None))
            msg.append("meta: %s" % json.dumps(r))
        if scope in ("all", "deals_global"):
            r = refresh_global_deals(con, cfg)
            msg.append("deals_global: %s" % json.dumps(r))
        if scope == "family_reviews":
            r = refresh_family_reviews(con, cfg)
            msg.append("family_reviews: %s" % json.dumps(r))
        db.set_meta(con, "last_refresh_at", now_iso())
        db.set_meta(con, "last_refresh_scope", scope)
    except Exception as e:  # noqa
        ok = False
        msg.append("ERROR: %r" % e)
    finally:
        ended = now_iso()
        db.log_refresh(con, started, ended, scope, ok, " | ".join(msg))
        db.set_meta(con, "last_refresh_ok", "1" if ok else "0")
    _set_progress(stage="完成", detail=("成功" if ok else "失败"), done=0, total=0)
    return {"ok": ok, "message": " | ".join(msg), "scope": scope}
