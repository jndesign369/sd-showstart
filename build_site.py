"""Generate the public directory from the approved snapshot and catalog."""
import json
import os
import re
import shutil
import unicodedata
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import archive as ar
from archive import esc

BASE = os.getenv("SITE_URL", "https://jndesign369.github.io/sd-showstart").rstrip("/") + "/"
ROOT = ar.ROOT


def paths(folder, names):
    used, result = set(), {}
    for key, name in sorted(names.items()):
        ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
        stem = re.sub("[^a-z0-9]+", "-", ascii_name.lower())[:150].strip("-") or "listing"
        slug, number = stem, 1
        while slug in used or slug == "index":
            number += 1
            slug = f"{stem}-{number}"
        used.add(slug)
        result[key] = f"{folder}/{slug}.html"
    return result


def row(s, today):
    d = date.fromisoformat(s["date"])
    label = d.strftime("%a %b %-d" + (", %Y" if d.year != today.year else ""))
    names = esc(json.dumps(s["performers"], ensure_ascii=False))
    return (f'<tr data-date="{d}" data-performers="{names}">'
            f'<td class="date" data-label="Date"><a href="{s["path"]}">{label}</a></td>'
            f'<td data-label="Artist">{ar.artists_html(s)}</td>'
            f'<td data-label="Venue">{ar.link(s.get("venue_url"), s["venue"])}</td></tr>')


def schema(s):
    location = {"@type": "Place", "name": s["venue"], "address": {
        "@type": "PostalAddress",
        "addressRegion": "CA", "addressCountry": "US"}}
    if s["city"]:
        location["address"]["addressLocality"] = s["city"]
    data = {"@context": "https://schema.org", "@type": "MusicEvent",
            "url": BASE + s["path"], "name": ", ".join(s["performers"]),
            "startDate": s["date"], "location": location,
            "performer": [{"@type": "PerformingGroup", "name": p} for p in s["performers"]]}
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    return f'<script type="application/ld+json">{payload}</script>'


