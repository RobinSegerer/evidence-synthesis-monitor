"""OpenAlex data acquisition, deliberately independent of Streamlit and models."""
import argparse, hashlib, json, os, time, re
from pathlib import Path
import requests
from storage import Store,ROOT
from taxonomy import TERMS,CORE,SEARCH_TERMS,VERSION,EXCLUDE
from affiliations import FOCUS, combine_mappings
COUNTRIES='AT BE CH CZ DE FR HU IE LI LU MC NL PL SK SI GB'.split()

def sid(x): return str(x or '').rstrip('/').split('/')[-1]
class CollectionLimit(RuntimeError):
    """A safe stopping point; unfinished institution-year cells must not be stored."""

class API:
    def __init__(self,limit=1000,pause=.25,key=None,max_seconds=None):
        self.key=key if key is not None else os.getenv('OPENALEX_API_KEY','')
        self.limit=int(limit); self.pause=pause; self.calls=0; self.cost_usd=0.; self.cost_reported=0
        self.deadline=time.monotonic()+max_seconds if max_seconds is not None else None
        if not self.key: raise RuntimeError('OPENALEX_API_KEY fehlt.')
        self.session=requests.Session(); self.last=0
    def remaining(self):
        return self.deadline-time.monotonic() if self.deadline is not None else float('inf')
    def wait(self,seconds):
        if seconds>=self.remaining(): raise CollectionLimit('Zeitlimit erreicht. Abgeschlossene Zellen bleiben gespeichert.')
        time.sleep(max(0,seconds))
    def get(self,endpoint,params):
        for attempt in range(6):
            if self.calls>=self.limit: raise CollectionLimit('Request-Limit erreicht. Abgeschlossene Zellen bleiben gespeichert.')
            if self.remaining()<=1: raise CollectionLimit('Zeitlimit erreicht. Abgeschlossene Zellen bleiben gespeichert.')
            self.wait(max(0,self.pause-(time.monotonic()-self.last)))
            self.calls+=1
            callback=getattr(self,'on_request',None)
            if callback:
                f=params.get('filter','')
                phase='Review-Titel abrufen' if 'title.search:' in f else 'Subfields gruppieren' if params.get('group_by') else 'Publikations-IDs für Deduplikation abrufen' if params.get('select')=='id,primary_topic' else 'Gesamtpublikationen zählen'
                callback(phase,self.calls)
            try:
                r=self.session.get('https://api.openalex.org/'+endpoint,params={**params,'api_key':self.key},timeout=max(1,min(90,self.remaining())))
            except requests.RequestException:
                self.last=time.monotonic()
                if attempt==5: raise RuntimeError('OpenAlex Netzwerkfehler') from None
                self.wait(2**attempt); continue
            self.last=time.monotonic()
            if r.status_code==429 or r.status_code>=500:
                try: delay=float(r.headers.get('Retry-After',2**attempt))
                except ValueError: delay=2**attempt
                if delay>90: raise CollectionLimit('API-Limit; später fortsetzen.')
                self.wait(max(delay,2**attempt)); continue
            if not r.ok: raise RuntimeError(f'OpenAlex HTTP {r.status_code}; Endpoint {endpoint}. Filter/Key/Budget prüfen.')
            d=r.json()
            if d.get('timed_out') or d.get('meta',{}).get('timed_out'): raise RuntimeError('OpenAlex meldet Timeout; keine Speicherung.')
            cost=d.get('meta',{}).get('cost_usd')
            if isinstance(cost,(int,float)) and cost>=0:
                self.cost_usd+=cost; self.cost_reported+=1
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

OR_LIMIT=100

def affiliation_ids(cfg,iid):
    return sorted(set([iid,*cfg['extra_affiliations'].get(iid,[])]))

def filters(cfg,iid,year,aff=None):
    aff=affiliation_ids(cfg,iid) if aff is None else sorted(set(aff))
    if not aff or len(aff)>OR_LIMIT:
        raise ValueError('OpenAlex-OR-Filter muss 1 bis 100 Institutions-IDs enthalten.')
    f=[f"primary_topic.field.id:{cfg['field_id']}", 'type:article|review','primary_location.source.type:journal',f'publication_year:{year}', 'authorships.institutions.id:'+'|'.join(aff)]
    if cfg['language']!='all': f.append('language:'+cfg['language'])
    return ','.join(f)

