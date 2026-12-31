#!/usr/bin/env python3
"""
Picks the play of the day and builds the SlimPickz page.

  python build_site.py            real run (needs ODDS_API_KEY)
  python build_site.py --no-odds  rebuild the page from saved plays, 0 credits
  python build_site.py --sample   sample page, no key needed

Writes public/index.html and public/pick.png. Every play is saved in history.json, wins and losses.
"""
import json
import math
import os
import sys
from datetime import datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

import betagent as ba
import graphic
import injuries

HERE = os.path.dirname(os.path.abspath(__file__))
HISTORY = os.path.join(HERE, "history.json")
OUT = os.path.join(HERE, "public", "index.html")
MIN_COMPARE = 5  # the play of the day needs at least this many other books to compare against
ET = ZoneInfo("America/New_York")
SITE = "https://nateparker09.github.io/slimpickz/"  # change this if you get your own domain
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


def posted(day):
    """What's on the page that day: the official play, or the lean if there wasn't one."""
    return day["play"] or day.get("lean")


def entry(p, text="", **extra):
    """The saved version of a bet."""
    away, home = p["game"].split(" @ ", 1)
    worst = worst_price(min(p["fair"], p["pinnacle_prob"]))
    if ba.to_decimal(worst) > ba.to_decimal(p["price"]):
        worst = p["price"]  # rounding can't make the posted price itself too bad to take
    return {**{k: p[k] for k in ("event_id", "sport", "game", "commence", "market", "pick", "point", "bet",
                                 "book", "price", "fair", "edge", "pinnacle_edge", "pinnacle_prob",
                                 "books_compared", "next_best")},
            "home": home, "away": away, "text": text, "result": None, "worst": worst, **extra}


def choose(con):
    """(play, lean, games checked, near misses)"""
    res = ba.todays_picks(con)
    for note in res["problems"]:
        print("Problem -", note)
    print(f"{res['games']} games checked, credits left: {res['credits_left']}")
    # Rank by the lower of the two edges (market and Pinnacle), so a pick has to
    # look good both ways to be the play of the day.
    strong = sorted((p for p in res["picks"] if p["books_compared"] >= MIN_COMPARE),
                    key=lambda p: -min(p["edge"], p["pinnacle_edge"]))
    thin = [{**p, "why_not": "too few books to compare"} for p in res["picks"]
            if p["books_compared"] < MIN_COMPARE]
    for p in strong[:3]:
        ok, text = writeup(con, p)
        if not ok:
            print("Research said skip:", p["bet"])
            continue
        return entry(p, text, cleared=len(strong)), None, res["games"], []
    lean = next((e for e in res["confirmed"] if e["books_compared"] >= MIN_COMPARE), None)
    near = [{**{k: e[k] for k in ("bet", "price", "book", "game")}, "why": e["why_not"]}
            for e in thin + res["leans"] if not e["suspicious"]][:3]
    return None, lean and entry(lean, lean=True), res["games"], near


def settle(days):
    """Grade finished plays. The scores feed only goes back 3 days."""
    now = ba.now()
    due = [p for p in map(posted, days) if p and not p["result"]
           and timedelta(hours=2) < now - ba.parse_time(p["commence"]) < timedelta(days=3)]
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
                    p["score"] = f"{p['away']} {s[p['away']]:g}, {p['home']} {s[p['home']]:g}"


def add_note(days, name):
    """Put take.txt or news.txt on today's page. One left over from an earlier day is ignored."""
    try:
        with open(os.path.join(HERE, name + ".txt"), encoding="utf-8-sig") as f:
            text = " ".join(x.strip() for x in f if x.strip() and not x.lstrip().startswith("#"))
    except FileNotFoundError:
        return
    days[-1][name] = "" if any(d.get(name) == text for d in days[:-1]) else text[:1200]


