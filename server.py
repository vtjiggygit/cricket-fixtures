"""Scores for the cricket site: GET /api/match/<series id>/<match id> -> a trimmed scorecard as JSON.

Reads ESPN's public match summary (the same feed News Lite's scorecard uses; ids are Cricinfo's), keeps only
what the score panel shows, and caches it briefly so many viewers cost one upstream request. Standard library
only. Bound to 127.0.0.1; Caddy fronts it at https://cricket.vtjiggy.duckdns.org/api/.
"""

import html
import json
import os
import re
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = os.environ.get("CRICKET_HOST", "127.0.0.1")
PORT = int(os.environ.get("CRICKET_PORT", "5210"))
SUMMARY_URL = "https://site.web.api.espn.com/apis/site/v2/sports/cricket/{series}/summary?event={match}"
LIVE_TTL, IDLE_TTL = 15, 300          # seconds a cached scorecard stays fresh, while play is on / otherwise
COMMENTARY_SHOWN = 12
ROUTE = re.compile(r"^/api/match/(\d{1,10})/(\d{1,10})$")
TAG = re.compile(r"<[^>]+>")

_cache, _lock = {}, threading.Lock()


def text(value):
    """ESPN's text (with <b>, <br> and entities) as plain text."""
    return html.unescape(TAG.sub(" ", str(value or ""))).replace("\xa0", " ").strip()


def stats(obj):
    """{name: displayValue} from an ESPN statistics block."""
    out = {}
    for cat in ((obj or {}).get("statistics") or {}).get("categories") or []:
        for s in cat.get("stats") or []:
            v = s.get("displayValue") if s.get("displayValue") is not None else s.get("value")
            out[s.get("name")] = str(v if v is not None else "")
    return out


def num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def overs_text(value):
    """121.0 -> "121", 84.6 -> "84.6"."""
    v = num(value, None)
    if v is None:
        return str(value or "")
    return str(int(v)) if v == int(v) else f"{v:g}"


def player_period(player, period):
    for inn in player.get("linescores") or []:
        if inn.get("period") == period:
            for line in inn.get("linescores") or []:
                if line.get("statistics"):
                    return line
    return None


# --------------------------------------------------------------------------- reading the summary

def build(data):
    header = data.get("header") or {}
    comp = (header.get("competitions") or [{}])[0]
    status = comp.get("status") or {}
    kind = status.get("type") or {}
    state = kind.get("state") if kind.get("state") in ("pre", "in", "post") else "pre"
    teams = {}
    for c in sorted(comp.get("competitors") or [], key=lambda c: c.get("order") or 0):
        t = c.get("team") or {}
        tid = str(c.get("id") or t.get("id"))
        teams[tid] = {"id": tid, "name": t.get("displayName") or t.get("name") or "?", "abbr": t.get("abbreviation") or "",
                      "score": c.get("score") or "",
                      "winner": c.get("winner") is True or str(c.get("winner")).lower() == "true",
                      "lines": c.get("linescores") or []}
    rosters = {str((r.get("team") or {}).get("id")): r.get("roster") or [] for r in data.get("rosters") or []}

    innings = []
    for team in teams.values():
        count = 0
        for line in sorted(team["lines"], key=lambda x: x.get("period") or 0):
            if line.get("isBatting"):
                count += 1
                innings.append(read_innings(line, team, count, teams, rosters))
    innings.sort(key=lambda i: i["period"])
    if comp.get("limitedOvers"):
        for inn in innings:
            inn["label"] = inn["team"] if inn["number"] == 1 else f'{inn["team"]} · Super over'

    commentary = sorted((comp.get("commentaries") or {}).values(), key=lambda c: c.get("sequence") or 0)
    notes = {}
    for n in data.get("notes") or []:
        notes.setdefault(n.get("type"), []).append(text(n.get("text")))
    info = []
    potm = [a["athlete"].get("displayName") for a in status.get("featuredAthletes") or []
            if a.get("name") == "playerOfTheMatch" and a.get("athlete")]
    if any(potm):
        info.append(["Player of the match", ", ".join(p for p in potm if p)])
    for key, label in (("toss", "Toss"), ("seriesnote", "Series"), ("matchdays", "Match days")):
        info += [[label, v] for v in notes.get(key) or []]
    venue = ((data.get("gameInfo") or {}).get("venue") or {}).get("fullName")
    if venue:
        info.append(["Venue", venue])
    for o in (data.get("gameInfo") or {}).get("officials") or []:
        if o.get("displayName"):
            info.append([((o.get("position") or {}).get("displayName") or "Official").title(), o["displayName"]])
    info += [["Close of play", v] for v in notes.get("closeofplay") or []]

    phase = kind.get("description") or ""
    paused = re.match(r"(stumps|lunch|tea|drinks|innings break|rain|bad light)", phase, re.I)
    return {"name": header.get("name") or " v ".join(t["name"] for t in teams.values()),
            "description": header.get("description") or "", "state": state, "phase": phase,
            "session": status.get("session") or "", "playing": state == "in" and not paused,
            "summary": text(status.get("summary")),
            "teams": [{k: t[k] for k in ("name", "abbr", "score", "winner")} for t in teams.values()],
            "innings": innings, "live": live(state, commentary),
            "commentary": [ball(c) for c in reversed(commentary[-COMMENTARY_SHOWN:])],
            "info": info, "start": comp.get("date") or "", "fetched": int(time.time())}


