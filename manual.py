"""Apply hand-entered shows and band links from manual.json to shows.json.

manual.json is edited on the Manage page (manage.html) or by hand:

  {"shows":   [{"date": "2027-01-07", "venue": "Music Box", "city": "San Diego",
                "bands": [{"name": "Band Argument",
                           "official_url": "https://...", "listen_url": "https://..."}]}],
   "artists": {"Band Argument": {"official_url": "https://...", "listen_url": "https://..."}}}

Manual shows always win: if ConcertsSD lists the same venue on the same date,
its entry is dropped and recorded in shows.json "manual_replaced" so the
Manage page can list duplicates. Band links in "artists" override the automatic MusicBrainz,
Bandcamp, and Spotify links everywhere that band appears; an empty string
removes that link. Running this twice gives the same result.
"""
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

import collect

ROOT = Path(__file__).resolve().parent
MANUAL = ROOT / "manual.json"
SHOWS = ROOT / "shows.json"


def key(text):
    return " ".join(str(text or "").split()).casefold()


def safe_url(value):
    if not isinstance(value, str) or not value.strip() or re.search(r"\s", value.strip()):
        return None
    parsed = urlparse(value.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc or "@" in parsed.netloc:
        return None
    return value.strip()


def service(url):
    host = urlparse(url).netloc.lower()
    for name in ("bandcamp", "spotify", "soundcloud", "youtube", "apple"):
        if name in host:
            return {"apple": "Apple Music", "youtube": "YouTube"}.get(name, name.title())
    return "music player"


def set_links(artist, links):
    """Apply one band's manual links; '' clears, missing keeps automatic."""
    if "official_url" in links:
        url = safe_url(links["official_url"])
        if url:
            artist["official_url"] = url
        else:
            artist.pop("official_url", None)
    if "listen_url" in links:
        for k in ("listen_url", "listen_service", "listen_title"):
            artist.pop(k, None)
        url = safe_url(links["listen_url"])
        if url:
            artist["listen_url"] = url
            artist["listen_service"] = service(url)
    return artist


def apply(data, manual, today):
    shows = [s for s in data.get("shows", []) if not s.get("manual")]
    shows += data.get("manual_replaced", [])  # restore, then re-check below
    taken = set()
    added = []
    for entry in manual.get("shows", []):
        day, venue = entry.get("date", ""), (entry.get("venue") or "").strip()
        bands = [b for b in entry.get("bands", []) if (b.get("name") or "").strip()]
        if not (re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) and venue and bands):
            continue
        if day < today.isoformat() or (day, key(venue)) in taken:
            continue
        taken.add((day, key(venue)))
        artists = [set_links({"name": b["name"].strip()}, b) for b in bands]
        added.append({
            "id": f"{collect.slug(venue)}:{day}:{collect.slug(artists[0]['name'])}",
            "date": day, "venue": venue,
            "city": (entry.get("city") or "San Diego").strip(),
            "performers": [a["name"] for a in artists],
            "artists": artists, "manual": True,
        })
    replaced = [s for s in shows if (s["date"], key(s["venue"])) in taken]
    shows = [s for s in shows if (s["date"], key(s["venue"])) not in taken]
    data["manual_replaced"] = replaced
    collect.attach_venue_links(added, collect.load_json(ROOT / "venue_links.json", {}))
    shows.extend(added)

    overrides = {key(n): v for n, v in (manual.get("artists") or {}).items()}
    for show in shows:
        artists = show.get("artists") or [{"name": p} for p in show.get("performers", [])]
        show["artists"] = [set_links(a, overrides[key(a.get("name"))])
                           if key(a.get("name")) in overrides else a for a in artists]
    shows.sort(key=lambda s: (s["date"], s["venue"]))
    data["shows"] = shows
    return len(added)


def main():
    if not MANUAL.exists():
        print("no manual.json; nothing to apply")
        return 0
    manual = json.loads(MANUAL.read_text(encoding="utf-8"))
    data = json.loads(SHOWS.read_text(encoding="utf-8"))
    added = apply(data, manual, collect.today())
    SHOWS.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(f"added {added} manual shows, replacing "
          f"{len(data['manual_replaced'])} ConcertsSD duplicates; "
          f"{len(manual.get('artists') or {})} band link overrides")
    return 0


if __name__ == "__main__":
    sys.exit(main())