def add_injuries(day, now):
    """Refresh the injury lists until the game starts, and remember who was listed first."""
    p = posted(day)
    if not p or ba.parse_time(p["commence"]) <= ba.now():
        return
    found = injuries.fetch(p["sport"], [p["away"], p["home"]])
    if not found:
        return
    p.setdefault("listed", [x["name"] for t in found.values() for g in t.values() for x in g])
    p["injuries"], p["injuries_at"] = found, now.isoformat()


# ---------------------------------------------------------------- the page
def units(p):
    return {"win": ba.to_decimal(p["price"]) - 1, "loss": -1.0}.get(p["result"], 0.0)


def clock(dt):
    return dt.strftime("%I:%M %p").lstrip("0")


def day_name(iso):
    d = datetime.fromisoformat(iso)
    return f"{d:%a, %b} {d.day}"


def headline(p):
    if not p:
        return "No play today"
    return p["bet"][:-3] + " to win" if p["market"] == "h2h" else p["bet"]


def near_misses(day):
    if not day.get("near"):
        return ""
    items = "".join(f"<li><b>{escape(n['bet'])} {ba.fmt(n['price'])}</b> at "
                    f"{escape(BOOK_NAMES.get(n['book'], n['book']))}<br>{escape(n['game'])}. "
                    f"Passed because: {escape(n['why'])}.</li>" for n in day["near"])
    return (f'<div class="near"><h2>Closest to a play</h2><p>These are not picks and '
            f"don't count toward the record.</p><ul>{items}</ul></div>")


def why(day):
    """Plain-English case for the play, built only from the numbers that picked it."""
    p = posted(day)
    book = BOOK_NAMES.get(p["book"], p["book"])
    need = 1 / ba.to_decimal(p["price"])
    points = []
    if p.get("next_best"):
        price, other = p["next_best"].split(" at ")
        mine, theirs = ba.to_decimal(p["price"]), ba.to_decimal(float(price))
        if mine > theirs:
            points.append(("Best price", f"{book} has it at {ba.fmt(p['price'])}. The next best NC book we check is "
                                         f"{BOOK_NAMES.get(other, other)} at {price}."))
    points.append(("The math works", f"At this price it has to win {need:.1%} of the time to break even. Prices at "
                   f"{p['books_compared']} other books say it wins about {p['fair']:.1%}. If that's right, "
                   f"it's worth about ${p['edge'] * 100:.2f} per $100 bet over the long run."))
    if p.get("pinnacle_prob"):
        points.append(("The sharp book agrees", f"Pinnacle, the book pros watch most, makes it {p['pinnacle_prob']:.1%} "
                       "on its own. That still beats the break-even number."))
    if p.get("lean"):
        points.append(("Why it's only a lean", f"We checked {day['games']} games and nothing passed our "
                       f"{ba.MIN_EDGE:.0%} cutoff. This one came closest. An edge this small could just be our "
                       "estimate being a little off."))
    if p.get("cleared"):
        n = p["cleared"]
        points.append(("Why this one", f"We checked {day['games']} games and " + (
            "this was the only bet that passed every test." if n == 1 else
            f"{n} bets passed every test. This one held up best when we used the lower of our two estimates.")))
    risk = f"It still loses about {round((1 - p['fair']) * 100)} times out of 100."
    if not p["text"]:
        risk += " The pick comes from prices only, so read the injury section before you bet."
    points.append(("What could go wrong", risk))
    items = "".join(f"<dt>{t}</dt><dd>{escape(d)}</dd>" for t, d in points)
    return f'<div class="why"><h2>{"Why we lean this way" if p.get("lean") else "Why this is the play"}</h2><dl>{items}</dl></div>'


