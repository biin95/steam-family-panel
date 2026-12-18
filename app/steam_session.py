"""Steam 登录态检测 + 登录入口（Playwright 持久 profile）。

- check_login(cfg) → 用 BrowserNet 打开 store 页，看 document.cookie 里有没有 steamLoginSecure
- start_login(cfg) → 后台线程打开 store 登录页，用户登录后自动检测 cookie 并结束
"""
import datetime
import os
import threading
import time

from . import db

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_LOGIN = {"busy": False, "logged_in": None, "message": "",
          "started_at": None, "finished_at": None}
_LOCK = threading.Lock()


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _bnet(cfg):
    from .refresh import _browser_net
    return _browser_net(cfg)


def _meta_set(cfg, key, val):
    try:
        con = db.connect(os.path.join(ROOT, cfg.get("db_path", "data/library.db")))
        db.set_meta(con, key, val)
        con.close()
    except Exception:
        pass


def get_state():
    return dict(_LOGIN)


def check_login(cfg):
    """快速检测登录态：打开 store 主页看 cookie（steamLoginSecure 是 HttpOnly，必须读 context.cookies()）。"""
    try:
        with _bnet(cfg) as bn:
            cookies = bn.page.context.cookies()
            ok = any(c.get("name") == "steamLoginSecure" for c in cookies)
        _meta_set(cfg, "steam_login", "1" if ok else "0")
        _meta_set(cfg, "steam_login_checked_at", _now())
        return {"logged_in": ok, "checked_at": _now()}
    except Exception as e:  # noqa
        return {"logged_in": None, "error": repr(e)[:200], "checked_at": _now()}


def start_login(cfg):
    with _LOCK:
        if _LOGIN.get("busy"):
            return {"started": False, "state": dict(_LOGIN)}
        _LOGIN.update({"busy": True, "logged_in": None,
                       "message": "等待在浏览器里登录 Steam…",
                       "started_at": _now(), "finished_at": None})
    t = threading.Thread(target=_login_worker, args=(cfg,), daemon=True)
    t.start()
    return {"started": True, "state": dict(_LOGIN)}


def _login_worker(cfg):
    ok = None
    msg = ""
    try:
        with _bnet(cfg) as bn:
            bn.page.goto("https://store.steampowered.com/login/",
                         wait_until="domcontentloaded", timeout=60000)
            for _ in range(300):          # 最多等 5 分钟
                try:
                    if bn.page.is_closed():
                        msg = "登录窗口已关闭，请重新点「登录 Steam」"
                        break
                    cookies = bn.page.context.cookies()
                    ok = any(c.get("name") == "steamLoginSecure" for c in cookies)
                except Exception:
                    # 用户手动关了窗口 / 浏览器崩溃 → 立刻结束，不要卡住 busy
                    msg = "登录窗口已关闭，请重新点「登录 Steam」"
                    ok = None
                    break
                if ok:
                    break
                time.sleep(1)
            if ok:
                msg = "登录成功"
            elif not msg:
                msg = "等待超时（5 分钟）未检测到 Steam 登录"
    except Exception as e:  # noqa
        msg = "登录流程失败: %r" % (e,)
    _meta_set(cfg, "steam_login", "1" if ok else ("0" if ok is False else "unknown"))
    _meta_set(cfg, "steam_login_checked_at", _now())
    with _LOCK:
        _LOGIN.update({"busy": False, "logged_in": ok, "message": msg,
                       "finished_at": _now()})
