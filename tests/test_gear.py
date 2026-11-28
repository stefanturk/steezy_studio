import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from unittest import mock
from studio import gear, gui

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Shipped(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(HERE, "gear.json")) as f:
            self.raw = json.load(f)

    def test_every_item_is_complete_and_in_a_known_bucket(self):
        ids = {b["id"] for b in self.raw["buckets"]}
        for i in self.raw["items"]:
            for k in ("name", "what", "price", "url"):
                self.assertTrue(i.get(k), "%s: no %s" % (i.get("name"), k))
            self.assertIn(i["bucket"], ids, i["name"])

    def test_links_are_short_https_without_tracking(self):
        for i in self.raw["items"]:
            urls = [i["url"]] + ([i["see_also"]["url"]] if "see_also" in i else [])
            for u in urls:
                self.assertTrue(u.startswith("https://"), u)
                self.assertLess(len(u), 220, u)
                for junk in ("ref=", "tag=", "gclid", "pd_rd", "qid="):
                    self.assertNotIn(junk, u)

    def test_every_bucket_has_an_item_and_all_load(self):
        got = gear.load_gear()
        self.assertEqual(len(got["items"]), len(self.raw["items"]))
        self.assertEqual({b["id"] for b in got["buckets"]}, {b["id"] for b in self.raw["buckets"]})


class Loading(unittest.TestCase):
    def write(self, obj):
        p = os.path.join(tempfile.mkdtemp(), "g.json")
        with open(p, "w") as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj))
        return p

    def test_missing_or_broken_file_is_empty_not_an_error(self):
        empty = {"buckets": [], "items": []}
        self.assertEqual(gear.load_gear("/nonexistent/g.json"), empty)
        self.assertEqual(gear.load_gear(self.write("{not json")), empty)
        self.assertEqual(gear.load_gear(self.write({"buckets": 3})), empty)

    def test_bad_items_and_empty_buckets_are_dropped(self):
        good = {"name": "A", "what": "w", "price": "~$1", "url": "https://x.test/a", "bucket": "b1"}
        got = gear.load_gear(self.write({
            "buckets": [{"id": "b1", "title": "One"}, {"id": "b2", "title": "Empty"}],
            "items": [good, dict(good, url="http://x.test/a"), dict(good, name=""), dict(good, bucket="zzz"), "junk"]}))
        self.assertEqual([i["name"] for i in got["items"]], ["A"])
        self.assertEqual([b["id"] for b in got["buckets"]], ["b1"])

    def test_open_link_only_opens_https(self):
        with mock.patch("webbrowser.open", return_value=True) as w:
            self.assertFalse(gear.open_link("file:///etc/passwd")["ok"])
            self.assertFalse(gear.open_link("javascript:alert(1)")["ok"])
            w.assert_not_called()
            self.assertTrue(gear.open_link("https://x.test/a")["ok"])
            w.assert_called_once_with("https://x.test/a")

    def test_page_can_call_gear(self):
        self.assertIn("gear_list", gui.PAGE_FUNCTIONS)
        self.assertIn("open_link", gui.PAGE_FUNCTIONS)
        self.assertTrue(gui.Api().gear_list()["items"])


if __name__ == "__main__":
    unittest.main()
