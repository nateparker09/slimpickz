import json,injuries as I
for s,t in (("basketball_nba",["Los Angeles Clippers","Golden State Warriors"]),("americanfootball_nfl",["Carolina Panthers","Detroit Lions"]),("icehockey_nhl",["St Louis Blues","Montréal Canadiens"]),("icehockey_nhl",["Utah Mammoth","Vegas Golden Knights"])):
    print("DATA"+json.dumps([s,I.fetch(s,t)]))
