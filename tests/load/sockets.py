"""N people at once, without browsers: the same pages and graphics, over Streamlit's own socket."""
import sys,time,asyncio,json,random,statistics as st
import websockets,pandas as pd
from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
PORT,NP,NG=sys.argv[1],int(sys.argv[2]),int(sys.argv[3])
import io,urllib.request; U="https://github.com/ayushnair2/Gridiron-Warehouse/releases/download/data-latest/"
m=json.load(urllib.request.urlopen(U+"manifest.json")); g=pd.read_parquet(io.BytesIO(urllib.request.urlopen(U+m["files"]["games"]["file"]).read())); g=g[g.HAS_PLAYS]
pages=[f"games?game={x.GAME_ID}" for x in g.groupby("SEASON").tail(2).itertuples()]+[f"teams?team=BUF&season={y}" for y in range(1999,2027)]+["explorer","compare?pos=QB&p=00-0034857:2024,00-0033873:2023","home?","search?q=top+target+share+2024","search?q=mahomes+third+down+2023","awards","methods","stat-finder","records","defenders","kickers","season","matchups","draft"]*4
S=["src=finder&who=QB&level=game&f=passing_yards.gte.300","src=finder&who=DEF&level=career","src=finder&who=RB&level=season","src=finder&who=K&level=career","src=player&player=00-0033873&season=2023&t=map","src=player&player=00-0034857&season=2024","src=player&player=00-0010346&season=2004&t=trend","src=compare&p=00-0034857:2024,00-0033873:2023","src=game&game=2016_21_NE_ATL","src=game&game=2012_11_JAX_HOU","src=leaders&pos=QB&season=2025&t=scatter","src=teams&season=1999&t=scatter","src=awards&award=MVP","src=projections&pos=QB","src=defenders&season=2021&group=DL&by=sacks","src=defender&player=00-0033868&season=2025","src=kickers&season=2024&by=fg_pct","src=season&season=2025","src=draft&season=2017","src=search&q=most+passing+yards+2024"]
gfx=[f"studio?{s}&size={z}&mode={k}" for s in S for z in ("story","wide","square") for k in ("dark","light")]
random.Random(1).shuffle(pages); random.Random(1).shuffle(gfx)
T={"page":[],"graphic":[]}; bad=[]
async def visit(kind,u):
    p,_,q=u.partition("?"); b=BackMsg(); b.rerun_script.query_string=q; b.rerun_script.page_name=p
    t=time.time()
    async with websockets.connect(f"ws://127.0.0.1:{PORT}/_stcore/stream",max_size=None,subprotocols=["streamlit"],open_timeout=60) as w:
        await w.send(b.SerializeToString()); n=0
        while True:
            f=ForwardMsg(); f.ParseFromString(await asyncio.wait_for(w.recv(),60)); n+=1
            if f.WhichOneof("type")=="delta" and f.delta.WhichOneof("type")=="new_element" and f.delta.new_element.WhichOneof("type")=="exception": bad.append((u,f.delta.new_element.exception.message[:80]))
            if f.WhichOneof("type")=="script_finished": break
    T[kind].append(time.time()-t); return n
async def person(kind,q):
    while q:
        u=q.pop()
        try: await visit(kind,u)
        except Exception as e: bad.append((u,repr(e)[:80]))
async def main():
    print("one alone:",{u:round((await visit("page",u),T["page"].pop())[1],2) for u in ("home?","teams","explorer")}); T["page"].clear()
    t=time.time(); n=len(pages)+len(gfx); await asyncio.gather(*[person("page",pages) for _ in range(NP)],*[person("graphic",gfx) for _ in range(NG)]); d=time.time()-t
    for k,v in T.items():
        if v: v.sort(); print(f"{k}: n={len(v)} median {st.median(v):.2f} p95 {v[int(.95*len(v))]:.2f} max {v[-1]:.2f}")
    print(f"{NP}+{NG} people, {n} opened in {d:.0f}s = {n/d:.1f}/s, failed {len(bad)}",bad[:4])
asyncio.run(main())
