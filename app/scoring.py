"""推荐打分 / 史低排序 / 随机抽（全部可解释的加权公式）。"""


def review_ratio(app):
    # 优先用 Steam 好评率（0-100），其次 total_positive/total_negative
    r = app.get("total_positive_ratio")
    if r is not None:
        try:
            return float(r) / 100.0
        except Exception:
            pass
    pos = app.get("total_positive") or 0
    neg = app.get("total_negative") or 0
    if pos + neg <= 0:
        return None
    return pos / float(pos + neg)


def review_confidence(app):
    if app.get("review_count") is not None:
        try:
            return 1.0 if int(app.get("review_count") or 0) >= 500 else 0.5
        except Exception:
            pass
    total = (app.get("total_positive") or 0) + (app.get("total_negative") or 0)
    return 1.0 if total >= 500 else 0.5


def _review_points(app, weight):
    r = review_ratio(app)
    if r is None:
        return 0.0
    return weight * r * review_confidence(app)


def _owner_count(app):
    return len(app.get("owner_steamids") or [])


def _never_played(app):
    """我是否没玩过：my_playtime 存在且为 0 才算明确「未玩过」。"""
    pt = app.get("playtime_forever")
    return pt is not None and int(pt) == 0


def score_recommend(app):
    """游戏推荐页打分（见开发计划 6.1）。"""
    s = 0.0
    if _never_played(app):
        s += 4.0
    s += _review_points(app, 3.0)
    if _owner_count(app) > 1:
        s += 2.0                       # 家人背书（多人共享）
    if (app.get("rt_playtime") or 0) > 0:
        s += 0.5                       # 家里有人玩过
    return round(s, 3)


def score_deal(app):
    """史低好价页打分（见开发计划 6.2）。"""
    s = 0.0
    if app.get("is_lowest") == 1:
        s += 5.0
    s += _review_points(app, 4.0)
    s += 2.0 * ((app.get("discount_pct") or 0) / 100.0)
    if _never_played(app):
        s += 2.0
    if _owner_count(app) > 1:
        s += 1.0
    return round(s, 3)


def sort_recommend(apps):
    return sorted(apps, key=lambda a: (-score_recommend(a), a.get("name", "")))


def sort_deals(apps):
    return sorted(apps, key=lambda a: (-score_deal(a), a.get("name", "")))


def pick_random(apps, seed=None):
    import random
    if not apps:
        return None
    rng = random.Random(seed) if seed is not None else random.Random()
    return rng.choice(apps)


# ---------------------------------------------------------- 全站史低页（global_deals）
def _global_ratio_points(a, weight=40.0):
    r = a.get("total_positive_ratio")
    if r is None:
        return 0.0
    cnt = a.get("review_count") or 0
    conf = 1.0 if cnt >= 500 else 0.5
    return weight * (float(r) / 100.0) * conf


def score_global_deal(a):
    """全站史低页打分：史低 >> Steam 好评率 > 折扣幅度。"""
    s = 0.0
    if a.get("is_lowest") == 1:
        s += 100.0
    s += _global_ratio_points(a, 40.0)
    s += 20.0 * ((a.get("discount_pct") or 0) / 100.0)
    if a.get("in_family"):
        s += 5.0
    return round(s, 3)


def sort_global_deals(apps, by="score"):
    def _ratio(a):
        r = a.get("total_positive_ratio")
        return -1 if r is None else float(r)

    if by == "rating":
        return sorted(apps, key=lambda a: (-_ratio(a), -(a.get("review_count") or 0)))
    if by == "discount":
        return sorted(apps, key=lambda a: (-(a.get("discount_pct") or 0), -_ratio(a)))
    return sorted(apps, key=lambda a: (-score_global_deal(a), -(a.get("review_count") or 0)))