def players(day):
    """Who's out and who might not play, for both teams."""
    p, news = posted(day), day.get("news")
    body = f'<p class="found"><b>What we found:</b> {escape(news)}</p>' if news else ""
    lists = p.get("injuries")
    if lists:
        first = set(p.get("listed", []))

        def show(group):
            return ", ".join(f"<b>{escape(x['name'])}</b>" + (f" ({escape(x['info'])})" if x["info"] else "")
                             + ("" if x["name"] in first else ' <mark>new</mark>') for x in group)

        cols = ""
        for team, g in lists.items():
            cols += f"<div><h3>{escape(team)}</h3>"
            cols += f"<p><span>Out</span>{show(g['out']) or 'Nobody listed'}</p>"
            cols += f"<p><span>Might not play</span>{show(g['maybe']) or 'Nobody listed'}</p>"
            if g["ir"]:
                cols += (f"<details><summary>{len(g['ir'])} on injured reserve</summary>"
                         f"<p>{show(g['ir'])}</p></details>")
            cols += "</div>"
        at = clock(datetime.fromisoformat(p["injuries_at"]))
        body += (f'<div class="teams">{cols}</div><p class="fine">From ESPN at {at} ET. If a player isn\'t listed, '
                 "ESPN has no injury on him. Some of these, like rest, can be from the last game. Books usually know this too, so it's often already in the price. "
                 "Check again before the game.</p>")
    elif not news:
        college = "ncaa" in p["sport"]
        body = ("<p>" + ("There's no free injury list for college teams, so we can't show one here."
                         if college else "We couldn't load the injury list for this game.")
                + ' Check <a href="https://www.covers.com/sport/basketball/ncaab/injuries">Covers</a> '
                  "or the team's page before you bet.</p>").replace(
                      "basketball/ncaab", "football/ncaaf" if "football" in p["sport"] else "basketball/ncaab")
    return f'<div class="players"><h2>Who\'s out</h2>{body}</div>'


def slims_take(day):
    if not day.get("take"):
        return ""
    return f'<figure class="take"><blockquote>{escape(day["take"])}</blockquote><figcaption>Slim</figcaption></figure>'


def last_result(days):
    """The newest graded play, as a stamp above today's."""
    p = next((posted(d) for d in reversed(days[:-1]) if posted(d)), None)
    if not p or not p["result"]:
        return ""
    kind = "lean" if p.get("lean") else "play"
    return (f'<section class="last"><button class="stamp {p["result"]}" id="stamp" data-key="{escape(p.get("commence", p["bet"]))}" '
            f'aria-label="Last {kind}: {p["result"]}. Press to react">{p["result"]}</button>'
            f"<p><b>Last {kind}: {escape(p['bet'])} {ba.fmt(p['price'])}</b><br>{escape(p.get('score', ''))}</p></section>")


def hero(day):
    p = posted(day)
    checked = f"Prices checked at {clock(datetime.fromisoformat(day['at']))} ET"
    if not p:
        return f"""<section class="play">
  <div><h1 class="mid">No play today</h1>{slims_take(day)}{near_misses(day)}</div>
  <div class="slip"><p class="big">Pass</p>
    <p>We checked {day['games']} games and no price was good enough. Sitting out is free.</p>
    <p class="fine">{checked}</p></div>
</section>"""
    start = ba.parse_time(p["commence"]).astimezone(ET)
    size = "short" if len(p["bet"]) <= 12 else "mid" if len(p["bet"]) <= 24 else "long"
    bet = headline(p)
    text = f'<p class="text">{escape(p["text"])}</p>' if p["text"] else ""
    return f"""<section class="play">
  <div>
    <h1 class="{size}">{escape(bet)}</h1>
    {'<p class="lean"><b>Lean of the day.</b> Not an official play.</p>' if p.get("lean") else ""}
    {slims_take(day)}
    {text}
    {why(day)}
    {players(day)}
  </div>
  <div class="slip">
    <p class="big">{ba.fmt(p['price'])}</p>
    <p class="book">at {escape(BOOK_NAMES.get(p['book'], p['book']))}</p>
    <dl>
      <dt>Game</dt><dd>{escape(p['away'])} at {escape(p['home'])}</dd>
      <dt>Starts</dt><dd>{start:%a} {clock(start)} ET</dd>
      <dt>Bet size</dt><dd>{"No official bet, tracked at 1 unit" if p.get("lean") else "1 unit"}</dd>
      <dt>Skip it if</dt><dd>the price is worse than {ba.fmt(p['worst'])}</dd>
    </dl>
    <p class="count" id="count" data-start="{p['commence']}" aria-live="off"></p>
    <a class="save" href="pick.png" download="slimpickz-{day['date']}.png">Save the pick graphic</a>
    <p class="fine">{checked}</p>
  </div>
</section>"""


