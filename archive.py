#!/usr/bin/env python3
"""Keep a permanent catalog of every listed show and build static pages.

  python archive.py merge            add shows.json to data/archive.json
  python archive.py backfill         once: add every past shows.json from git
  python archive.py build [OUT_DIR]  write static pages (default site/archive)

Pages are plain HTML: an index of months, a page per month, and a page per
week (Monday to Sunday) with the daily list. Search loads archive/search.json
only when someone types in the search box.
"""
import argparse
import html
import json
import subprocess
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SHOWS = ROOT / "shows.json"
ARCHIVE = ROOT / "data" / "archive.json"
VENUE_LINKS = ROOT / "venue_links.json"

ARTIST_KEYS = ("name", "official_url", "listen_url", "listen_service", "listen_title")
MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July",
               "August", "September", "October", "November", "December"]
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


# ---------- data ----------

def clean_show(show):
    """Keep only what the catalog needs. Returns None for non-ConcertsSD records."""
    # ConcertsSD sometimes lists a venue without the usual ", SD" suffix.
    # Keep the original ID so refreshes still match existing snapshots.
    if not show.get("venue") and show.get("city"):
        place = show["city"]
        city = "San Diego" if place in {"SeaWorld San Diego", "Broadway Pier"} else ""
        show = dict(show, venue=place, city=city)
    if show.get("venue") == "CRSSD" and show.get("city") == "Waterfront Park":
        show = dict(show, venue="CRSSD, Waterfront Park", city="San Diego")
    if not (show.get("id") and show.get("date") and show.get("venue")
            and "city" in show and show.get("performers")):
        return None
    try:
        date.fromisoformat(show["date"])
    except ValueError:
        return None
    artists = []
    for artist in show.get("artists") or [{"name": p} for p in show["performers"]]:
        entry = {k: artist[k] for k in ARTIST_KEYS if artist.get(k)}
        if entry.get("name"):
            artists.append(entry)
    return {"id": show["id"], "date": show["date"], "venue": show["venue"],
            "city": show["city"], "performers": list(show["performers"]),
            "artists": artists, "venue_url": show.get("venue_url")}


def load_archive(path=ARCHIVE):
    if Path(path).exists():
        return json.loads(Path(path).read_text())
    return {"shows": {}}


def merge(archive, shows, seen_on):
    """Add or refresh shows by id. Nothing is ever removed."""
    added = 0
    for raw in shows:
        show = clean_show(raw)
        if not show:
            continue
        if show["id"] not in archive["shows"]:
            added += 1
            show["first_seen"] = seen_on
        else:
            show["first_seen"] = archive["shows"][show["id"]].get("first_seen", seen_on)
        show["last_seen"] = seen_on
        archive["shows"][show["id"]] = show
    return added


def apply_venue_links(archive, links):
    """Old snapshots lack newer venue links; re-match every record."""
    import collect
    records = list(archive["shows"].values())
    collect.attach_venue_links(records, links)
    return archive


def save_archive(archive, path=ARCHIVE):
    archive["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    ordered = dict(sorted(archive["shows"].items(),
                          key=lambda kv: (kv[1]["date"], kv[0])))
    out = {"updated": archive["updated"], "shows": ordered}
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")


def git_snapshots():
    """Yield (day, shows) for every committed shows.json, oldest first."""
    log = subprocess.check_output(
        ["git", "log", "--reverse", "--format=%H %as", "--", "shows.json"],
        cwd=ROOT, text=True).split("\n")
    for line in filter(None, log):
        sha, day = line.split()
        try:
            blob = subprocess.check_output(["git", "show", f"{sha}:shows.json"],
                                           cwd=ROOT, text=True)
            yield day, json.loads(blob).get("shows", [])
        except (subprocess.CalledProcessError, ValueError):
            continue


# ---------- calendar helpers ----------

def monday(day):
    return day - timedelta(days=day.weekday())


def week_name(start):
    return f"w/{start.isoformat()}.html"


def long_day(day):
    return f"{DAY_NAMES[day.weekday()]}, {MONTH_NAMES[day.month - 1]} {day.day}, {day.year}"


def short_range(start):
    end = start + timedelta(days=6)
    a = f"{MONTH_NAMES[start.month - 1][:3]} {start.day}"
    b = (f"{MONTH_NAMES[end.month - 1][:3]} {end.day}" if end.month != start.month
         else str(end.day))
    return f"{a} to {b}, {end.year}"


