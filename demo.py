"""Deterministic fictional data; never stored in the empirical database."""
import numpy as np

def demo():
    rng=np.random.default_rng(340); inst=[dict(id=f'D{i}',name=f'Demo-Institution {i+1:02d}',country=['CH','DE','FR','GB','NL'][i%5]) for i in range(24)]
    cfg=dict(field_id=32,start=2015,end=2025,language='en',pilot=0,snapshot='DEMO')
    ds=dict(id='DEMO',config=cfg,institutions=inst,created='synthetisch'); slices=[]
    for i,institution in enumerate(inst):
        size=rng.uniform(30,450); rate=rng.uniform(.012,.12); mix=rng.uniform(.1,.9)
        for year in range(2015,2026):
            n=int(size*(1+.04*(year-2015))); sf={'3201':int(n*mix),'3202':n-int(n*mix)}; works=[]
            for s,N in sf.items():
                k=rng.binomial(N,min(rate*(1+.05*(year-2015))*(1.4 if s=='3201' else .7),.5))
                for j in range(k):
                    t=rng.choice(['A systematic review','A meta-analysis','A systematic review and meta-analysis','A scoping review'],p=[.35,.30,.25,.10]); works.append(dict(id=f'{i}-{year}-{s}-{j}',title=t,doi=None,subfield=s,oa=True,first=True,corresponding=False,corresponding_reported=False))
            slices.append(dict(institution=institution['id'],year=year,n=n,subfields=sf,works=works))
    return ds,slices
