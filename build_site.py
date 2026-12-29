#!/usr/bin/env python3
"""
Picks the play of the day and builds the SlimPickz page.

  python build_site.py            real run (needs ODDS_API_KEY)
  python build_site.py --sample   sample page, no key needed

Writes public/index.html. Every play is saved in history.json, wins and losses.
"""
import json
import math
import os
import sys
from datetime import datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

import betagent as ba

HERE = os.path.dirname(os.path.abspath(__file__))
HISTORY = os.path.join(HERE, "history.json")
OUT = os.path.join(HERE, "public", "index.html")
ET = ZoneInfo("America/New_York")
BOOK_NAMES = {"draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM",
              "espnbet": "theScore Bet", "williamhill_us": "Caesars", "fanatics": "Fanatics"}

WRITEUP = """Research this bet for a public pick-of-the-day page:
{data}
Search for injuries, lineups, rest, weather, and betting splits (bet % vs money %).
First line: only the word PLAY or SKIP. SKIP if there's big news the price may not reflect yet.
Then 2-4 short, casual sentences for readers: the best reason for it and the biggest risk. Name the source of any injury or betting-split claim. No links, no markdown, no "lock" talk. Use only numbers from the data above or your sources."""


# ---------------------------------------------------------------- the play
def worst_price(prob):
    """Worst American price still worth taking, rounded to a 5 on the safe side."""
    d = 1.005 / prob
    american = (d - 1) * 100 if d >= 2 else -100 / (d - 1)
    rounded = math.ceil(american / 5) * 5
    return 100 if -100 < rounded < 100 else rounded


def writeup(con, pick):
    """(ok_to_play, text). Without an AI key the pick just runs with no writeup."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return True, ""
    import anthropic
    keep = ("bet", "game", "commence", "price", "book", "fair", "edge", "pinnacle_edge")
    msg = WRITEUP.format(data=json.dumps({k: pick[k] for k in keep}))
    try:
        text = ba.ask(anthropic.Anthropic(), con, [{"role": "user", "content": msg}],
                      searches=5, tools=[])
    except (ba.AgentError, anthropic.APIError) as e:
        print("Writeup failed, publishing without it:", type(e).__name__)
        return True, ""
    lines = [x.strip() for x in text.strip().splitlines() if x.strip()]
    # The verdict line can come after some "let me search" chatter.
    for i, line in enumerate(lines):
        word = line.strip("*#. ").upper()
        if word in ("PLAY", "SKIP"):
            return word == "PLAY", " ".join(lines[i + 1:])
    return True, ""


def choose(con):
    res = ba.todays_picks(con)
    for note in res["problems"]:
        print("Problem -", note)
    print(f"{res['games']} games checked, credits left: {res['credits_left']}")
    for p in res["picks"][:3]:
        ok, text = writeup(con, p)
        if not ok:
            print("Research said skip:", p["bet"])
            continue
        away, home = p["game"].split(" @ ", 1)
        return {**{k: p[k] for k in ("event_id", "sport", "game", "commence", "market", "pick",
                                     "point", "bet", "book", "price", "fair", "edge",
                                     "pinnacle_edge", "books_compared")},
                "home": home, "away": away, "text": text, "result": None,
                "worst": worst_price(min(p["fair"], p["pinnacle_prob"]))}, res["games"]
    return None, res["games"]


def settle(days):
    """Grade finished plays. The scores feed only goes back 3 days."""
    now = ba.now()
    due = [d["play"] for d in days if d["play"] and not d["play"]["result"]
           and timedelta(hours=2) < now - ba.parse_time(d["play"]["commence"]) < timedelta(days=3)]
    for sport in {p["sport"] for p in due}:
        try:
            games, _ = ba.api_get(f"/sports/{sport}/scores/", daysFrom=3)
        except ba.AgentError as e:
            print("Couldn't get scores:", e)
            continue
        done = {g["id"]: g for g in games if g["completed"] and g.get("scores")}
        for p in due:
            g = done.get(p["event_id"])
            if g:
                s = {x["name"]: float(x["score"]) for x in g["scores"]}
                if p["home"] in s and p["away"] in s:
                    p["result"] = ba.grade(p, s[p["home"]], s[p["away"]])


# ---------------------------------------------------------------- the page
def units(p):
    return {"win": ba.to_decimal(p["price"]) - 1, "loss": -1.0}.get(p["result"], 0.0)


def clock(dt):
    return dt.strftime("%I:%M %p").lstrip("0")


def day_name(iso):
    d = datetime.fromisoformat(iso)
    return f"{d:%a, %b} {d.day}"


def hero(day):
    p = day["play"]
    checked = f"Prices checked at {clock(datetime.fromisoformat(day['at']))} ET"
    if not p:
        return f"""<section class="play">
  <h1 class="mid">No play today</h1>
  <div class="slip"><p class="big">Pass</p>
    <p>We checked {day['games']} games and no price was good enough. Sitting out is free.</p>
    <p class="fine">{checked}</p></div>
