"""Offline tests for hand-entered shows and band links."""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import manual

TODAY = date(2026, 12, 20)


def data():
    return {"shows": [{"id": "casbah:2027-01-02:a", "date": "2027-01-02", "venue": "Casbah",
                       "city": "San Diego", "performers": ["Band A"],
                       "artists": [{"name": "Band A", "official_url": "https://a.example/",
                                    "listen_url": "https://a.bandcamp.com/track/x",
                                    "listen_service": "Bandcamp", "listen_title": "x"}]}]}


class ManualTests(unittest.TestCase):
    def test_adds_show_with_links_and_venue_url(self):
        d = data()
        added = manual.apply(d, {"shows": [{"date": "2027-01-07", "venue": "Music Box",
            "city": "San Diego", "bands": [{"name": "Band Argument",
            "listen_url": "https://open.spotify.com/artist/x"}, {"name": "Blair Gun"}]}]}, TODAY)
        self.assertEqual(added, 1)
        s = d["shows"][1]
        self.assertEqual(s["performers"], ["Band Argument", "Blair Gun"])
        self.assertEqual(s["artists"][0]["listen_service"], "Spotify")
        self.assertEqual(s["venue_url"], "https://www.musicboxsd.com/")
        self.assertTrue(s["manual"])

    def test_idempotent_and_skips_past_and_duplicates(self):
        d = data()
        m = {"shows": [{"date": "2027-01-07", "venue": "Music Box", "bands": [{"name": "X"}]},
                       {"date": "2026-12-01", "venue": "Music Box", "bands": [{"name": "Old"}]},
                       {"date": "2027-01-02", "venue": " casbah ", "bands": [{"name": "Dup"}]}]}
        manual.apply(d, m, TODAY)
        manual.apply(d, m, TODAY)
        self.assertEqual([s["performers"][0] for s in d["shows"]], ["Dup", "X"])
        self.assertEqual([s["id"] for s in d["manual_replaced"]], ["casbah:2027-01-02:a"])
        manual.apply(d, {"shows": []}, TODAY)  # removing your entry restores theirs
        self.assertEqual([s["performers"][0] for s in d["shows"]], ["Band A"])
        self.assertEqual(d["manual_replaced"], [])

    def test_artist_overrides_replace_and_clear(self):
        d = data()
        manual.apply(d, {"artists": {"band a": {"official_url": "",
                         "listen_url": "https://soundcloud.com/a"}}}, TODAY)
        a = d["shows"][0]["artists"][0]
        self.assertNotIn("official_url", a)
        self.assertEqual(a["listen_url"], "https://soundcloud.com/a")
        self.assertEqual(a["listen_service"], "Soundcloud")
        self.assertNotIn("listen_title", a)

    def test_rejects_unsafe_urls(self):
        d = data()
        manual.apply(d, {"artists": {"Band A": {"official_url": "javascript:alert(1)"}}}, TODAY)
        self.assertNotIn("official_url", d["shows"][0]["artists"][0])


if __name__ == "__main__":
    unittest.main()