def week_label(start):
    end = start + timedelta(days=6)
    return f"San Diego {start:%m/%d}-{end:%m/%d}"


def plural(n, word="show"):
    return f"{n} {word}" + ("" if n == 1 else "s")


# ---------- rendering ----------

def esc(value):
    return html.escape(str(value), quote=True)


def safe_url(value):
    if isinstance(value, str) and value.startswith(("https://", "http://")) \
            and not any(c.isspace() for c in value):
        return value
    return None


def link(url, text, cls=None, title=None):
    url = safe_url(url)
    if not url:
        return esc(text)
    extra = (f' class="{cls}"' if cls else "") + (f' title="{esc(title)}"' if title else "")
    return (f'<a{extra} href="{esc(url)}" target="_blank" rel="noopener noreferrer">'
            f"{esc(text)}</a>")


def artists_html(show):
    parts = []
    for artist in show["artists"]:
        piece = link(artist.get("official_url"), artist["name"])
        if safe_url(artist.get("listen_url")):
            title = (f"Listen to {artist['name']} on "
                     f"{artist.get('listen_service') or 'music player'}"
                     + (f": {artist['listen_title']}" if artist.get("listen_title") else ""))
            piece += " " + link(artist["listen_url"], "LISTEN UP!", "listen", title)
        parts.append(piece)
    return ", ".join(parts)


def show_html(show, today):
    venue = link(show.get("venue_url"), show["venue"])
    city = "" if show["city"] in ("", "San Diego") else f", {esc(show['city'])}"
    gone = ""
    if show.get("missing", date.fromisoformat(show["date"]) >= today and show.get("last_seen", "9") < today.isoformat()):
        gone = ' <span class="gone">(no longer listed)</span>'
    detail = f' · <a href="{esc(show["detail"])}">Details</a>' if show.get("detail") else ""
    return f"<li>{artists_html(show)} <span class=\"at\">at</span> {venue}{city}{gone}{detail}</li>"


def days_html(shows, today, heading="h3"):
    by_day = defaultdict(list)
    for show in shows:
        by_day[show["date"]].append(show)
    out = []
    for iso in sorted(by_day):
        day = date.fromisoformat(iso)
        items = sorted(by_day[iso], key=lambda s: (s["venue"].casefold(), s["id"]))
        out.append(f'<section class="day"><{heading} id="d{iso}">{esc(long_day(day))}'
                   f"</{heading}>\n<ul>\n" + "\n".join(
                       show_html(dict(s, detail=("../../" if heading == "h2" else "../") + s["path"])
                                 if "path" in s else s, today) for s in items)
                   + "\n</ul></section>")
    return "\n".join(out)


def page(title, depth, body, description):
    up = "../" * depth
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} | San Diego Shows Catalog</title>
<meta name="description" content="{esc(description)}">
<link rel="stylesheet" href="{up}sdmusic.css">
<script defer src="{up}sdmusic-theme.js"></script>
</head>
<body class="catalog">
<main>
  <div class="top-image" hidden>
    <img id="top-image" width="300" height="300" alt="">
  </div>
{body}
  <footer>
    <p>Past listings as collected from <a href="https://concertssd.com/" target="_blank" rel="noopener noreferrer">The List: San Diego (ConcertsSD)</a>. Check their site for times, prices, and tickets.</p>
  </footer>
