#!/usr/bin/env python3
"""一键启动：python run.py [--port 8000] [--no-browser]

首次运行会自动用 data/steam_family_test.json 初始化家庭库（collector=seed）。
如果配置 collector=playwright，则会用 Playwright 在 store 页面同源拉取最新的家庭库。
"""
import argparse
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import db, refresh  # noqa: E402
import server  # noqa: E402


def _is_port_open(host, port, timeout=0.5):
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        return s.connect_ex((host, int(port))) == 0
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser(description="Steam 家庭库推荐面板")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--init-only", action="store_true", help="只初始化数据不启服务")
    args = ap.parse_args()

    cfg = server.CFG
    host = cfg.get("host", "127.0.0.1")
    port = int(args.port or cfg.get("port", 8000))
    url = "http://%s:%d" % (host, port)

    # 已有服务在跑 → 只打开浏览器（避免重复启动端口冲突）
    if _is_port_open(host, port):
        print("[run] 已有服务在 %s，直接打开浏览器" % url)
        if not args.no_browser:
            webbrowser.open(url)
        return

    db_path = str(ROOT / cfg.get("db_path", "data/library.db"))
    con = db.init_db(db_path)
    try:
        n = con.execute("SELECT COUNT(*) AS c FROM apps").fetchone()["c"]
        if n == 0:
            print("[init] 数据库为空 → 用 seed 导入家庭库 ...")
            print(refresh.run_refresh(con, cfg, scope="family"))
    finally:
        con.close()

    if args.init_only:
        return

    cfg["port"] = port
    httpd = server.serve()
    print("[run] 打开 %s （Ctrl+C 退出）" % url)
    if not args.no_browser:
        threading.Thread(target=lambda: (time.sleep(0.6), webbrowser.open(url)), daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[run] 已退出")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