def chart(graded):
    """Running profit in units, one step per graded play."""
    if len(graded) < 2:
        return '<p class="soon">The profit chart starts once two plays are graded.</p>'
    pts, total = [["Start", 0.0]], 0.0
    for d in graded:
        total += units(d["play"])
        pts.append([f"{day_name(d['date'])}: {d['play']['bet']}", round(total, 2)])
    vals = [v for _, v in pts]
    pad = (max(vals) - min(vals)) * 0.12 or 1
    top, low = max(vals) + pad, min(vals) - pad

    def x(i):
        return i / (len(pts) - 1) * 100

    def y(v):
        return (top - v) / (top - low) * 100

    line = " ".join(f"{x(i):.2f},{y(v):.2f}" for i, v in enumerate(vals))
    data = escape(json.dumps([[t, v, round(x(i), 2), round(y(v), 2)] for i, (t, v) in enumerate(pts)]))
    return f"""<h3>Profit over time, in units</h3>
<div class="chart" id="chart" data-pts="{data}" role="img" aria-label="Profit over {len(graded)} plays, now {total:+.2f} units. Every result is in the table below.">
<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
<line x1="0" x2="100" y1="{y(0):.2f}" y2="{y(0):.2f}" class="zero"/><polyline points="{line}"/></svg>
<span class="even" style="top:{y(0):.2f}%">Even</span><i id="dot" style="left:100%;top:{y(total):.2f}%"></i>
<p id="tip">Now {total:+.2f} units</p></div>"""


def calculator(total):
    return f"""<div class="calc"><label for="bet">If you bet this much on every play</label>
<p><span class="money">$<input id="bet" type="number" min="1" max="100000" step="1" value="10" inputmode="decimal"></span>
<output id="made" for="bet" data-units="{total:.4f}"></output></p>
<small>Based on the posted prices. Past results don't tell you what happens next.</small></div>"""


def rows_for(days):
    rows = ""
    for d in reversed(days[-60:]):
        p = posted(d)
        res = p["result"]
        shown = f"{res.capitalize()} {units(p):+.2f}" if res in ("win", "loss") else (res or "pending").capitalize()
        where = f" ({escape(p['game'])})" if p["market"] == "totals" else ""
        rows += (f"<tr><td>{day_name(d['date'])}</td><td>{escape(p['bet'])} {ba.fmt(p['price'])}{where}</td>"
                 f'<td class="{res or "pending"}">{shown}</td></tr>')
    return rows


def tally(done):
    w, l, t = (sum(p["result"] == r for p in done) for r in ("win", "loss", "push"))
    return f"{w}-{l}" + (f"-{t}" if t else "") + f", {sum(units(p) for p in done):+.2f} units"


def lean_record(days):
    leans = [d for d in days if not d["play"] and d.get("lean")]
    if not leans:
        return ""
    done = [d["lean"] for d in leans if d["lean"]["result"]]
    return f"""<section class="record leans"><h2>Leans: {tally(done) if done else "no results yet"}</h2>
<p>Kept separate. These don't count toward the official record.</p>
<table><thead><tr><th>Date</th><th>Lean</th><th>Result</th></tr></thead><tbody>{rows_for(leans)}</tbody></table></section>"""