def get_slice(api,cfg,iid,year):
    aff=affiliation_ids(cfg,iid)
    batches=[filters(cfg,iid,year,aff[k:k+OR_LIMIT]) for k in range(0,len(aff),OR_LIMIT)]
    universe=None
    if len(batches)==1:
        f=batches[0]
        n=int(api.get('works',{'filter':f,'per_page':1,'select':'id'})['meta']['count'])
        if n==0: return dict(n=0,subfields={},works=[])
        d=api.get('works',{'filter':f,'group_by':'primary_topic.subfield.id','per_page':100})
        sub={sid(g['key']):int(g['count']) for g in d['group_by']}
        if sum(sub.values())!=n: raise RuntimeError(f'Subfield-Gruppen inkonsistent bei {iid}/{year}: {sum(sub.values())} != {n}')
    else:
        # Never sum overlapping group counts: deduplicate the entire denominator.
        universe={}
        for f in batches:
            for w in api.pages('works',{'filter':f,'select':'id,primary_topic'}):
                wid=sid(w['id']); topic=w.get('primary_topic') or {}; sf=sid((topic.get('subfield') or {}).get('id'))
                if not wid or not sf: raise RuntimeError('Publikation ohne ID oder Subfield; keine Speicherung.')
                if wid in universe and universe[wid]!=sf: raise RuntimeError('Inkonsistentes Subfield in Teilabfragen; keine Speicherung.')
                universe[wid]=sf
        n=len(universe); sub={}
        for sf in universe.values(): sub[sf]=sub.get(sf,0)+1
        if n==0: return dict(n=0,subfields={},works=[])
    terms=cfg['search_terms']; byid={}; aff=set(aff)
    for f in batches:
        for k in range(0,len(terms),35):
            query='|'.join(terms[k:k+35])
            for w in api.pages('works',{'filter':f+',title.search:'+query,'select':'id,display_name,doi,publication_year,primary_topic,authorships,open_access,type,language'}):
                wid=sid(w['id']); topic=w.get('primary_topic') or {}; sf=sid((topic.get('subfield') or {}).get('id'))
                if universe is not None and (wid not in universe or universe[wid]!=sf):
                    raise RuntimeError('Kandidat nicht im deduplizierten Nenner; keine Speicherung.')
                auth=w.get('authorships') or []
                def matched(a): return any(sid(v.get('id')) in aff for v in a.get('institutions',[]))
                byid[wid]=dict(id=wid,title=w.get('display_name') or '',doi=w.get('doi'),subfield=sf or 'unknown',language=w.get('language'),type=w.get('type'),oa=(w.get('open_access') or {}).get('is_oa'),first=any(a.get('author_position')=='first' and matched(a) for a in auth),corresponding=any(a.get('is_corresponding') and matched(a) for a in auth),corresponding_reported=any(a.get('is_corresponding') for a in auth))
    if len(byid)>n: raise RuntimeError('Kandidatenzahl grösser als Nenner; keine Speicherung.')
    if any(w['subfield'] not in sub for w in byid.values()): raise RuntimeError('Kandidat ohne passende Subfield-Gruppe.')
    return dict(n=n,subfields=sub,works=list(byid.values()))

def make_config(field,start,end,countries,language='en',min_all_works=5000,pilot=0,extra=None,include=None,exclude=None,snapshot='v1',allow_shared=False):
    if not 1900<=int(start)<=int(end)<=2100: raise ValueError('Ungültige Jahre')
    if not countries or any(not re.fullmatch(r'[A-Z]{2}',x) for x in countries): raise ValueError('Ungültige Ländercodes')
    if language not in ('en','all'): raise ValueError('Sprache muss en oder all sein.')
    if int(field)<1 or int(min_all_works)<1 or int(pilot)<0: raise ValueError('Ungültige Konfiguration')
    extra=extra or {}; include=include or []; exclude=exclude or []
    valid_id=lambda i: isinstance(i,str) and bool(re.fullmatch(r'I\d+',i))
    if not isinstance(extra,dict) or any(not valid_id(k) or not isinstance(v,list) or not all(valid_id(i) for i in v) for k,v in extra.items()):
        raise ValueError('Klinikzuordnung muss ein JSON-Objekt mit OpenAlex-Institutionen-IDs sein.')
    if not all(valid_id(i) for i in [*include,*exclude]): raise ValueError('Ungültige Institutionen-ID.')
    if not allow_shared: combine_mappings({},extra)
    search=sorted(set(SEARCH_TERMS+['review','meta-analysis','meta analyses','meta-analysis','metaanalyse']))
    return dict(field_id=int(field),start=int(start),end=int(end),countries=sorted(set(countries)),language=language,min_all_works=int(min_all_works),pilot=int(pilot),extra_affiliations={k:sorted(set(v)) for k,v in extra.items()},include=sorted(set(include)),exclude=sorted(set(exclude)),snapshot=str(snapshot),taxonomy_version=VERSION,search_terms=search,filter_version=2)

def get_or_create_dataset(store,api,cfg,universe=None):
    ident=hashlib.sha256(json.dumps(cfg,sort_keys=True).encode()).hexdigest()[:16]
    existing=next((d for d in store.datasets() if d['id']==ident),None)
    if existing: return existing
    children={i for ids in cfg['extra_affiliations'].values() for i in ids}
    if universe is None:
        inst=institutions(api,cfg['countries'],cfg['min_all_works'],cfg['include'],sorted(set(cfg['exclude'])|children))
    else:
        inst=list(universe)
        if cfg['include'] or cfg['exclude']: raise ValueError('CWTS-Universitätsliste ist fest; keine manuellen Einschluss-/Ausschluss-IDs.')
    if cfg['pilot']:
        inst=sorted(inst,key=lambda i:(i['id'] not in FOCUS,i['id']))[:cfg['pilot']]
    if not inst: raise RuntimeError('Keine Institutionen gefunden.')
    store.put_dataset(ident,cfg,inst)
    return next(d for d in store.datasets() if d['id']==ident)

def pending_cells(store,dataset):
    cfg=dataset['config']; done=store.done(dataset['id'])
    # Year-major order within each institution preserves a completely usable institution first.
    return [(i,y) for i in dataset['institutions'] for y in range(cfg['start'],cfg['end']+1) if (i['id'],y) not in done]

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
        extra=json.loads(a.affiliations.read_text()) if a.affiliations else {}
        cfg=make_config(a.field,a.start,a.end,a.countries,a.language,a.min_all_works,a.pilot,extra,a.include,a.exclude,a.snapshot)
        d=get_or_create_dataset(store,api,cfg)
        inst,id=d['institutions'],d['id']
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
