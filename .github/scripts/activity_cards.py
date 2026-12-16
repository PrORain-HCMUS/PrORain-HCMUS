"""Draw the profile's activity cards in the same style as the line map.

Usage: python3 .github/scripts/activity_cards.py [repo root]
Numbers come from the GitHub API (public repositories) and from the WakaTime block in README.md.
The WakaTime action writes that block as plain text, so once the cards are drawn the block is emptied
and the numbers are kept in assets/waka.json.
Uses GH_TOKEN when set (as in the workflow), otherwise the GitHub CLI.
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys
import urllib.request
from collections import Counter
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
LOGIN = "PrORain-HCMUS"
PAPER, SIGN, WHITE, GREY = "#f7f8fa", "#15171c", "#ffffff", "#5f6673"
YELLOW, RED, BLUE, QUIET, EDGE = "#f5ae00", "#d9324a", "#1557d6", "#c3c9d3", "#dfe3ea"
FONT = "'Helvetica Neue',Helvetica,Arial,sans-serif"


def graphql(query):
    token = os.environ.get("GH_TOKEN")
    if token:
        request = urllib.request.Request("https://api.github.com/graphql", json.dumps({"query": query}).encode(),
                                         {"Authorization": f"bearer {token}", "User-Agent": "activity-cards"})
        with urllib.request.urlopen(request, timeout=60) as response:
            reply = json.load(response)
    else:
        run = subprocess.run(["gh", "api", "--hostname", "github.com", "graphql", "-f", f"query={query}"],
                             capture_output=True, text=True, check=True)
        reply = json.loads(run.stdout)
    if reply.get("errors"):
        raise SystemExit(f"GitHub API error: {reply['errors'][0]['message']}")
    return reply["data"]["user"]


def github_numbers():
    years = graphql(f'{{user(login:"{LOGIN}"){{contributionsCollection{{contributionYears}}}}}}')
    years = sorted(years["contributionsCollection"]["contributionYears"])
    parts = " ".join(f'y{y}: contributionsCollection(from:"{y}-01-01T00:00:00Z", to:"{y}-12-31T23:59:59Z")'
                     "{contributionCalendar{totalContributions weeks{contributionDays{date contributionCount}}}}" for y in years)
    calendars = graphql(f'{{user(login:"{LOGIN}"){{{parts}}}}}')
    total, days = 0, {}
    for y in years:
        calendar = calendars[f"y{y}"]["contributionCalendar"]
        total += calendar["totalContributions"]
        for week in calendar["weeks"]:
            for day in week["contributionDays"]:
                days[dt.date.fromisoformat(day["date"])] = day["contributionCount"]

    today = dt.datetime.now(dt.timezone.utc).date()
    latest = today + dt.timedelta(days=1)  # calendar days can be a day ahead of UTC
    longest = run = 0
    for day in sorted(d for d in days if d <= latest):
        if day >= today and not days[day]:
            continue  # a day that has not finished does not break the streak
        run = run + 1 if days[day] else 0
        longest = max(longest, run)
    cursor = next((d for d in (latest, today) if days.get(d)), today - dt.timedelta(days=1))
    current = 0
    while days.get(cursor):
        current, cursor = current + 1, cursor - dt.timedelta(days=1)

    stars, languages, after = 0, Counter(), "null"
    while True:
        page = graphql(f'{{user(login:"{LOGIN}"){{repositories(first:100, after:{after}, ownerAffiliations:OWNER, privacy:PUBLIC, isFork:false)'
                       "{nodes{stargazerCount primaryLanguage{name}} pageInfo{hasNextPage endCursor}}}}")["repositories"]
        for repo in page["nodes"]:
            stars += repo["stargazerCount"]
            if repo["primaryLanguage"]:
                languages[repo["primaryLanguage"]["name"]] += 1
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = json.dumps(page["pageInfo"]["endCursor"])
    return {"total": total, "since": years[0], "current": current, "longest": longest, "stars": stars, "languages": languages}


START, END = "<!--START_SECTION:waka-->", "<!--END_SECTION:waka-->"


def parse_waka(block):
    def hours(label):
        found = re.search(rf"/badge/{label}-([\d%2C]+?)%20hrs", block)
        return found.group(1).replace("%2C", ",") if found else None

    def commits(names):
        found = {n: re.search(rf"{n}\s+(\d+) commits", block) for n in names}
        if not all(found.values()):
            raise SystemExit("The WakaTime block has no commit breakdown; keeping the old cards.")
        return [int(found[n].group(1)) for n in names]

    lines = re.search(r"Written-([\d.]+)%20million", block)
    return {"lines": lines.group(1) if lines else None, "hours": hours("Code%20Time"), "ai_hours": hours("AI%20Code%20Time"),
            "daytime": commits(["Morning", "Daytime", "Evening", "Night"]),
            "weekday": commits(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"])}


def waka_numbers():
    """From the block the action just wrote, or from the last saved copy if it is already empty."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    block = readme[readme.index(START) + len(START):readme.index(END)]
    saved = ROOT / "assets" / "waka.json"
    if not block.strip():
        return json.loads(saved.read_text(encoding="utf-8"))
    numbers = parse_waka(block)
    saved.write_text(json.dumps(numbers) + "\n", encoding="utf-8")
    return numbers


