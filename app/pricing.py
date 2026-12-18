"""史低判定 + 第三方历史最低价适配器 + 降级链。"""
import json
import urllib.parse
import urllib.request

from . import steam_api

# 史低判定容差（避免浮点/货币换算误差）
LOWEST_TOLERANCE = 1.001
ITAD_BASE = "https://api.isthereanydeal.com"
STEAM_SHOP_ID = 61


def judge_lowest(current_price, lowest_price):
    """返回 1 史低 / 0 非史低 / -1 未知（无数据）。价格单位均为「分」。"""
    if current_price is None or lowest_price is None:
        return -1
    try:
        cur = int(current_price)
        low = int(lowest_price)
    except (TypeError, ValueError):
        return -1
    if cur <= 0:
        return 0          # 免费 / 无价格不判史低
    if low <= 0:
        return -1
    return 1 if cur <= low * LOWEST_TOLERANCE else 0


def _amount_to_cents(price):
    """ITAD 价格对象 → 分。"""
    if not isinstance(price, dict):
        return None
    amount = price.get("amount")
    if amount is None:
        amount = price.get("amountInt")
        if amount is None:
            return None
        try:
            return int(round(float(amount)))
        except (TypeError, ValueError):
            return None
    try:
        return int(round(float(amount) * 100))
    except (TypeError, ValueError):
        return None


class ItadSource:
    """IsThereAnyDeal 历史最低价（免费 API key）。

    ITAD API v2.x:
      POST /lookup/id/shop/61/v1         body: ["app/<appid>", ...]  → 映射到 ITAD game id
      POST /games/historylow/v1          body: [<game_id>, ...]       → 每条带 low.price
    """

    def __init__(self, api_key):
        self.api_key = api_key

    @property
    def enabled(self):
        return bool(self.api_key)

    def _post_json(self, path, payload, params=None):
        q = {"key": self.api_key}
        if params:
            q.update(params)
        url = ITAD_BASE + path + "?" + urllib.parse.urlencode(q)
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), method="POST",
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": "steam-family-panel/1.0",
            })
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))

    def lookup_game_ids(self, appids):
        """Steam appid 列表 → {shop_id('app/xxx'): itad_game_id}。"""
        ids = ["app/%d" % int(a) for a in appids]
        data = self._post_json("/lookup/id/shop/%d/v1" % STEAM_SHOP_ID, ids)
        out = {}
        if isinstance(data, list):
            for sid, item in zip(ids, data):
                if isinstance(item, dict) and item.get("id"):
                    out[sid] = item["id"]
        elif isinstance(data, dict):
            for sid, val in data.items():
                if isinstance(val, str) and val:
                    out[sid] = val
                elif isinstance(val, dict) and val.get("id"):
                    out[sid] = val["id"]
        return out

    def history_low(self, game_ids):
        """ITAD game id 列表 → {game_id: lowest_price_cents}。"""
        data = self._post_json("/games/historylow/v1", game_ids, {"country": "CN"})
        out = {}
        items = data if isinstance(data, list) else (data.get("data") if isinstance(data, dict) else [])
        for item in (items or []):
            if not isinstance(item, dict):
                continue
            gid = item.get("id")
            low = item.get("low") or item.get("historyLow") or item
            if isinstance(low, dict):
                cents = _amount_to_cents(low.get("price"))
                if cents is not None:
                    out[gid] = cents
        return out

    def get_lowest(self, appid):
        """单游戏历史最低（分）→ {lowest_price, source}。"""
        if not self.enabled:
            return None
        try:
            m = self.lookup_game_ids([int(appid)])
            gid = m.get("app/%d" % int(appid))
            if not gid:
                return None
            lows = self.history_low([gid])
            cents = lows.get(gid)
            if cents is None:
                return None
            return {"lowest_price": cents, "source": "itad"}
        except Exception:
            return None


class FallbackLowest:
    """按顺序尝试价格源；全失败返回 None。"""

    def __init__(self, sources=None):
        self.sources = sources or []

    def get_lowest(self, appid):
        for s in self.sources:
            try:
                r = s.get_lowest(appid)
                if r and r.get("lowest_price") is not None:
                    return r
            except Exception:
                continue
        return None


def local_history_lowest(con, appid):
    """自建价格快照的「观察期最低」（只统计今天之前的数据，避免把今天当历史）。"""
    row = con.execute(
        "SELECT MIN(price) AS lo, COUNT(*) AS n FROM price_history WHERE appid=? AND date < date('now','localtime')",
        (int(appid),),
    ).fetchone()
    if row and row["lo"] is not None and (row["n"] or 0) >= 1:
        return {"lowest_price": int(row["lo"]), "source": "local_history"}
    return None