def record(days):
    plays = [d for d in days if d["play"]]
    done = [d["play"] for d in plays if d["play"]["result"]]
    if not plays:
        return """<section class="record"><h2>0-0, first official play coming soon</h2>
<p>Every play gets tracked here, win or lose. The profit chart and bet calculator show up after the first few results.</p></section>"""
    total = sum(units(p) for p in done)
    head = tally(done) if done else "No results yet"
    note = "Every play gets posted here, win or lose."
    if len(done) < 100:
        note += f" {len(done)} graded so far is too few to prove anything."
    return f"""<section class="record"><h2>{head}</h2><p>{note}</p>
{chart([d for d in plays if d["play"]["result"]])}
{calculator(total) if done else ""}
<table><thead><tr><th>Date</th><th>Play</th><th>Result</th></tr></thead><tbody>{rows_for(plays)}</tbody></table></section>"""


CSS = """
:root{--green:#2bff6e;--ink:#12234f;--paper:#fff;--loss:#b3122f;--win:#0a6348}
*{box-sizing:border-box;margin:0}
body{background:var(--green);color:var(--ink);font:500 1.0625rem/1.5 Archivo,Arial,sans-serif}
.wrap{max-width:76rem;margin:auto;padding:1.5rem clamp(1.1rem,4vw,3rem) 3rem}
header{display:flex;align-items:center;gap:clamp(.8rem,2vw,1.6rem)}
header img{width:clamp(4.6rem,11vw,8rem);aspect-ratio:1;border-radius:50%;border:.3rem solid var(--ink);flex:none}
.name{font:400 clamp(2.5rem,8.5vw,6rem)/1 Shrikhand,Impact,sans-serif}
.date{margin-left:auto;font-weight:700;white-space:nowrap}
.last{display:flex;align-items:center;gap:1.4rem;margin-top:1.8rem}
.stamp{font:400 2.6rem/1 'League Gothic',Impact,sans-serif;text-transform:uppercase;padding:.3rem .9rem .2rem;border:.25rem solid;transform:rotate(-5deg);background:var(--paper)}
button.stamp{color:inherit;cursor:pointer}button.stamp.win{color:var(--win)}button.stamp.loss{color:var(--loss)}
button.stamp:focus-visible{outline:3px solid var(--ink);outline-offset:4px}
.take{margin-top:1.8rem;max-width:34rem;background:var(--ink);color:#fff;padding:1.3rem 1.5rem}
.take blockquote{font-size:1.3rem;font-weight:700;line-height:1.35}
.take figcaption{font:400 1.7rem/1 Shrikhand,Impact,sans-serif;color:var(--green);margin-top:.7rem}
.bit{position:fixed;top:-1rem;width:.6rem;height:1rem;z-index:9;pointer-events:none;animation:fall linear forwards}
@keyframes fall{to{transform:translate(var(--x),105vh) rotate(var(--r))}}
@media(prefers-reduced-motion:no-preference){.slip{animation:print 1.5s steps(16) .25s backwards}
.stamp{animation:thump .35s ease-in 1.8s backwards}}
@keyframes print{from{clip-path:inset(0 0 100% 0)}to{clip-path:inset(0)}}
@keyframes thump{from{transform:rotate(-5deg) scale(2.6);opacity:0}}
.why{margin-top:2.4rem;max-width:38rem}.why dl{border:0;margin-top:.6rem}.why dt{font-size:1.0625rem;font-weight:800;border-top:1px solid #12234f55;padding-top:.9rem}.why dd{font-weight:500;border:0;padding-bottom:.9rem}
.players{margin-top:2.4rem;max-width:38rem}.players>p{margin-top:.6rem}.players a{color:inherit;font-weight:700}
.teams{display:grid;grid-template-columns:1fr 1fr;gap:1.5rem 2rem;margin-top:.4rem}.teams h3{margin-top:.6rem;border-bottom:2px solid;padding-bottom:.4rem}
.teams p{margin-top:.7rem}.teams span{display:block;font-size:.875rem}.teams details{margin-top:.8rem}summary{cursor:pointer;font-weight:700}
mark{background:var(--loss);color:#fff;font-size:.8rem;font-weight:700;padding:.05rem .35rem}
.lean{background:var(--paper);display:inline-block;padding:.5rem .9rem;margin-top:1.4rem}.leans{margin-top:1.5rem}
.near{margin-top:3.5rem;max-width:36rem}.near ul{list-style:none;padding:0;margin-top:1rem}.near li{padding:.8rem 0;border-top:1px solid #12234f55}
.count{font-weight:800;font-size:1.25rem;margin-top:1.2rem;font-variant-numeric:tabular-nums}
.save{display:block;margin-top:1rem;background:var(--ink);color:#fff;font-weight:700;text-align:center;text-decoration:none;padding:.8rem}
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
dt{font-size:.875rem;padding-top:.7rem}dd{font-weight:700;padding-bottom:.7rem;border-bottom:1px solid #12234f33}
.fine{font-size:.875rem;margin-top:1.2rem}
.record{background:var(--paper);padding:clamp(1.2rem,3vw,2.2rem)}
h2{font:400 3.2rem/1 'League Gothic',Impact,sans-serif;margin-bottom:.4rem}
h3{font-size:1.0625rem;margin-top:1.8rem}
.soon{margin-top:1rem}
.chart{position:relative;height:14rem;margin:2.4rem .6rem 0 3rem;touch-action:pan-y}
.chart svg{width:100%;height:100%;overflow:visible;display:block}
.chart polyline{fill:none;stroke:var(--ink);stroke-width:2.5;stroke-linejoin:round;vector-effect:non-scaling-stroke}
.zero{stroke:#12234f66;stroke-width:1;vector-effect:non-scaling-stroke}
.even{position:absolute;right:100%;margin-right:.6rem;transform:translateY(-50%);font-size:.875rem}
#dot{position:absolute;width:.8rem;height:.8rem;margin:-.4rem;border-radius:50%;background:var(--ink);box-shadow:0 0 0 2px var(--paper);pointer-events:none}
#tip{position:absolute;left:-3rem;right:-.6rem;bottom:calc(100% + .3rem);font-size:.9375rem;pointer-events:none}
.calc{margin-top:1.8rem;border-top:2px solid;padding-top:1.2rem}
.calc label{font-weight:700}.calc p{display:flex;flex-wrap:wrap;align-items:center;gap:.6rem 1.2rem;margin:.5rem 0}
.money{font:400 2.6rem/1 'League Gothic',Impact,sans-serif}
.money input{font:inherit;color:inherit;width:3.6em;border:0;border-bottom:3px solid;background:none;border-radius:0;padding:0 .1em}
.money input:focus-visible{outline:3px solid;outline-offset:3px}
output{font-weight:700;font-size:1.25rem}
table{width:100%;border-collapse:collapse;margin-top:1.2rem;font-variant-numeric:tabular-nums}
th{text-align:left;font-size:.875rem;font-weight:500}
th,td{padding:.6rem .8rem .6rem 0;border-bottom:1px solid #12234f44}
th:last-child,td:last-child{text-align:right;padding-right:0;white-space:nowrap}
td:first-child{white-space:nowrap}
.win,.loss{font-weight:800}.win{color:var(--win)}.loss{color:var(--loss)}
footer{margin-top:3rem;font-size:.9375rem;max-width:42rem}
footer a{color:inherit}a:focus-visible{outline:3px solid;outline-offset:3px}
.notice{background:var(--ink);color:#fff;padding:.7rem 1rem;margin-top:1rem;font-weight:700}
@media(max-width:50rem){header{flex-wrap:wrap}.date{width:100%;margin:0}.play{grid-template-columns:1fr}.slip{max-width:21rem;width:100%;order:1}.play>div:first-child{display:contents}.teams{grid-template-columns:1fr}.play .why,.play .players,.play .near{order:2;margin-top:0}.play .take,.play .text,.play .lean{margin-top:0}}
"""