def clear_waka_block():
    path = ROOT / "README.md"
    readme = path.read_text(encoding="utf-8")
    # The action's pattern needs at least one character between the two markers.
    path.write_text(readme[:readme.index(START) + len(START)] + "\n" + readme[readme.index(END):], encoding="utf-8")


def T(x, y, s, size=20, fill=SIGN, weight=400, anchor="start"):
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{weight}" text-anchor="{anchor}">{escape(str(s))}</text>'


def bar(x, y, w, h, colour, upright, delay):
    """A bar with a rounded data end and a square baseline, growing in once."""
    r = min(5, w / 2, h / 2)
    if upright:
        d = f"M{x} {y+h}v{-(h-r)}q0 {-r} {r} {-r}h{w-2*r}q{r} 0 {r} {r}v{h-r}z"
    else:
        d = f"M{x} {y}h{w-r}q{r} 0 {r} {r}v{h-2*r}q0 {r} {-r} {r}h{-(w-r)}z"
    return f'<path class="{"up" if upright else "across"}" style="animation-delay:{delay:.2f}s" d="{d}" fill="{colour}"/>'


def panel(x, y, w, h, title, note, line):
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{WHITE}" stroke="{EDGE}"/>'
            f'<circle cx="{x+30}" cy="{y+34}" r="9" fill="{line}"/>' + T(x + 50, y + 42, title, 26, SIGN, 700)
            + T(x + 24, y + 70, note, 18, GREY))


def tile(x, y, w, value, label, note, line):
    return (f'<rect x="{x}" y="{y}" width="{w}" height="140" rx="16" fill="{WHITE}" stroke="{EDGE}"/>'
            f'<rect x="{x+22}" y="{y+18}" width="40" height="9" rx="4.5" fill="{line}"/>'
            + T(x + 22, y + 82, value, 52, SIGN, 700) + T(x + 22, y + 108, label, 20, SIGN, 700) + T(x + 22, y + 130, note, 17, GREY))


def language_panel(x, y, w, h, languages):
    top = languages.most_common(5)
    rest = sum(languages.values()) - sum(n for _, n in top)
    rows = top + ([("Other", rest)] if rest else [])
    peak = max(n for _, n in rows)
    start, room = x + 210, w - 210 - 100
    out = panel(x, y, w, h, "Languages", "public repositories, by main language", RED)
    for i, (name, n) in enumerate(rows):
        row = y + 100 + i * 39
        width = max(8, room * n / peak)
        out += T(start - 14, row + 17, name, 19, SIGN, 400, "end") + bar(start, row, width, 22, QUIET if name == "Other" else BLUE, False, i * .08)
        out += T(start + width + 10, row + 17, f"{n} repo{'s' if n != 1 else ''}", 17, GREY)
    return out


def columns(x, y, names, values, slot, height):
    """Columns with the busiest one picked out and labelled."""
    total, peak = sum(values), max(values)
    out = ""
    for i, (name, n) in enumerate(zip(names, values)):
        tall = max(6, height * n / peak)
        left, busiest = x + i * slot, n == peak
        out += bar(left + 6, y + height - tall, slot - 12, tall, BLUE if busiest else QUIET, True, i * .06)
        out += T(left + slot / 2, y + height + 24, name, 16, SIGN if busiest else GREY, 700 if busiest else 400, "middle")
        if busiest:
            out += T(left + slot / 2, y + height - tall - 9, f"{n / total:.0%}", 19, SIGN, 700, "middle")
    return out


