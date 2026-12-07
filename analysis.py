"""Descriptive counts, field/year standardisation, and negative-binomial benchmarking."""
import numpy as np
import pandas as pd
from scipy.stats import norm, nbinom, poisson
import statsmodels.api as sm
from statsmodels.stats.proportion import proportion_confint
from taxonomy import classify

METRICS=['all_syntheses','sr','ma','scoping','sr_only','ma_only','both','other']
LABELS={'all_syntheses':'Alle erkannten Evidenzsynthesen','sr':'Systematic Reviews (inkl. beide)','ma':'Meta-Analysen (inkl. beide)','scoping':'Scoping Reviews','sr_only':'Nur SR-Label','ma_only':'Nur MA-Label','both':'Beide Labels','other':'Sonstige Synthesen (ohne SR/MA-Label)'}

def flags_for(title):
    f=classify(title)
    if not f['is_synthesis']: return None
    sr,ma=f['systematic_review'],f['meta_analysis']
    return dict(all_syntheses=1,sr=int(sr),ma=int(ma),scoping=int(f['scoping_review']),sr_only=int(sr and not ma),ma_only=int(ma and not sr),both=int(sr and ma),other=int(not sr and not ma))

def prepare(dataset,slices,minimum=100):
    cfg=dataset['config']; years=set(range(cfg['start'],cfg['end']+1)); inst={i['id']:i for i in dataset['institutions']}
    available={i:set() for i in inst}
    for r in slices: available[r['institution']].add(r['year'])
    complete={i for i,v in available.items() if v==years}
    counts={i:sum(r['n'] for r in slices if r['institution']==i) for i in complete}
    keep={i for i,n in counts.items() if n>=minimum}
    rows=[]; works=[]
    for r in slices:
        iid=r['institution']; y=r['year']
        if iid not in keep: continue
        sub={s:dict(institution=iid,name=inst[iid]['name'],country=inst[iid]['country'],year=y,subfield=s,n=n,**{m:0 for m in METRICS}) for s,n in r['subfields'].items()}
        if sum(x['n'] for x in sub.values())!=r['n']: raise ValueError('Nenner inkonsistent')
        if not sub: sub={'unknown':dict(institution=iid,name=inst[iid]['name'],country=inst[iid]['country'],year=y,subfield='unknown',n=0,**{m:0 for m in METRICS})}
        ids=set()
        for w in r['works']:
            if w['id'] in ids: raise ValueError('Doppelte Work-ID')
            ids.add(w['id']); f=flags_for(w['title'])
            if f is None: continue
            target=sub[w['subfield']]
            for m,v in f.items(): target[m]+=v
            works.append(dict(institution=iid,name=inst[iid]['name'],country=inst[iid]['country'],year=y,**w,**f))
        for row in sub.values():
            if not 0<=row['all_syntheses']<=row['n']: raise ValueError('Synthesen > Publikationen')
            rows.append(row)
    cols=['institution','name','country','year','subfield','n',*METRICS]
    return pd.DataFrame(rows,columns=cols),pd.DataFrame(works),dict(complete=len(complete),included=len(keep),total=len(inst),missing=len(inst)-len(complete))

def aggregate(df,keys):
    a=df.groupby(keys,dropna=False)[['n',*METRICS]].sum().reset_index()
    return add_indicators(a)

def divide(a,b):
    return np.divide(a,b,out=np.full(len(a),np.nan),where=np.asarray(b)>0)

def add_indicators(a):
    a=a.copy()
    for m in METRICS: a[m+'_pct']=100*divide(a[m],a.n)
    a['ma_minus_sr_pp']=a.ma_pct-a.sr_pct
    a['ma_sr_ratio']=divide(a.ma,a.sr)
    a['sr_among_ma_pct']=100*divide(a.both,a.ma)
    a['ma_among_sr_pct']=100*divide(a.both,a.sr)
    a['overlap_pct']=100*divide(a.both,a.sr_only+a.ma_only+a.both)
    a['discordance_pct']=100*divide(a.ma_only-a.sr_only,a.ma_only+a.sr_only)
    lo=np.full(len(a),np.nan); hi=lo.copy(); mask=a.ma>0
    if mask.any(): lo[mask],hi[mask]=proportion_confint(a.loc[mask,'both'],a.loc[mask,'ma'],method='wilson')
    a['sr_among_ma_low']=100*lo; a['sr_among_ma_high']=100*hi
    return a

def normalized(df):
    # Reference = included institutions in same field-year-subfield; full counting, includes target.
    ref=df.groupby(['year','subfield'])[['n',*METRICS]].transform('sum')
    tmp=df[['institution','name','country','n',*METRICS]].copy()
    for m in METRICS: tmp['exp_'+m]=df.n*divide(ref[m],ref.n); tmp['exp_'+m]=tmp['exp_'+m].fillna(0)
    a=tmp.groupby(['institution','name','country']).sum().reset_index()
    a=add_indicators(a)
    for m in METRICS: a['oe_'+m]=divide(a[m],a['exp_'+m])
    a['norm_gap']=a.oe_ma-a.oe_sr
    a['expected_gap_pp']=100*divide(a.exp_ma-a.exp_sr,a.n)
    a['adjusted_gap_pp']=a.ma_minus_sr_pp-a.expected_gap_pp
    return a

def fit_nb(data,metric):
    d=data.loc[data.n>0].copy(); y=d[metric].to_numpy(float); x=np.log(d.n.to_numpy(float)); center=x.mean(); X=np.column_stack([np.ones(len(x)),x-center])
    if len(y)<8 or len(set(x))<2 or y.sum()==0: raise ValueError('Zu wenig Variation für Modell (mind. 8 Institutionen).')
    model=sm.NegativeBinomial(y,X,loglike_method='nb2').fit(disp=False,maxiter=300)
    alpha=float(model.params[-1]); converged=model.mle_retvals.get('converged',False)
    if not converged or not np.isfinite(model.cov_params()).all() or alpha<=0: raise ValueError('NB2-Schätzung nicht stabil; deskriptive Indikatoren verwenden.')
    beta=model.params[:2]; cov=np.asarray(model.cov_params())[:2,:2]
    mu=np.exp(X@beta); dist=nbinom(1/alpha,1/(1+alpha*mu))
    p=dist.cdf(y-1)+.5*dist.pmf(y); d['mid_quantile']=norm.ppf(np.clip(p,1e-12,1-1e-12)); d['expected']=mu; d['oe']=y/mu
    d['prediction_low']=dist.ppf(.025); d['prediction_high']=dist.ppf(.975)
    gx=np.geomspace(d.n.min(),d.n.max(),250); G=np.column_stack([np.ones(len(gx)),np.log(gx)-center]); eta=G@beta; m=np.exp(eta); se=np.sqrt(np.maximum(np.einsum('ij,jk,ik->i',G,cov,G),0)); gd=nbinom(1/alpha,1/(1+alpha*m))
    curve=pd.DataFrame(dict(n=gx,expected=m,ci_low=np.exp(eta-1.96*se),ci_high=np.exp(eta+1.96*se),pi_low=gd.ppf(.025),pi_high=gd.ppf(.975)))
    slope_se=np.sqrt(cov[1,1]); stats=dict(alpha=alpha,slope=float(beta[1]),slope_low=float(beta[1]-1.96*slope_se),slope_high=float(beta[1]+1.96*slope_se),p_proportional=float(2*norm.sf(abs((beta[1]-1)/slope_se))))
    return d,curve,stats
