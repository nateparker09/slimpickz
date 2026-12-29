"""Injury lists for today's play from ESPN. Free, no key.

ESPN doesn't document this feed, so it could change. If it breaks, the page
says so and everything else keeps working. It has no useful college data.
"""
import re
import unicodedata
from datetime import datetime, timedelta, timezone

BASE = "https://site.api.espn.com/apis/site/v2/sports/"
LEAGUES = {"americanfootball_nfl": "football/nfl", "basketball_nba": "basketball/nba",
           "icehockey_nhl": "hockey/nhl"}
GROUPS = {"Out": "out", "Doubtful": "out", "Suspension": "out", "Questionable": "maybe",
          "Day-To-Day": "maybe", "Injured Reserve": "ir"}


def get(path):
    import requests
    r = requests.get(BASE + path, headers={"User-Agent": "slimpickz"}, timeout=20)
    r.raise_for_status()
    return r.json()


def nickname(team):
    """'Los Angeles Clippers' and 'LA Clippers' both become 'clippers'."""
    plain = unicodedata.normalize("NFKD", team).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]", "", plain).split()[-1]


def player(row):
    who = row.get("athlete") or {}
    pos = (who.get("position") or {}).get("abbreviation")
    part = (row.get("details") or {}).get("type")
    extra = ", ".join(x for x in (pos, part.lower() if part else None,
                                  "doubtful" if row.get("status") == "Doubtful" else None) if x)
    return {"name": who.get("displayName", "Unknown"), "info": extra}


def fetch(sport, teams):
    """{team: {"out": [...], "maybe": [...], "ir": [...]}}, or None when we can't tell."""
    league = LEAGUES.get(sport)
    if not league:
        return None
    try:
        known = {nickname(t["team"]["displayName"])
                 for t in get(league + "/teams?limit=100")["sports"][0]["leagues"][0]["teams"]}
        rows = {nickname(t["displayName"]): t.get("injuries", []) for t in get(league + "/injuries")["injuries"]}
        if not rows:
            return None
        out, oldest = {}, datetime.now(timezone.utc) - timedelta(days=150)
        for team in teams:
            nick = nickname(team)
            if nick not in known:  # never call a team healthy because its name didn't match
                print("No injury match for", team)
                return None
            lists = {"out": [], "maybe": [], "ir": []}
            for row in rows.get(nick, []):
                group = GROUPS.get(row.get("status"))
                if group and datetime.fromisoformat(row["date"].replace("Z", "+00:00")) > oldest:
                    lists[group].append(player(row))
            out[team] = lists
        return out
    except Exception as e:  # outside feed: any surprise means "unknown", never a crash
        print("Injury feed problem:", type(e).__name__)
        return None
