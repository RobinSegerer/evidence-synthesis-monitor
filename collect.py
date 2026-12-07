"""OpenAlex data acquisition, deliberately independent of Streamlit and models."""
import argparse, hashlib, json, os, time, re
from pathlib import Path
import requests
from storage import Store,ROOT
from taxonomy import TERMS,CORE,SEARCH_TERMS,VERSION,EXCLUDE
COUNTRIES='AT BE CH CZ DE FR HU IE LI LU MC NL PL SK SI GB'.split()

def sid(x): return str(x or '').rstrip('/').split('/')[-1]
class API:
    def __init__(self,limit=1000,pause=.25):
        self.key=os.getenv('OPENALEX_API_KEY',''); self.limit=limit; self.pause=pause; self.calls=0
        if not self.key: raise RuntimeError('OPENALEX_API_KEY in .env setzen.')
        self.session=requests.Session(); self.last=0
    def get(self,endpoint,params):
        for attempt in range(6):
            if self.calls>=self.limit: raise RuntimeError('Request-Budget erreicht. Erneut starten; abgeschlossene Zellen bleiben gespeichert.')
            time.sleep(max(0,self.pause-(time.monotonic()-self.last))); self.calls+=1
            try: r=self.session.get('https://api.openalex.org/'+endpoint,params={**params,'api_key':self.key},timeout=90)
            except requests.RequestException:
                if attempt==5: raise RuntimeError('OpenAlex Netzwerkfehler') from None
                time.sleep(2**attempt); continue
            self.last=time.monotonic()
            if r.status_code==429 or r.status_code>=500:
                try: delay=float(r.headers.get('Retry-After',2**attempt))
                except ValueError: delay=2**attempt
                if delay>90: raise RuntimeError('API-Limit; später fortsetzen.')
                time.sleep(max(delay,2**attempt)); continue
            if not r.ok: raise RuntimeError(f'OpenAlex HTTP {r.status_code}; Endpoint {endpoint}. Filter/Key/Budget prüfen.')
            d=r.json()
            if d.get('timed_out') or d.get('meta',{}).get('timed_out'): raise RuntimeError('OpenAlex meldet Timeout; keine Speicherung.')
            return d
        raise RuntimeError('API-Retries erschöpft.')
    def pages(self,endpoint,params):
        cursor='*'; seen=set(); observed=0; ids=set(); total=None
        while cursor:
            if cursor in seen: raise RuntimeError('Cursor wiederholt.')
            seen.add(cursor)
            d=self.get(endpoint,{**params,'per_page':100,'cursor':cursor})
            if total is None: total=int(d['meta']['count'])
            for row in d['results']:
                key=row.get('id')
                if key in ids: raise RuntimeError('Doppelte ID in Cursorabfrage; erneut versuchen.')
                ids.add(key); observed+=1; yield row
            cursor=d['meta'].get('next_cursor')
            if not d['results']: break
        if total!=observed: raise RuntimeError(f'Unvollständige Cursorabfrage: {observed}/{total}.')

def catalog(api): return api.get('fields',{'per_page':100,'select':'id,display_name'})['results']
def institutions(api,countries,min_works,include,exclude):
    rows=list(api.pages('institutions',{'filter':'type:education,country_code:'+'|'.join(countries)+f',works_count:>{min_works-1}','select':'id,display_name,country_code,ror,works_count'}))
    byid={sid(x['id']):x for x in rows}
    for i in include:
        if i not in byid: byid[i]=api.get('institutions/'+i,{})
    return sorted([dict(id=i,name=x['display_name'],country=x.get('country_code'),ror=x.get('ror')) for i,x in byid.items() if i not in exclude],key=lambda x:x['id'])

def filters(cfg,iid,year):
    aff=sorted(set([iid,*cfg['extra_affiliations'].get(iid,[])]))
    f=[f"primary_topic.field.id:{cfg['field_id']}", 'type:article|review','primary_location.source.type:journal',f'publication_year:{year}', 'authorships.institutions.id:'+'|'.join(aff)]
    if cfg['language']!='all': f.append('language:'+cfg['language'])
    return ','.join(f)

