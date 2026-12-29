import json,urllib.request
B="https://site.api.espn.com/apis/site/v2/sports/"
def get(u):
    try:
        with urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"slimpickz"}),timeout=20) as r: return json.load(r)
    except Exception as e: return {"err":repr(e)}
for l in ("football/nfl","football/college-football","basketball/nba","basketball/mens-college-basketball","hockey/nhl"):
    d=get(B+l+"/injuries"); t=d.get("injuries",[])
    print("=====",l,d.get("err"),list(d),"teams",len(t),"players",sum(len(x.get("injuries",[])) for x in t))
    if t:
        print("team names",[x.get("displayName") for x in t][:40]); i=t[0]["injuries"][0] if t[0].get("injuries") else {}
        a=i.pop("athlete",{}); print(json.dumps(i)[:900]); print({k:a.get(k) for k in ("displayName","position")} if a else None)
        print("statuses",sorted({i.get("status") for x in t for i in x.get("injuries",[])}, key=str))
    s=get(B+l+"/scoreboard?limit=300"+("&groups=50" if "mens-college" in l else "")); ev=s.get("events",[]); print("games",len(ev))
    for e in ev[:1]:
        c=e["competitions"][0]; print(e["id"],e["date"],[x["team"].get("displayName") for x in c["competitors"]])
        m=get(B+l+"/summary?event="+e["id"]); print("summary keys",list(m)); print("sum inj",json.dumps(m.get("injuries"))[:700])