def read_innings(line, team, count, teams, rosters):
    period = line.get("period")
    st = stats(line)
    other = next((t for t in teams.values() if t["id"] != team["id"]), None)
    batting, did_not = [], []
    for p in rosters.get(team["id"]) or []:
        athlete = p.get("athlete") or {}
        name = (athlete.get("displayName") or athlete.get("name") or "?") + (" (c)" if p.get("captain") else "")
        mine = player_period(p, period)
        s = stats(mine) if mine else {}
        if s.get("batted") != "1":
            if p.get("starter", True):
                did_not.append(name)
            continue
        bat = ((mine or {}).get("statistics") or {}).get("batting") or (mine or {}).get("batting") or {}
        if s.get("outs") == "1":
            how = text((bat.get("outDetails") or {}).get("shortText")) or "out"
        else:
            how = s.get("retiredDescription") or "not out"
        batting.append({"name": name, "how": how, "in": how == "not out", "r": s.get("runs", ""),
                        "b": s.get("ballsFaced", ""), "4s": s.get("fours", ""), "6s": s.get("sixes", ""),
                        "sr": s.get("strikeRate", ""), "o": num(s.get("battingPosition"), 99)})
    batting.sort(key=lambda b: b.pop("o"))
    bowling = []
    for p in rosters.get(other["id"] if other else "") or []:
        s = stats(player_period(p, period))
        if num(s.get("balls")) <= 0 and num(s.get("overs")) <= 0:
            continue
        athlete = p.get("athlete") or {}
        bowling.append({"name": athlete.get("displayName") or athlete.get("name") or "?", "ov": s.get("overs", ""),
                        "m": s.get("maidens", ""), "r": s.get("conceded", ""), "w": s.get("wickets", ""),
                        "econ": s.get("economyRate", ""), "wd": s.get("wides", "0"), "nb": s.get("noballs", "0"),
                        "o": num(s.get("bowlingPosition"), 99)})
    bowling.sort(key=lambda b: b.pop("o"))
    extras = ", ".join(f"{k} {st.get(key)}" for k, key in (("b", "byes"), ("lb", "legbyes"), ("w", "wides"),
                                                         ("nb", "noballs"), ("pen", "penalties")) if num(st.get(key)) > 0)
    fow = [f'{f.get("runs")}-{f.get("wicketNumber")} ({(f.get("athlete") or {}).get("displayName") or "?"}, '
           f'{overs_text(f.get("wicketOver"))} ov)' for f in line.get("fow") or []]
    ordinal = {1: "1st", 2: "2nd", 3: "3rd"}.get(count, f"{count}th")
    return {"period": period, "number": count, "team": team["name"], "label": f'{team["name"]} · {ordinal} innings',
            "score": re.sub(r"\s*\([^)]*\)\s*$", "", line.get("score") or "") or f'{line.get("runs", 0)}/{line.get("wickets", 0)}',
            "description": "" if line.get("description") == "declared" else line.get("description") or "",
            "overs": overs_text(line.get("overs") or st.get("overs")), "rate": st.get("runRate", ""),
            "extras": st.get("extras", ""), "extras_detail": extras, "batting": batting, "did_not": did_not,
            "fow": fow, "bowling": bowling, "current": bool(line.get("isCurrent"))}


