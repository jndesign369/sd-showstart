import gzip
import json
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

import build_site as site


class StaticDirectory(unittest.TestCase):
    def test_public_build(self):
        snapshot = json.loads(site.ar.SHOWS.read_text())
        today = date.fromisoformat(snapshot["generated_at"][:10])
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            site.build(out, today)
            home = (out / "index.html").read_text()
            expected = sum(s["date"] >= today.isoformat() for s in snapshot["shows"])
            self.assertEqual(home.count("<tr data-date="), expected)
            self.assertNotIn('fetch("shows.json"', home)
            self.assertEqual(gzip.decompress((out / "archive/search.bin").read_bytes()),
                             (out / "archive/search.json").read_bytes())
            urls = [el.text for el in ET.parse(out / "sitemap.xml").iterfind(".//{*}loc")]
            self.assertEqual(len(urls), len(set(urls)))
            self.assertNotIn(site.BASE + "manage.html", urls)
            for file in out.rglob("*.html"):
                if file.name == "manage.html":
                    continue
                html = file.read_text()
                for href in re.findall(r'href="([^"#]+)', html):
                    if ":" not in href:
                        self.assertTrue((file.parent / href).is_file(), (file, href))
                for script in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html):
                    event = json.loads(script)
                    self.assertEqual(event["url"], site.BASE + file.relative_to(out).as_posix())
                    self.assertIn(event["url"], urls)
                    self.assertTrue(event["location"]["name"])
            for path in re.findall(r'href="(shows/[^"]+)"', home):
                self.assertIn('"MusicEvent"', (out / path).read_text())

    def test_escaped_schema_and_unique_paths(self):
        event = site.schema(dict(venue="A", city="B", date="2026-12-27",
                                 performers=["</script>"], path="shows/test.html"))
        self.assertEqual(event.count("</script>"), 1)
        self.assertEqual(len(set(site.paths("artists", {"x": "AB", "y": "AB!"}).values())), 2)