</main>
</body>
</html>
"""


def crumbs(depth, *trail):
    up = "../" * depth
    parts = [f'<a href="{up}index.html">Upcoming shows</a>',
             f'<a href="{up}archive/index.html">Catalog</a>' if depth else "Catalog"]
    parts += list(trail)
    return '  <nav class="crumbs">' + " &rsaquo; ".join(parts) + "</nav>"


def build(archive, out_dir, today=None):
    today = today or date.today()
    out = Path(out_dir)
    shows = sorted(archive["shows"].values(), key=lambda s: (s["date"], s["id"]))
    weeks, months = defaultdict(list), defaultdict(list)
    for show in shows:
        day = date.fromisoformat(show["date"])
        weeks[monday(day)].append(show)
        months[(day.year, day.month)].append(show)
    week_keys = sorted(weeks)

    # (Re)create generated output only.
    for sub in ("w",):
        (out / sub).mkdir(parents=True, exist_ok=True)
        for old in (out / sub).glob("*.html"):
            old.unlink()
    for old in out.glob("2*.html"):
        old.unlink()

    # Week pages (depth 2 from site root: archive/w/).
    for i, start in enumerate(week_keys):
        end = start + timedelta(days=6)
        nav = []
        if i:
            nav.append(f'<a href="{Path(week_name(week_keys[i-1])).name}">&larr; Previous week</a>')
        if i + 1 < len(week_keys):
            nav.append(f'<a href="{Path(week_name(week_keys[i+1])).name}">Next week &rarr;</a>')
        month_links = []
        for ym in sorted({(start.year, start.month), (end.year, end.month)}):
            month_links.append(f'<a href="../{ym[0]}-{ym[1]:02d}.html">'
                               f"{MONTH_NAMES[ym[1]-1]} {ym[0]}</a>")
        body = (crumbs(2, *month_links, esc(short_range(start))) +
                f"\n  <h1>Week of {esc(short_range(start))}</h1>\n"
                f'  <p class="sub">{plural(len(weeks[start]))}, Monday to Sunday.</p>\n'
                f'  <p class="pager">{" &middot; ".join(nav)}</p>\n'
                + days_html(weeks[start], today, "h2"))
        (out / "w" / Path(week_name(start)).name).write_text(
            page(f"Week of {short_range(start)}", 2, body,
                 f"Shows listed for the week of {short_range(start)}."))

    # Month pages (archive/).
    month_keys = sorted(months)
    for i, (year, month) in enumerate(month_keys):
        label = f"{MONTH_NAMES[month-1]} {year}"
        nav = []
        if i:
            py, pm = month_keys[i - 1]
            nav.append(f'<a href="{py}-{pm:02d}.html">&larr; {MONTH_NAMES[pm-1]} {py}</a>')
        if i + 1 < len(month_keys):
            ny, nm = month_keys[i + 1]
            nav.append(f'<a href="{ny}-{nm:02d}.html">{MONTH_NAMES[nm-1]} {ny} &rarr;</a>')
        week_items = []
        for start in week_keys:
            n = sum(1 for s in weeks[start] if s["date"][:7] == f"{year}-{month:02d}")
            if n:
                week_items.append(f'<li><a href="{week_name(start)}">{esc(week_label(start))}'
                                  f"</a> <span class=\"count\">{plural(n)} this month</span></li>")
        body = (crumbs(1, esc(label)) +
                f"\n  <h1>{esc(label)}</h1>\n"
                f'  <p class="sub">{plural(len(months[(year, month)]))} listed.</p>\n'
                f'  <p class="pager">{" &middot; ".join(nav)}</p>\n'
                f"  <h2>Weeks</h2>\n  <ul class=\"weeks\">\n" + "\n".join(week_items) + "\n  </ul>\n"
                f"  <h2>Daily list</h2>\n" + days_html(months[(year, month)], today, "h3"))
        (out / f"{year}-{month:02d}.html").write_text(
            page(label, 1, body, f"Shows listed in {label}."))

    # Catalog index with search.
    by_year = defaultdict(list)
    for year, month in reversed(month_keys):
        by_year[year].append(month)
    month_html = []
    for year in sorted(by_year, reverse=True):
        items = "\n".join(
            f'<li><a href="{year}-{m:02d}.html">{MONTH_NAMES[m-1]}</a> '
            f'<span class="count">{plural(len(months[(year, m)]))}</span></li>'
            for m in by_year[year])
        year_label = f'<a href="{year}.html">{year}</a>' if shows[0].get("path") else year
        month_html.append(f"  <h2>{year_label}</h2>\n  <ul class=\"months\">\n{items}\n  </ul>")
    first = shows[0]["date"] if shows else ""
    body = '  <nav class="crumbs"><a href="../index.html">Upcoming shows</a> &rsaquo; Catalog</nav>'
    body += f"""
  <h1>Show Catalog</h1>
  <p class="sub">{plural(len(shows))} listed{f", since {first}" if first else ""}. Browse by month and week, or search.</p>

  <nav class="crumbs"><a href="../artists/index.html">Artists</a> · <a href="../venues/index.html">Venues</a></nav>
  <div class="controls">
    <input id="q" type="search" placeholder="Search artist, venue, or date..." aria-label="Search the catalog" autocomplete="off">
    <span class="legend" id="count"></span>
  </div>
  <ul class="results" id="results" hidden></ul>
  <p class="empty" id="empty" hidden>No matching shows.</p>