DAYTIMES = ["Morning", "Day", "Evening", "Night"]
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def write(name, w, h, body, label):
    css = ("@keyframes up{from{transform:scaleY(0)}}@keyframes across{from{transform:scaleX(0)}}"
           ".up{animation:up .9s ease-out both;transform-box:fill-box;transform-origin:bottom}"
           ".across{animation:across .9s ease-out both;transform-box:fill-box;transform-origin:left}"
           "@media (prefers-reduced-motion:reduce){*{animation:none!important}}")
    quoted = escape(label, {'"': "&quot;"})
    (ROOT / "assets" / f"{name}.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{quoted}" '
        f'font-family="{FONT}"><title>{quoted}</title><style>{css}</style><clipPath id="c"><rect width="{w}" height="{h}" rx="20"/></clipPath>'
        f'<g clip-path="url(#c)"><rect width="{w}" height="{h}" fill="{PAPER}"/>{body}</g></svg>\n', encoding="utf-8")


def header(w, height, date, stacked):
    out = f'<rect width="{w}" height="{height}" fill="{SIGN}"/>' + T(28, 54, "Activity board", 36, WHITE, 700)
    out += T(28, 88, f"updated {date}", 20, "#aeb4c0") if stacked else T(w - 28, 52, f"updated {date}", 20, "#aeb4c0", 400, "end")
    for i, colour in enumerate((YELLOW, RED, BLUE)):
        out += f'<rect x="{i*w/3}" y="{height-6}" width="{w/3}" height="6" fill="{colour}"/>'
    return out


def draw(gh, waka):
    today = dt.datetime.now(dt.timezone.utc)
    date = f"{today.day} {today:%b %Y}"
    tiles = [(f"{gh['current']:,}", "Day streak", f"longest so far: {gh['longest']:,}", YELLOW),
             (f"{gh['total']:,}", "Contributions", f"since {gh['since']}", BLUE),
             (f"{gh['stars']:,}", "Stars", "on public repositories", RED)]
    if waka["hours"]:
        tiles.append((f"{waka['hours']} h", "Coding time",
                      f"AI coding: {waka['ai_hours']} h" if waka["ai_hours"] else "tracked by WakaTime", SIGN))
    if waka.get("lines"):
        tiles.append((f"{float(waka['lines']):.0f} M", "Lines written", "all my code, by WakaTime", BLUE))
    label = ("Activity. " + " ".join(f"{name}: {value}, {note}." for value, name, note, _ in tiles)
             + " Main languages of public repositories: " + ", ".join(f"{k} {v}" for k, v in gh["languages"].most_common(5)) + "."
             + f" Busiest time to commit: {DAYTIMES[waka['daytime'].index(max(waka['daytime']))]};"
             + f" busiest day: {WEEKDAYS[waka['weekday'].index(max(waka['weekday']))]}.")

    # desktop
    body = header(1200, 84, date, False)
    width = (1200 - 48 - 16 * (len(tiles) - 1)) / len(tiles)
    body += "".join(tile(24 + i * (width + 16), 108, width, *t) for i, t in enumerate(tiles))
    body += language_panel(24, 268, 568, 364, gh["languages"])
    body += panel(608, 268, 568, 364, "When I commit", "share of commits, by time of day and weekday", YELLOW)
    body += columns(624, 388, DAYTIMES, waka["daytime"], 58, 180) + columns(874, 388, WEEKDAYS, waka["weekday"], 41, 180)
    write("activity", 1200, 656, body, label)

    # phone
    rows = (len(tiles) + 1) // 2
    top = 134 + rows * 156 - 12
    body = header(600, 112, date, True)
    body += "".join(tile(20 + (i % 2) * 288 if not (i == len(tiles) - 1 and len(tiles) % 2) else 20, 134 + (i // 2) * 156,
                         272 if not (i == len(tiles) - 1 and len(tiles) % 2) else 560, *t) for i, t in enumerate(tiles))
    body += language_panel(20, top, 560, 360, gh["languages"])
    body += panel(20, top + 376, 560, 520, "When I commit", "share of commits, by time of day and weekday", YELLOW)
    body += columns(100, top + 496, DAYTIMES, waka["daytime"], 100, 140) + columns(52, top + 700, WEEKDAYS, waka["weekday"], 71, 140)
    write("activity-mobile", 600, top + 916, body, label)


if __name__ == "__main__":
    waka = waka_numbers()
    gh = github_numbers()
    draw(gh, waka)
    clear_waka_block()
    print(f"streak {gh['current']} (longest {gh['longest']}), contributions {gh['total']}, stars {gh['stars']}, "
          f"languages {dict(gh['languages'].most_common(5))}, hours {waka['hours']}")