def get_slice(api,cfg,iid,year):
    f=filters(cfg,iid,year)
    n=int(api.get('works',{'filter':f,'per_page':1,'select':'id'})['meta']['count'])
    if n==0: return dict(n=0,subfields={},works=[])
    d=api.get('works',{'filter':f,'group_by':'primary_topic.subfield.id','per_page':100})
    sub={sid(g['key']):int(g['count']) for g in d['group_by']}
    if sum(sub.values())!=n: raise RuntimeError(f'Subfield-Gruppen inkonsistent bei {iid}/{year}: {sum(sub.values())} != {n}')
    terms=cfg['search_terms']; byid={}
    for k in range(0,len(terms),35):
        query='|'.join(terms[k:k+35])
        for w in api.pages('works',{'filter':f+',title.search:'+query,'select':'id,display_name,doi,publication_year,primary_topic,authorships,open_access,type,language'}):
            wid=sid(w['id']); topic=w.get('primary_topic') or {}; sf=sid((topic.get('subfield') or {}).get('id'))
            aff=set([iid,*cfg['extra_affiliations'].get(iid,[])])
            auth=w.get('authorships') or []
            def matched(a): return any(sid(v.get('id')) in aff for v in a.get('institutions',[]))
            byid[wid]=dict(id=wid,title=w.get('display_name') or '',doi=w.get('doi'),subfield=sf or 'unknown',language=w.get('language'),type=w.get('type'),oa=(w.get('open_access') or {}).get('is_oa'),first=any(a.get('author_position')=='first' and matched(a) for a in auth),corresponding=any(a.get('is_corresponding') and matched(a) for a in auth),corresponding_reported=any(a.get('is_corresponding') for a in auth))
    if len(byid)>n: raise RuntimeError('Kandidatenzahl grösser als Nenner; keine Speicherung.')
    if any(w['subfield'] not in sub for w in byid.values()): raise RuntimeError('Kandidat ohne passende Subfield-Gruppe.')
    return dict(n=n,subfields=sub,works=list(byid.values()))

def main():
    p=argparse.ArgumentParser(); p.add_argument('--list-fields',action='store_true'); p.add_argument('--field',type=int,default=32); p.add_argument('--start',type=int,default=2015); p.add_argument('--end',type=int,default=2025); p.add_argument('--countries',nargs='+',default=COUNTRIES); p.add_argument('--language',default='en'); p.add_argument('--min-all-works',type=int,default=5000); p.add_argument('--pilot',type=int,default=0); p.add_argument('--max-requests',type=int,default=1000); p.add_argument('--affiliations',type=Path); p.add_argument('--include',nargs='*',default=[]); p.add_argument('--exclude',nargs='*',default=[]); p.add_argument('--snapshot',default='v1'); p.add_argument('--resume'); a=p.parse_args()
    api=API(a.max_requests)
    if a.list_fields:
        for f in catalog(api): print(sid(f['id']),f['display_name'])
        return
    store=Store()
    if a.resume:
        d=next((d for d in store.datasets() if d['id']==a.resume),None)
        if not d: raise RuntimeError('Dataset nicht gefunden.')
        cfg,inst,id=d['config'],d['institutions'],d['id']
    else:
        if not 1900<=a.start<=a.end<=2100: p.error('Ungültige Jahre')
        extra=json.loads(a.affiliations.read_text()) if a.affiliations else {}
        search=sorted(set(SEARCH_TERMS+['review','meta-analysis','meta analyses','meta-analysis','metaanalyse']))
        cfg=dict(field_id=a.field,start=a.start,end=a.end,countries=sorted(set(a.countries)),language=a.language,min_all_works=a.min_all_works,pilot=a.pilot,extra_affiliations=extra,include=sorted(a.include),exclude=sorted(a.exclude),snapshot=a.snapshot,taxonomy_version=VERSION,search_terms=search,filter_version=1)
        id=hashlib.sha256(json.dumps(cfg,sort_keys=True).encode()).hexdigest()[:16]
        existing=next((d for d in store.datasets() if d['id']==id),None)
        if existing: inst=existing['institutions']
        else:
            inst=institutions(api,cfg['countries'],a.min_all_works,a.include,a.exclude)
            if a.pilot: inst=inst[:a.pilot]
            if not inst: raise RuntimeError('Keine Institutionen gefunden.')
            store.put_dataset(id,cfg,inst)
    print('Dataset',id,flush=True); done=store.done(id); total=len(inst)*(cfg['end']-cfg['start']+1)
    for i in inst:
        for y in range(cfg['start'],cfg['end']+1):
            if (i['id'],y) in done: continue
            payload=get_slice(api,cfg,i['id'],y); store.put_slice(id,i['id'],y,payload); done.add((i['id'],y))
            print(f"{len(done)}/{total}: {i['name']} {y}; N={payload['n']}, Kandidaten={len(payload['works'])}, neue Requests={api.calls}",flush=True)
    print('Fertig',id)
if __name__=='__main__':
    try: main()
    except RuntimeError as e: raise SystemExit(str(e)) from None