def page(days, sample=False):
    day = days[-1]
    fonts = open(os.path.join(HERE, "fonts.css"), encoding="utf-8").read()
    p = posted(day)
    desc = ("Lean: " if p.get("lean") else "") + f"{p['bet']} {ba.fmt(p['price'])}" if p else "No play today"
    banner = '<p class="notice">Sample page. The past results below are made up.</p>' if sample else ""
    logo = graphic.logo_data()
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SlimPickz play of the day</title><meta name="description" content="{escape(desc)}">
<meta property="og:title" content="SlimPickz play of the day"><meta property="og:description" content="{escape(desc)}">
<meta property="og:image" content="{SITE}pick.png?d={day['date']}"><meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="{logo}">
<style>{fonts}{CSS}</style></head><body><div class="wrap">
<header><img src="{logo}" alt="Slim"><p class="name">SlimPickz</p><p class="date">{day_name(day['date'])}</p></header>
{banner}<p class="notice" id="old" hidden>Today's play isn't up yet. This is the last one we posted.</p>
<main>{last_result(days)}{hero(day)}
{record(days)}{lean_record(days)}</main>
<footer><p>One play a day at most, picked by comparing prices across sportsbooks. These are estimates, not guarantees,
and most bettors lose money over time. Never bet what you can't lose. 21+ in North Carolina.
Gambling problem? Call <a href="tel:18004262537">1-800-GAMBLER</a>.</p></footer>
</div><script>
var today=new Date().toLocaleDateString("en-CA",{{timeZone:"America/New_York"}});
if(today>"{day['date']}")document.getElementById("old").hidden=false;
var c=document.getElementById("count");
function tick(){{
  var s=Math.floor((new Date(c.dataset.start)-Date.now())/1000);
  if(s<=0){{c.textContent=s>-10800?"Game is on":"Result posts with the next update";return}}
  var h=Math.floor(s/3600),m=Math.floor(s%3600/60);
  c.textContent="Starts in "+(h?h+"h ":"")+m+"m "+(s%60)+"s";
  setTimeout(tick,1000);
}}
if(c)tick();
var st=document.getElementById("stamp"),calm=matchMedia("(prefers-reduced-motion:reduce)").matches;
function confetti(){{
  if(calm)return;
  for(var i=0;i<70;i++){{
    var b=document.createElement("i");b.className="bit";
    b.style.cssText="left:"+Math.random()*100+"vw;background:"+["#12234f","#fff","#0a6348"][i%3]+";animation-duration:"+(1.8+Math.random()*1.8)+"s;animation-delay:"+Math.random()*.6+"s;--x:"+(Math.random()*160-80)+"px;--r:"+(Math.random()*1400-700)+"deg";
    b.onanimationend=function(){{this.remove()}};document.body.appendChild(b);
  }}
}}
function trombone(){{
  var A=window.AudioContext||window.webkitAudioContext;if(!A)return;
  var a=new A(),t=a.currentTime+.05;
  [[311,.32],[294,.32],[277,.32],[262,1.1]].forEach(function(n,k){{
    var o=a.createOscillator(),g=a.createGain(),f=a.createBiquadFilter();
    o.type="sawtooth";f.type="lowpass";f.frequency.value=1100;o.frequency.setValueAtTime(n[0],t);
    if(k==3)o.frequency.linearRampToValueAtTime(235,t+n[1]);
    g.gain.setValueAtTime(0,t);g.gain.linearRampToValueAtTime(.16,t+.04);g.gain.linearRampToValueAtTime(0,t+n[1]);
    o.connect(f);f.connect(g);g.connect(a.destination);o.start(t);o.stop(t+n[1]);t+=n[1]+.03;
  }});
  setTimeout(function(){{a.close()}},3000);
}}
if(st){{
  var won=st.classList.contains("win"),lost=st.classList.contains("loss");
  st.onclick=function(){{if(won)confetti();if(lost)trombone()}};
  if(won){{
    var seen=false;try{{seen=localStorage.party==st.dataset.key;localStorage.party=st.dataset.key}}catch(e){{}}
    if(!seen)setTimeout(confetti,2100);
  }}
}}
var ch=document.getElementById("chart");
if(ch){{
  var pts=JSON.parse(ch.dataset.pts),dot=document.getElementById("dot"),tip=document.getElementById("tip"),now=tip.textContent;
  function show(p,t){{dot.style.left=p[2]+"%";dot.style.top=p[3]+"%";tip.textContent=t}}
  function sign(v){{return (v<0?"-":"+")+Math.abs(v).toFixed(2)}}
  ch.onpointermove=ch.onpointerdown=function(e){{
    var b=ch.getBoundingClientRect(),i=Math.round((e.clientX-b.left)/b.width*(pts.length-1));
    i=Math.max(0,Math.min(pts.length-1,i));show(pts[i],pts[i][0]+", "+sign(pts[i][1])+" units");
  }};
  ch.onpointerleave=function(){{show(pts[pts.length-1],now)}};
}}
var bet=document.getElementById("bet"),made=document.getElementById("made");
function calc(){{
  var b=parseFloat(bet.value);
  if(!(b>0)){{made.textContent="Enter a bet size";return}}
  var v=Math.round(b*made.dataset.units*100)/100;
  made.textContent=v===0?"You'd be even":"You'd be "+(v>0?"up":"down")+" $"+Math.abs(v).toLocaleString("en-US",{{minimumFractionDigits:2,maximumFractionDigits:2}});
}}
if(bet){{bet.oninput=calc;calc()}}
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
                     "play": x and {**base, "bet": x[0], "price": x[1], "result": x[2], "score": "Kings 68, Rams 74"}})
    tip = (now + timedelta(days=1)).replace(hour=19, minute=0, second=0, microsecond=0)
    days.append({"date": now.date().isoformat(), "at": now.isoformat(), "games": 75, "play": {
        **base, "market": "h2h", "bet": "Drake Bulldogs ML", "pick": "Drake Bulldogs", "price": -172,
        "fair": .6456, "home": "Indiana St Sycamores", "away": "Drake Bulldogs",
        "commence": tip.isoformat(), "result": None,
        "pinnacle_prob": .6406, "next_best": "-190 at betmgm", "cleared": 1},
        "take": "Sample take: this is where you talk your talk."})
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
        now = datetime.now(ET)
        today = now.date().isoformat()
        no_odds = "--no-odds" in sys.argv
        if no_odds and not days:
            raise ba.AgentError("Nothing saved yet. Do a normal run first.")
        if not no_odds:
            settle(days)
        # Once a play is posted it's locked, so a re-run can't swap it out.
        if not no_odds and not (days and days[-1]["date"] == today and posted(days[-1])):
            play, lean, games, near = choose(ba.connect(":memory:"))
            days = [d for d in days if d["date"] != today]
            days.append({"date": today, "at": now.isoformat(), "games": games, "play": play,
                         "lean": lean, "near": near})
        # A take written before today's check waits for it, so it can't land on yesterday's play.
        if days[-1]["date"] == today:
            add_note(days, "take")
            add_note(days, "news")
            add_injuries(days[-1], now)
        with open(HISTORY, "w", encoding="utf-8") as f:
            json.dump(days, f, indent=1)
        p = posted(days[-1])
        print("Lean:" if p and p.get("lean") else "Play:", p["bet"] if p else "none today")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(page(days, sample))
    p = posted(days[-1])
    info = {}
    if p:
        start = ba.parse_time(p["commence"]).astimezone(ET)
        info = {"price": ba.fmt(p["price"]), "book": BOOK_NAMES.get(p["book"], p["book"]),
                "game": f"{p['away']} at {p['home']}", "start": f"{start:%a} {clock(start)} ET", "lean": bool(p.get("lean"))}
    graphic.make(os.path.join(os.path.dirname(OUT), "pick.png"), day_name(days[-1]["date"]), headline(p), **info)
    print("Wrote", OUT)


if __name__ == "__main__":
    try:
        main()
    except ba.AgentError as err:
        sys.exit(f"Error: {err}")