def build(out, today):
    out.mkdir(exist_ok=True, parents=True)
    for name in ("manage.html", "manual.json", "sdmusic.css", "sdmusic-theme.js",
                 "sdmusic-theme.xml", "shows.json", "VERSION"):
        shutil.copy(ROOT / name, out / name)
    shutil.copytree(ROOT / "images", out / "images", dirs_exist_ok=True)
    for folder in ("shows", "artists", "venues", "archive"):
        target = out / folder
        target.mkdir(exist_ok=True)
        for old in target.glob("*.html"):
            old.unlink()
    snapshot = json.loads(ar.SHOWS.read_text())
    catalog = ar.load_archive()
    records = catalog["shows"]
    ar.merge(catalog, snapshot["shows"], today.isoformat())
    for dup in snapshot.get("manual_replaced", []):
        records.pop(dup["id"], None)
    current = {s["id"] for s in snapshot["shows"] if s["date"] >= today.isoformat()}
    shows = sorted(records.values(), key=lambda s: (s["date"], s["venue"], s["id"]))
    details = paths("shows", {s["id"]: f'{s["date"]}-{s["performers"][0][:70]}-at-{s["venue"]}'
                              for s in shows})
    groups = {"artists": defaultdict(list), "venues": defaultdict(list)}
    years = defaultdict(set)
    for s in shows:
        s["path"] = details[s["id"]]
        s["missing"] = s["date"] >= today.isoformat() and s["id"] not in current
        for p in dict.fromkeys(s["performers"]):
            groups["artists"][p].append(s)
        groups["venues"][s["venue"]].append(s)
        years[s["date"][:4]].add(s["date"][:7])
    ar.build(catalog, out / "archive", today)
    upcoming = [s for s in shows if s["id"] in current]
    if len(upcoming) != len(current):
        raise ValueError("An upcoming show is missing from the generated catalog")
    home = (ROOT / "index.html").read_text()
    home = home.replace("</tbody>", "\n".join(row(s, today) for s in upcoming) + "</tbody>")
    stamp = snapshot["generated_at"][:16].replace("T", " ")
    meta = f'Source last updated {snapshot["source"]["updated"]} · Collected {stamp} PT'
    (out / "index.html").write_text(home.replace('<p id="meta"></p>', f'<p id="meta">{esc(meta)}</p>'))

    def page(path, title, body, description, extra=""):
        html = ar.page(title, 1, ar.crumbs(1) + f"<h1>{esc(title)}</h1>" + body, description)
        (out / path).write_text(html.replace("</head>", extra + "</head>"))

    for year, months in years.items():
        items = "".join(f'<li><a href="{m}.html">{ar.MONTH_NAMES[int(m[-2:])-1]}</a></li>'
                        for m in sorted(months))
        page(f"archive/{year}.html", f"San Diego shows in {year}", f"<ul>{items}</ul>",
             f"Browse San Diego live music by month in {year}.")

    hubs = {}
    for folder, group in groups.items():
        hubs[folder] = paths(folder, {name: name for name in group})
        letters = defaultdict(list)
        for name in sorted(group, key=str.casefold):
            path = hubs[folder][name]
            letter = name[:1].upper()
            letter = letter if re.fullmatch("[A-Z]", letter) else "#"
            letters[letter].append(f'<li><a href="../{path}">{esc(name)}</a> ({len(group[name])})</li>')
            body = f'<p><a href="index.html">All {folder}</a></p>'
            for label, items in (("Upcoming", [s for s in group[name] if s["id"] in current]),
                                 ("Past shows", [s for s in reversed(group[name]) if s["date"] < today.isoformat()]),
                                 ("No longer listed", [s for s in group[name] if s["missing"]])):
                if items:
                    body += f"<h2>{label}</h2><ul>"
                    for s in items:
                        text = ", ".join(s["performers"]) + " at " + s["venue"]
                        body += f'<li><a href="../{s["path"]}">{s["date"]} · {esc(text)}</a></li>'
                    body += "</ul>"
            page(path, name, body, f"San Diego area concert dates and lineups for {name}.")
        jump = " · ".join(f'<a href="#group-{ord(k)}">{k}</a>' for k in sorted(letters))
        sections = "".join(f'<h2 id="group-{ord(k)}">{k}</h2><ul>{"".join(letters[k])}</ul>'
                           for k in sorted(letters))
        page(folder + "/index.html", folder.title(), f"<p>{jump}</p>" + sections,
             f"Browse San Diego concert {folder} alphabetically.")

    for s in shows:
        day = date.fromisoformat(s["date"])
        title = ", ".join(s["performers"]) + " at " + s["venue"]
        venue = ar.link(s.get("venue_url"), s["venue"])
        city = (s["city"] + ", " if s["city"] else "") + "CA"
        body = (f'<p><a href="../archive/{s["date"][:7]}.html#d{day}">{ar.long_day(day)}</a></p>'
                f'<p>{venue} · {esc(city)}</p><p>{ar.artists_html(s)}</p>')
        if s["missing"]:
            body += "<p>No longer listed. Check with the venue before making plans.</p>"
        elif day < today:
            body += "<p>Past listing</p>"
        body += f'<h2>More shows</h2><ul><li><a href="../{hubs["venues"][s["venue"]]}">At {esc(s["venue"])}</a></li>'
        body += "".join(f'<li><a href="../{hubs["artists"][p]}">With {esc(p)}</a></li>'
                        for p in s["performers"]) + "</ul>"
        page(s["path"], title, body, f'{title}, {city} on {day}.',
             "" if s["missing"] else schema(s))

    end = today + timedelta(days=6)
    feed = [f"San Diego live music | {today} through {end} | Pacific time", BASE]
    for s in upcoming:
        if s["date"] <= end.isoformat():
            feed.append(f'{s["date"]} | {", ".join(s["performers"])} | {s["venue"]}, {s["city"]} | {BASE}{s["path"]}')
    (out / "upcoming.txt").write_text("\n".join(feed) + "\n")
    urls = []
    for file in sorted(out.rglob("*.html")):
        if file.name == "manage.html":
            continue
        relative = file.relative_to(out).as_posix()
        url = BASE + (relative.removesuffix("index.html") if file.name == "index.html" else relative)
        urls.append(f"<url><loc>{esc(url)}</loc></url>")
        canonical = f'<link rel="canonical" href="{esc(url)}">'
        file.write_text(file.read_text().replace("</head>", canonical + "</head>"))
    (out / "sitemap.xml").write_text('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                                     + "\n".join(urls) + "\n</urlset>\n")
    print(len(upcoming), "upcoming,", len(shows), "details,", len(urls), "sitemap URLs")


if __name__ == "__main__":
    build(ROOT / "site", datetime.now(ZoneInfo("America/Los_Angeles")).date())
