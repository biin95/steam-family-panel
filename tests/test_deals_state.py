import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app import db, family_collect  # noqa: E402
import server  # noqa: E402

SEED_JSON = os.path.join(ROOT, "data", "steam_family_test.json")


class TestDealsStates(unittest.TestCase):
    """史低页空状态逻辑（服务端数据侧）。用 seed JSON 建干净临时库，不依赖线上库状态。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.dbp = os.path.join(self.tmp, "t.db")
        self.con = db.init_db(self.dbp)
        data = family_collect.load_captured_json(SEED_JSON)
        db.upsert_apps(self.con, data["library"]["apps"], "2026-01-01T00:00:00+08:00")

    def tearDown(self):
        self.con.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_empty_when_no_price_data(self):
        d = server.api_deals(self.con, {"mode": ["lowest"]})
        self.assertEqual(d["counts"]["discounted"], 0)
        self.assertEqual(d["counts"]["lowest"], 0)
        self.assertEqual(d["price_updated_at"], "")

    def test_lowest_and_discounted_counts(self):
        ids = [r["appid"] for r in self.con.execute(
            "SELECT appid FROM apps WHERE playable=1 ORDER BY appid LIMIT 3")]
        self.assertEqual(len(ids), 3)
        db.upsert_price_snapshot(self.con, [
            {"appid": ids[0], "current_price": 1000, "original_price": 2000,
             "discount_pct": 50, "lowest_price": 1000, "is_lowest": 1, "source": "itad"},
            {"appid": ids[1], "current_price": 1000, "original_price": 2000,
             "discount_pct": 50, "lowest_price": 800, "is_lowest": 0, "source": "itad"},
        ], "2026-01-01T00:00:00+08:00")
        db.set_meta(self.con, "price_updated_at", "2026-01-01T00:00:00+08:00")

        d = server.api_deals(self.con, {"mode": ["lowest"]})
        self.assertEqual(d["counts"]["discounted"], 2)
        self.assertEqual(d["counts"]["lowest"], 1)
        self.assertEqual(d["items"][0]["appid"], ids[0])

        dall = server.api_deals(self.con, {"mode": ["all"]})
        self.assertEqual(len(dall["items"]), 2)
        self.assertEqual(dall["counts"]["discounted"], 2)


if __name__ == "__main__":
    unittest.main()
