#!/usr/bin/env python3
"""Daily sync: read fixtures and results from the Israel Table Tennis Association
site (tttm.co.il) and write them to the team's Supabase database.

Usage:
  python3 sync/sync.py            # dry run: print what would be written
  python3 sync/sync.py --write    # write to Supabase

Environment (for --write):
  SUPABASE_URL         e.g. https://xxxx.supabase.co
  SUPABASE_SECRET_KEY  the project's secret (or service_role) key
"""
import html
import json
import os
import re
import sys
import time
import urllib.request

BASE = "https://www.tttm.co.il"
HERE = os.path.dirname(os.path.abspath(__file__))
UA = {"User-Agent": "Mozilla/5.0 (team page sync)"}

# Rubber order on the page (home letter, away letter) -> index used by the team page.
RUBBERS = ["A-X", "B-Y", "C-Z", "B-X", "A-Z", "C-Y", "B-Z", "C-X", "A-Y"]


def get(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                raise
            print(f"retry {url}: {e}", file=sys.stderr)
            time.sleep(3 * (i + 1))


def text(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def parse_date(s):
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", s or "")
    if not m:
        return ""
    d, mo, y = m.groups()
    y = int(y)
    y = y + 2000 if y < 100 else y
    return f"{y:04d}-{int(mo):02d}-{int(d):02d}"


def parse_league(page):
    """Return all fixtures on a league (draw) page."""
    games = []
    for tm in re.finditer(r'<table class="presentTurn[^"]*" id="tb_turn_(\d+)">(.*?)</table>', page, re.S):
        rnd, body = int(tm.group(1)), tm.group(2)
        date = ""
        for row in re.findall(r"<tr>(.*?)</tr>", body, re.S):
            place = re.search(r'<td[^>]*class="place"[^>]*>(.*?)</td>', row, re.S)
            if place:
                date = parse_date(text(place.group(1)))
            mid = re.search(r"matchsPdf\.php\?mid=(\d+)", row)
            if not mid:
                continue
            teams = re.findall(r"<a href='/t/[^']+'>(.*?)</a>", row)
            score = re.search(r'class="score"[^>]*>(.*?)</a>', row, re.S)
            tds = [text(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            tm_ = next((x for x in tds if re.fullmatch(r"\d{1,2}:\d{2}", x)), "")
            if len(teams) < 2:
                continue
            games.append({
                "id": mid.group(1), "round": rnd, "date": date, "time": tm_,
                "home": text(teams[0]), "away": text(teams[1]),
                "score": text(score.group(1)) if score else "",
            })
    return games


def parse_match(mid):
    """Players, rubbers and final score of one match, from the site's match API."""
    d = json.loads(get(f"{BASE}/api/matchs/{mid}"))["resp"]
    hs, as_ = [int(x) for x in re.findall(r"\d+", d.get("bigScore", "0 : 0"))[:2]] or [0, 0]
    hp, ap = ["", "", ""], ["", "", ""]
    rub = [{"s": "", "w": ""} for _ in RUBBERS]
    lst = d.get("listMatchs", "")
    # Each rubber: <tr><th>A - X</th><td>home player</td><td class='set'>a : x</td><td>away player</td></tr>
    #              <tr><td colspan=4 class='points'>x/a x/a ...</td></tr>
    for m in re.finditer(r"<tr><th>([A-C])\s*-\s*([X-Z])</th>(.*?)</tr>\s*<tr><td[^>]*class='points'>(.*?)</td>", lst, re.S):
        a, x, cells, pts = m.groups()
        key = f"{a}-{x}"
        if key not in RUBBERS:
            continue
        tds = re.findall(r"<td[^>]*>(.*?)</td>", cells, re.S)
        if len(tds) >= 3:
            pa, sets, px = text(tds[0]), text(tds[1]), text(tds[2])
            if pa:
                hp["ABC".index(a)] = hp["ABC".index(a)] or pa
            if px:
                ap["XYZ".index(x)] = ap["XYZ".index(x)] or px
            sw = re.findall(r"\d+", sets)
            if len(sw) == 2 and (int(sw[0]) or int(sw[1])):
                # The site lists points as away/home; the page stores home/away.
                s = " ".join("/".join(reversed(p.split("/"))) for p in text(pts).split() if "/" in p)
                rub[RUBBERS.index(key)] = {"s": s, "w": "h" if int(sw[0]) > int(sw[1]) else "a"}
    while hp and not hp[-1]:
        hp.pop()
    while ap and not ap[-1]:
        ap.pop()
    return hs, as_, hp, ap, rub


def build(team_cfg):
    league = parse_league(get(team_cfg["league"]))
    name = team_cfg["team"]
    ours = [g for g in league if name in (g["home"], g["away"])]
    rows, players = [], set()
    for g in ours:
        played = g["score"] not in ("", "0:0", "0 : 0")
        row = {"id": g["id"], "round": g["round"], "home": g["home"], "away": g["away"],
               "home_score": 0, "away_score": 0, "played": False, "hp": [], "ap": [], "rub": []}
        if g["date"]:
            row["date"], row["time"] = g["date"], g["time"]
        if played:
            hs, as_, hp, ap, rub = parse_match(g["id"])
            row.update(home_score=hs, away_score=as_, played=(hs + as_) > 0, hp=hp, ap=ap,
                       rub=rub if any(r["w"] for r in rub) else [])
            players.update(hp if g["home"] == name else ap)
            time.sleep(0.5)
        rows.append(row)
    return rows, sorted(p for p in players if p)


def supabase(path, body, prefer):
    url = os.environ["SUPABASE_URL"].rstrip("/") + path
    key = os.environ["SUPABASE_SECRET_KEY"]
    h = {"Content-Type": "application/json", "apikey": key, "Prefer": prefer}
    if key.startswith("eyJ"):
        h["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode(), headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Supabase {path} failed: {e.code} {e.read().decode()[:500]}")


def main():
    write = "--write" in sys.argv
    teams = json.load(open(os.path.join(HERE, "teams.json"), encoding="utf-8"))
    for t in teams:
        rows, players = build(t)
        print(f"{t['team']}: {len(rows)} games, {sum(r['played'] for r in rows)} played, players: {', '.join(players)}")
        if not write:
            print(json.dumps(rows, ensure_ascii=False, indent=1))
            continue
        # Games without a date on the site keep the date the coach typed in.
        dated = [r for r in rows if "date" in r]
        undated = [r for r in rows if "date" not in r]
        for batch in (dated, undated):
            if batch:
                supabase("/rest/v1/games?on_conflict=id", batch, "resolution=merge-duplicates,return=minimal")
        if players:
            supabase("/rest/v1/players?on_conflict=name", [{"name": p} for p in players],
                     "resolution=ignore-duplicates,return=minimal")
        print("written")


if __name__ == "__main__":
    main()