BALL = re.compile(r",\s*(?P<what>[^,]+)$")


def ball_label(c):
    """ "no run" -> 0, "FOUR runs" -> 4, "OUT" -> W, "1 wide" -> 1wd, "2 leg byes" -> 2lb; plus a style class."""
    if (c.get("dismissal") or {}).get("dismissal"):
        return "W", "w"
    m = BALL.search(c.get("shortText") or "")
    what = (m.group("what") if m else "").lower()
    if what.startswith("out"):
        return "W", "w"
    if "no run" in what:
        return "0", "dot"
    n = re.match(r"(\d+|four|six)", what)
    runs = {"four": "4", "six": "6"}.get(n.group(1), n.group(1)) if n else str(c.get("scoreValue") or 0)
    for word, short in (("wide", "wd"), ("no ball", "nb"), ("leg bye", "lb"), ("bye", "b")):
        if word in what:
            return runs + short, "x"
    return runs, "b4" if runs == "4" else "b6" if runs == "6" else ""


def ball(c):
    label, cls = ball_label(c)
    return {"over": overs_text((c.get("over") or {}).get("overs")), "label": label, "cls": cls,
            "short": text(c.get("shortText")), "text": text(c.get("text")), "pre": text(c.get("preText"))}


def live(state, commentary):
    """Batters in, the bowler and the last balls, from the newest commentary."""
    if state != "in" or not commentary:
        return None
    last = commentary[-1]
    batters = []
    for key in ("batsman", "otherBatsman"):
        b = last.get(key) or {}
        name = (b.get("athlete") or {}).get("displayName")
        if name and not (key == "batsman" and (last.get("dismissal") or {}).get("dismissal")):
            batters.append({"name": name, "strike": key == "batsman", "r": b.get("totalRuns", ""),
                            "b": b.get("faced", ""), "4s": b.get("fours", ""), "6s": b.get("sixes", "")})
    bw = last.get("bowler") or {}
    bname = (bw.get("athlete") or {}).get("displayName")
    bowler = ({"name": bname, "fig": f'{overs_text(bw.get("overs"))}-{bw.get("maidens", 0)}-{bw.get("conceded", 0)}-'
                                      f'{bw.get("wickets", 0)}'} if bname else None)
    return {"batters": batters, "bowler": bowler,
            "balls": [dict(zip(("label", "cls"), ball_label(c))) for c in commentary[-12:]]}


# --------------------------------------------------------------------------- serving it

def scorecard(series, match):
    key = (series, match)
    with _lock:
        hit = _cache.get(key)
    if hit and time.time() < hit[0]:
        return hit[1]
    try:
        req = urllib.request.Request(SUMMARY_URL.format(series=series, match=match),
                                     headers={"Accept": "application/json", "User-Agent": "cricket-fixtures/1.0"})
        with urllib.request.urlopen(req, timeout=12) as r:
            body = json.dumps(build(json.load(r)), separators=(",", ":"), ensure_ascii=False).encode()
    except Exception:
        if hit:                     # upstream hiccup: keep showing the last good copy
            return hit[1]
        raise
    ttl = LIVE_TTL if b'"state":"in"' in body else IDLE_TTL
    with _lock:
        _cache[key] = (time.time() + ttl, body)
        for k in [k for k, v in _cache.items() if time.time() > v[0] + 3600]:
            del _cache[k]
    return body


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        m = ROUTE.match(self.path.split("?", 1)[0])
        if not m:
            return self.reply(404, b'{"error":"not found"}')
        try:
            self.reply(200, scorecard(*m.groups()))
        except Exception:
            self.reply(502, b'{"error":"score unavailable"}')

    def reply(self, code, body):
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
