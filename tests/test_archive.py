"""Offline tests for the permanent show catalog."""
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import archive


def show(id_, day, venue="Casbah", city="San Diego", performers=("Band A",), **extra):
    return {"id": id_, "date": day, "venue": venue, "city": city,
            "performers": list(performers), **extra}


class CatalogTests(unittest.TestCase):
    def test_merge_keeps_past_and_removed_shows(self):
        a = {"shows": {}}
        archive.merge(a, [show("a", "2026-12-01"), show("b", "2026-12-02")], "2026-11-30")
        added = archive.merge(a, [show("b", "2026-12-02"), show("c", "2026-12-03")], "2026-12-05")
        self.assertEqual(added, 1)
        self.assertEqual(set(a["shows"]), {"a", "b", "c"})
        self.assertEqual(a["shows"]["a"]["last_seen"], "2026-11-30")
        self.assertEqual(a["shows"]["b"]["first_seen"], "2026-11-30")
        self.assertEqual(a["shows"]["b"]["last_seen"], "2026-12-05")

    def test_latest_version_wins(self):
        a = {"shows": {}}
        archive.merge(a, [show("a", "2026-12-01")], "2026-11-01")
        archive.merge(a, [show("a", "2026-12-01", venue_url="https://x.test/")], "2026-11-02")
        self.assertEqual(a["shows"]["a"]["venue_url"], "https://x.test/")

    def test_ignores_old_multisource_records(self):
        a = {"shows": {}}
        archive.merge(a, [{"id": "q", "date": "2026-10-24", "venue": "Quartyard",
                           "title": "X"}], "2026-10-24")
        self.assertEqual(a["shows"], {})

    def test_weeks_start_monday(self):
        self.assertEqual(archive.monday(date(2026, 12, 6)), date(2026, 11, 30))  # Sunday
        self.assertEqual(archive.monday(date(2026, 12, 7)), date(2026, 12, 7))   # Monday

    def test_build_pages_links_search_and_escaping(self):
        a = {"shows": {}}
        archive.merge(a, [
            show("a", "2026-11-30", performers=("<b>Evil</b>",),
                 artists=[{"name": "<b>Evil</b>", "official_url": "javascript:alert(1)",
                           "listen_url": "https://x.bandcamp.com/track/t"}],
                 venue_url="https://casbah.test/"),
            show("b", "2026-12-02"),
            show("c", "2027-01-05", venue="Soda Bar"),
        ], "2026-11-01")
        with tempfile.TemporaryDirectory() as tmp:
            result = archive.build(a, tmp, today=date(2026, 12, 8))
            out = Path(tmp)
            self.assertEqual(result, {"shows": 3, "weeks": 2, "months": 3})
            week = (out / "w" / "2026-11-30.html").read_text()
            self.assertIn("Monday, November 30, 2026", week)
            self.assertIn("Wednesday, December 2, 2026", week)
            self.assertNotIn("<b>Evil</b>", week)
            self.assertNotIn("javascript:", week)
            self.assertIn('target="_blank" rel="noopener noreferrer"', week)
            self.assertIn("LISTEN UP!", week)
            # Week spanning two months is reachable from both month pages.
            self.assertIn("w/2026-11-30.html", (out / "2026-11.html").read_text())
            self.assertIn("w/2026-11-30.html", (out / "2026-12.html").read_text())
            index = (out / "index.html").read_text()
            self.assertIn("2027-01.html", index)
            rows = json.loads((out / "search.json").read_text())
            self.assertEqual(rows[0][0], "2027-01-05")  # newest first
            self.assertEqual(len(rows), 3)

    def test_removed_future_show_is_flagged(self):
        a = {"shows": {}}
        archive.merge(a, [show("a", "2026-12-20")], "2026-11-01")
        self.assertIn("no longer listed", archive.show_html(a["shows"]["a"], date(2026, 12, 8)))
        archive.merge(a, [show("a", "2026-12-20")], "2026-12-08")
        self.assertNotIn("no longer listed", archive.show_html(a["shows"]["a"], date(2026, 12, 8)))


if __name__ == "__main__":
    unittest.main()
