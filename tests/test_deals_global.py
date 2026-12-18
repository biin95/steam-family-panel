import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app import db, deals_global, scoring  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "deals_sample.html")


class TestDealsGlobalParse(unittest.TestCase):
    def test_parse_sample(self):
        with open(FIXTURE, encoding="utf-8") as f:
            html = f.read()
        rows = deals_global.parse_results_html(html)
        self.assertEqual(len(rows), 25)
        r = rows[0]
        self.assertEqual(r["appid"], 1426210)
        self.assertEqual(r["name"], "双人成行")
        self.assertEqual(r["discount_pct"], 80)
        self.assertEqual(r["total_positive_ratio"], 95.0)
        self.assertEqual(r["review_count"], 128838)
        self.assertEqual(r["review_label"], "好评如潮")

    def test_parse_no_review(self):
        ratio, recent, count, label = deals_global._parse_review("")
        self.assertIsNone(ratio)
        self.assertEqual(label, "")


class TestGlobalScoring(unittest.TestCase):
    def app(self, **kw):
        base = {"appid": 1, "name": "X", "is_lowest": -1, "total_positive_ratio": 95.0,
                "review_count": 100000, "discount_pct": 50, "in_family": False}
        base.update(kw)
        return base

    def test_lowest_beats(self):
        a = self.app(is_lowest=1, total_positive_ratio=70, discount_pct=10)
        b = self.app(is_lowest=-1, total_positive_ratio=99, discount_pct=90)
        self.assertGreater(scoring.score_global_deal(a), scoring.score_global_deal(b))

    def test_sort_by_rating(self):
        xs = [self.app(appid=1, total_positive_ratio=80), self.app(appid=2, total_positive_ratio=95)]
        got = scoring.sort_global_deals(xs, "rating")
        self.assertEqual(got[0]["appid"], 2)


class TestGlobalDealsDB(unittest.TestCase):
    def test_upsert_and_load(self):
        fd, p = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            con = db.init_db(p)
            rows = [{"appid": 10, "name": "CS", "capsule_image": "http://x",
                     "discount_pct": 80, "current_price": 1100, "original_price": 5500,
                     "total_positive_ratio": 95.0, "recent_positive_ratio": None,
                     "review_count": 128838, "review_label": "好评如潮",
                     "lowest_price": None, "is_lowest": -1, "source": "unknown"}]
            db.upsert_global_deals(con, rows, "2026-12-18T00:00:00+08:00")
            got = db.load_global_deals(con)
            self.assertEqual(len(got), 1)
            self.assertEqual(got[0]["name"], "CS")
            self.assertEqual(got[0]["discount_pct"], 80)
            con.close()
        finally:
            try:
                os.remove(p)
            except OSError:
                pass


if __name__ == "__main__":
    unittest.main()