</section>"""
    start = ba.parse_time(p["commence"]).astimezone(ET)
    size = "short" if len(p["bet"]) <= 12 else "mid" if len(p["bet"]) <= 24 else "long"
    bet = p["bet"][:-3] + " to win" if p["market"] == "h2h" else p["bet"]
    need = 1 / ba.to_decimal(p["price"])
    text = f'<p class="text">{escape(p["text"])}</p>' if p["text"] else ""
    return f"""<section class="play">
  <div>
    <h1 class="{size}">{escape(bet)}</h1>
    {text}
    <p class="text">This price needs to win {need:.0%} of the time to break even. We make it {p['fair']:.0%},
    based on {p['books_compared']} other sportsbooks. It also beats the number at Pinnacle, the book pros watch most.</p>
  </div>
  <div class="slip">
    <p class="big">{ba.fmt(p['price'])}</p>
    <p class="book">at {escape(BOOK_NAMES.get(p['book'], p['book']))}</p>
    <dl>
      <dt>Game</dt><dd>{escape(p['away'])} at {escape(p['home'])}</dd>
      <dt>Starts</dt><dd>{start:%a} {clock(start)} ET</dd>
      <dt>Bet size</dt><dd>1 unit</dd>
      <dt>Skip it if</dt><dd>the price is worse than {ba.fmt(p['worst'])}</dd>
    </dl>
    <p class="fine">{checked}</p>
  </div>
</section>"""


def record(days):
    plays = [d for d in days if d["play"]]
    done = [d["play"] for d in plays if d["play"]["result"]]
    if not plays:
        return ""
    w, l, t = (sum(p["result"] == r for p in done) for r in ("win", "loss", "push"))
    total = sum(units(p) for p in done)
    head = (f"{w}-{l}" + (f"-{t}" if t else "") + f", {total:+.2f} units") if done else "No results yet"
    rows = ""
    for d in reversed(plays[-60:]):
        p = d["play"]
        res = p["result"]
        shown = f"{res.capitalize()} {units(p):+.2f}" if res in ("win", "loss") else (res or "pending").capitalize()
        where = f" ({escape(p['game'])})" if p["market"] == "totals" else ""
        rows += (f"<tr><td>{day_name(d['date'])}</td><td>{escape(p['bet'])} {ba.fmt(p['price'])}{where}</td>"
                 f'<td class="{res or "pending"}">{shown}</td></tr>')
    note = "Every play gets posted here, win or lose."
    if len(done) < 100:
        note += f" {len(done)} graded so far is too few to prove anything."
    return f"""<section class="record"><h2>{head}</h2><p>{note}</p>
