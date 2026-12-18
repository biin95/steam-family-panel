import base64
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app import proto, scoring, pricing, family_collect  # noqa: E402

SEED = os.path.join(ROOT, "data", "steam_family_test.json")
HAS_SEED = os.path.exists(SEED)

# 测试用占位值（不要写真实 SteamID）
TEST_STEAMID = "76561190000000001"
TEST_GROUPID = 1234567


class TestProto(unittest.TestCase):
    @unittest.skipUnless(HAS_SEED, "local seed data not present (gitignored)")
    def test_decode_captured(self):
        data = family_collect.load_captured_json(SEED)
        fg = data["family_group"]
        self.assertTrue(fg["family_groupid"])
        self.assertEqual(len(fg["family_group"]["members"]), 6)

        lib = data["library"]
        self.assertIn(lib["owner_steamid"],
                      [m["steamid"] for m in fg["family_group"]["members"]])
        apps = lib["apps"]
        self.assertEqual(len(apps), 809)
        playable = [a for a in apps if a["app_type"] == 1 and a["exclude_reason"] == 0]
        self.assertEqual(len(playable), 525)
        self.assertEqual(apps[0]["name"], "Counter-Strike")
        self.assertEqual(apps[0].get("capsule_filename"), "library_600x900.jpg")

    def test_encode_family_group_request(self):
        b64 = proto.encode_get_family_group_for_user(TEST_STEAMID)
        raw = base64.b64decode(b64)
        fs = proto.parse_fields(raw)
        d = {f: v for f, w, v in fs}
        self.assertEqual(d[1], int(TEST_STEAMID))
        self.assertEqual(d[2], 1)

    def test_encode_shared_library_request(self):
        b64 = proto.encode_get_shared_library_apps(TEST_GROUPID, TEST_STEAMID)
        raw = base64.b64decode(b64)
        fs = proto.parse_fields(raw)
        got = {(f, w) for f, w, v in fs}
        self.assertIn((1, 1), got)   # fixed64 family_groupid
        self.assertIn((8, 1), got)   # fixed64 steamid


class TestLowest(unittest.TestCase):
    def test_judge(self):
        self.assertEqual(pricing.judge_lowest(700, 700), 1)
        self.assertEqual(pricing.judge_lowest(700, 900), 1)   # 700 < 900，是新的史低
        self.assertEqual(pricing.judge_lowest(700, 800), 1)   # 700 <= 800*1.001
        self.assertEqual(pricing.judge_lowest(700, 600), 0)
        self.assertEqual(pricing.judge_lowest(None, 700), -1)
        self.assertEqual(pricing.judge_lowest(700, None), -1)
        self.assertEqual(pricing.judge_lowest(0, 100), 0)


class TestScoring(unittest.TestCase):
    def app(self, **kw):
        base = {"name": "X", "owner_steamids": ["1"], "playtime_forever": None,
                "total_positive": 900, "total_negative": 100, "metacritic": None,
                "rt_playtime": 0, "discount_pct": 0, "is_lowest": 0}
        base.update(kw)
        return base

    def test_review_ratio(self):
        self.assertAlmostEqual(scoring.review_ratio(self.app()), 0.9)
        self.assertIsNone(scoring.review_ratio(self.app(total_positive=0, total_negative=0)))

    def test_unplayed_bonus(self):
        a = self.app(playtime_forever=0)
        b = self.app(playtime_forever=100)
        self.assertGreater(scoring.score_recommend(a), scoring.score_recommend(b))

    def test_lowest_bonus(self):
        low = self.app(is_lowest=1, discount_pct=50)
        no = self.app(is_lowest=0, discount_pct=50)
        self.assertGreater(scoring.score_deal(low), scoring.score_deal(no))

    def test_sort(self):
        items = [self.app(name="b", is_lowest=0), self.app(name="a", is_lowest=1)]
        self.assertEqual(scoring.sort_deals(items)[0]["name"], "a")


if __name__ == "__main__":
    unittest.main()