{chr(10).join(month_html)}
  <script src="search.js" defer></script>
"""
    (out / "index.html").write_text(
        page("Catalog", 1, body, "Every show listed so far, by month and week."))

    # Search index: compact rows [date, venue, city, [performers]].
    rows = [[s["date"], s["venue"], s["city"], s["performers"], s.get("path")] for s in reversed(shows)]
    (out / "search.json").write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")))
    import gzip
    (out / "search.bin").write_bytes(gzip.compress((out / "search.json").read_bytes(), mtime=0))
    (out / "search.js").write_text(SEARCH_JS)
    return {"shows": len(shows), "weeks": len(week_keys), "months": len(month_keys)}


SEARCH_JS = r"""(function () {
  "use strict";
  var input = document.getElementById("q");
  var list = document.getElementById("results");
  var count = document.getElementById("count");
  var empty = document.getElementById("empty");
  var rows = null, loading = false, MAX = 200;
  var MONTHS = ["January","February","March","April","May","June","July","August","September","October","November","December"];

  function monday(iso) {
    var p = iso.split("-"), d = new Date(Date.UTC(+p[0], +p[1] - 1, +p[2]));
    d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
    return d.toISOString().slice(0, 10);
  }
  function text(row) {
    var p = row[0].split("-");
    return (row[0] + " " + MONTHS[+p[1] - 1] + " " + (+p[2]) + " " + p[0] + " " +
      row[3].join(" ") + " " + row[1] + " " + row[2]).toLowerCase();
  }
  function render() {
    var q = input.value.trim().toLowerCase();
    list.textContent = "";
    if (!q || !rows) { list.hidden = true; empty.hidden = true; count.textContent = ""; return; }
    var words = q.split(/\s+/), hits = [];
    for (var i = 0; i < rows.length; i++) {
      var ok = true;
      for (var w = 0; w < words.length; w++) if (rows[i].t.indexOf(words[w]) < 0) { ok = false; break; }
      if (ok) hits.push(rows[i]);
    }
    var shown = hits.slice(0, MAX), frag = document.createDocumentFragment();
    shown.forEach(function (row) {
      var li = document.createElement("li"), a = document.createElement("a");
      a.href = row[4] ? "../" + row[4] : "w/" + monday(row[0]) + ".html#d" + row[0];
      a.textContent = row[0];
      li.appendChild(a);
      li.appendChild(document.createTextNode(" " + row[3].join(", ") + " at " + row[1] +
        (row[2] !== "San Diego" ? ", " + row[2] : "")));
      frag.appendChild(li);
    });
    list.appendChild(frag);
    list.hidden = !shown.length;
    empty.hidden = !!shown.length;
    count.textContent = hits.length > MAX ? "Showing " + MAX + " of " + hits.length : hits.length + " found";
  }
  function load() {
    if (rows || loading) return;
    loading = true;
    const plain = () => fetch("search.json").then(r => r.json());
    const request = window.DecompressionStream ? fetch("search.bin").then(r =>
      new Response(r.body.pipeThrough(new DecompressionStream("gzip"))).json()
    ).catch(plain) : plain();
    request.then(function (data) {
      data.forEach(function (row) { row.t = text(row); });
      rows = data; render();
    }).catch(function () { count.textContent = "Search unavailable."; loading = false; });
  }
  input.addEventListener("focus", load);
  input.addEventListener("input", function () { load(); render(); });
})();
"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("command", choices=["merge", "backfill", "build"])
    parser.add_argument("out", nargs="?", default="site/archive")
    args = parser.parse_args(argv)
    archive = load_archive()
    links = json.loads(VENUE_LINKS.read_text())
    if args.command == "backfill":
        for day, shows in git_snapshots():
            merge(archive, shows, day)
    elif args.command == "merge":
        data = json.loads(SHOWS.read_text())
        merge(archive, data.get("shows", []), date.today().isoformat())
        for dup in data.get("manual_replaced", []):  # your manual entry wins
            archive["shows"].pop(dup.get("id"), None)
    if args.command in ("merge", "backfill"):
        apply_venue_links(archive, links)
        save_archive(archive)
        print(f"catalog: {len(archive['shows'])} shows")
    else:
        print("built", build(archive, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