<table><thead><tr><th>Date</th><th>Play</th><th>Result</th></tr></thead><tbody>{rows}</tbody></table></section>"""


CSS = """
:root{--pink:#f5bfcc;--ink:#1c2878;--paper:#fff;--loss:#b3122f;--win:#0a6348}
*{box-sizing:border-box;margin:0}
body{background:var(--pink);color:var(--ink);font:500 1.0625rem/1.5 Archivo,Arial,sans-serif}
.wrap{max-width:76rem;margin:auto;padding:1.5rem clamp(1.1rem,4vw,3rem) 3rem}
header{display:flex;justify-content:space-between;align-items:baseline;gap:1rem}
.name{font:400 2.4rem/1 'League Gothic',Impact,sans-serif}
.play{display:grid;grid-template-columns:minmax(0,1fr) 19rem;gap:2rem clamp(2rem,5vw,5rem);align-items:start;padding:clamp(2rem,5vw,4rem) 0}
h1{font:400 10rem/.88 'League Gothic',Impact,sans-serif;overflow-wrap:break-word;text-wrap:balance}
h1.short{font-size:clamp(6.5rem,19vw,16rem)}h1.mid{font-size:clamp(5.5rem,14vw,12rem)}h1.long{font-size:clamp(4.2rem,10vw,8.5rem)}
.text{max-width:34rem;margin-top:1.5rem}
.slip{background:var(--paper);padding:2.2rem 1.5rem;
 --e:radial-gradient(circle at 50% 0,#0000 .38rem,#000 .4rem) 50% 0/1.1rem 51% repeat-x,radial-gradient(circle at 50% 100%,#0000 .38rem,#000 .4rem) 50% 100%/1.1rem 51% repeat-x;
 -webkit-mask:var(--e);mask:var(--e)}
.big{font:400 7rem/.85 'League Gothic',Impact,sans-serif}
.book{font-weight:700;font-size:1.25rem;margin-top:.4rem}
.big+p:not(.book){margin-top:1rem}
dl{margin-top:1.4rem;border-top:2px solid}
dt{font-size:.875rem;padding-top:.7rem}dd{font-weight:700;padding-bottom:.7rem;border-bottom:1px solid #1c287833}
.fine{font-size:.875rem;margin-top:1.2rem}
.record{border-top:2px solid;padding-top:1.5rem}
h2{font:400 3.2rem/1 'League Gothic',Impact,sans-serif;margin-bottom:.4rem}
table{width:100%;border-collapse:collapse;margin-top:1.2rem;font-variant-numeric:tabular-nums}
th{text-align:left;font-size:.875rem;font-weight:500}
th,td{padding:.6rem .8rem .6rem 0;border-bottom:1px solid #1c287844}
th:last-child,td:last-child{text-align:right;padding-right:0;white-space:nowrap}
td:first-child{white-space:nowrap}
.win,.loss{font-weight:800}.win{color:var(--win)}.loss{color:var(--loss)}
footer{margin-top:3rem;font-size:.9375rem;max-width:42rem}
footer a{color:inherit}a:focus-visible{outline:3px solid;outline-offset:3px}
.notice{background:var(--ink);color:#fff;padding:.7rem 1rem;margin-top:1rem;font-weight:700}
@media(max-width:50rem){.play{grid-template-columns:1fr}.slip{max-width:21rem}}
"""


def page(days, sample=False):
    day = days[-1]
    fonts = open(os.path.join(HERE, "fonts.css"), encoding="utf-8").read()
    p = day["play"]
    desc = f"{p['bet']} {ba.fmt(p['price'])}" if p else "No play today"
    banner = '<p class="notice">Sample page. The past results below are made up.</p>' if sample else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SlimPickz play of the day</title><meta name="description" content="{escape(desc)}">
<style>{fonts}{CSS}</style></head><body><div class="wrap">
<header><p class="name">SlimPickz</p><p>{day_name(day['date'])}</p></header>
{banner}<p class="notice" id="old" hidden>Today's play isn't up yet. This is the last one we posted.</p>
<main>{hero(day)}
{record(days)}</main>
<footer><p>One play a day at most, picked by comparing prices across sportsbooks. These are estimates, not guarantees,
and most bettors lose money over time. Never bet what you can't lose. 21+ in North Carolina.
Gambling problem? Call <a href="tel:18004262537">1-800-GAMBLER</a>.</p></footer>
</div><script>
var today=new Date().toLocaleDateString("en-CA",{{timeZone:"America/New_York"}});
if(today>"{day['date']}")document.getElementById("old").hidden=false;
</script></body></html>"""


def sample_days():
    now = datetime.now(ET)
    base = {"event_id": "x", "sport": "basketball_ncaab", "market": "spreads", "book": "fanduel",
            "books_compared": 7, "text": "", "worst": -175, "edge": .021, "pinnacle_edge": .013}
    past = [("Otters -3.5", -108, "win"), ("Comets ML", 124, "loss"), None,
            ("Under 47.5", -105, "win"), ("Falcons +6", -110, "push"), ("Kings ML", 138, "loss")]
    days = []
    for i, x in enumerate(past):
        days.append({"date": (now - timedelta(days=len(past) - i)).date().isoformat(),
                     "at": now.isoformat(), "games": 40,
                     "play": x and {**base, "bet": x[0], "price": x[1], "result": x[2]}})
    tip = (now + timedelta(days=1)).replace(hour=19, minute=0, second=0, microsecond=0)
    days.append({"date": now.date().isoformat(), "at": now.isoformat(), "games": 75, "play": {
        **base, "market": "h2h", "bet": "Drake Bulldogs ML", "pick": "Drake Bulldogs", "price": -172,
        "fair": .6456, "home": "Indiana St Sycamores", "away": "Drake Bulldogs",
        "commence": tip.isoformat(), "result": None}})
    return days


def main():
    sample = "--sample" in sys.argv
    if sample:
        days = sample_days()
    else:
        days = []
        if os.path.exists(HISTORY):
            with open(HISTORY, encoding="utf-8") as f:
                days = json.load(f)
        settle(days)
        now = datetime.now(ET)
        today = now.date().isoformat()
        # Once a play is posted it's locked, so a re-run can't swap it out.
        if not (days and days[-1]["date"] == today and days[-1]["play"]):
            play, games = choose(ba.connect(":memory:"))
            days = [d for d in days if d["date"] != today]
            days.append({"date": today, "at": now.isoformat(), "games": games, "play": play})
        with open(HISTORY, "w", encoding="utf-8") as f:
            json.dump(days, f, indent=1)
        print("Play:", days[-1]["play"]["bet"] if days[-1]["play"] else "none today")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(page(days, sample))
    print("Wrote", OUT)


if __name__ == "__main__":
    try:
        main()
    except ba.AgentError as err:
        sys.exit(f"Error: {err}")
