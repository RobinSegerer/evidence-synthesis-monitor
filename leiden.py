"""Versioned CWTS Leiden 2026 institutional universe for Full Counting."""
import csv, hashlib, io, re, zipfile
import requests

SOURCE='https://zenodo.org/records/23598555/files/cwts_leiden_ranking_open_edition_2026.zip?download=1'
DOI='10.5281/zenodo.23598555'
VERSION='cwts-2026-full-count-v1'
MAX_BYTES=32*1024*1024

class RangeFile(io.RawIOBase):
    """Seekable HTTP reader; refuse servers ignoring Range (never fetch the whole ZIP)."""
    def __init__(self,url=SOURCE):
        self.session=requests.Session()
        self.url=url; self.pos=0; self.used=0
        try:
            with self.session.get(url,headers={'Range':'bytes=0-0','Accept-Encoding':'identity'},stream=True,timeout=(10,30)) as r:
                match=re.fullmatch(r'bytes 0-0/(\d+)',r.headers.get('Content-Range',''))
                if r.status_code!=206 or not match: raise ValueError('Zenodo unterstützt hier keinen gezielten Teilabruf.')
                self.size=int(match[1])
        except Exception:
            self.session.close(); raise
    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos
    def seek(self,offset,whence=0):
        self.pos=offset if whence==0 else self.pos+offset if whence==1 else self.size+offset
        if self.pos<0: raise ValueError('Negative seek')
        return self.pos
    def read(self,n=-1):
        n=self.size-self.pos if n<0 else min(n,self.size-self.pos)
        if n<=0:return b''
        if self.used+n>MAX_BYTES: raise ValueError('Teilabruf überschreitet 32 MB; bitte Tabellen separat hochladen.')
        end=self.pos+n-1
        with self.session.get(self.url,headers={'Range':f'bytes={self.pos}-{end}','Accept-Encoding':'identity'},stream=True,timeout=(10,40)) as r:
            if r.status_code!=206 or r.headers.get('Content-Range')!=f'bytes {self.pos}-{end}/{self.size}': raise ValueError('Ungültiger Zenodo-Teilabruf.')
            parts=[]; count=0
            for chunk in r.iter_content(65536):
                count+=len(chunk)
                if count>n: raise ValueError('Unerwartet grosse Antwort.')
                parts.append(chunk)
            if count!=n: raise ValueError('Unvollständiger Teilabruf.')
        self.used+=n; self.pos+=n
        return b''.join(parts)
    def close(self):
        self.session.close()
        super().close()

def get_tables():
    with RangeFile() as remote, zipfile.ZipFile(remote) as z:
        result=[]
        for name in ('university','university_affiliated_organization'):
            hits=[i for i in z.infolist() if i.filename.rsplit('/',1)[-1].lower() in (name,name+'.txt',name+'.tsv',name+'.csv')]
            if len(hits)!=1: raise ValueError('Tabelle nicht eindeutig im ZIP gefunden: '+name)
            if hits[0].file_size>MAX_BYTES: raise ValueError('Tabelle zu gross.')
            result.append(z.read(hits[0]))
        return tuple(result)

def rows(raw, required):
    if len(raw)>MAX_BYTES: raise ValueError('Tabelle zu gross.')
    reader=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')),delimiter='\t')
    if not required.issubset(set(reader.fieldnames or [])):
        raise ValueError('Fehlende Spalten: '+', '.join(sorted(required-set(reader.fieldnames or []))))
    return list(reader)

def iid(value):
    value=(value or '').strip().rstrip('/').rsplit('/',1)[-1]
    if value.isdigit(): value='I'+value
    if not re.fullmatch(r'I[1-9]\d*',value): raise ValueError('Ungültige OpenAlex-Institutions-ID.')
    return value

def parse_tables(university_raw,relation_raw):
    u=rows(university_raw,{'university_openalex_institution_id','university','university_ror_id','country_code'})
    r=rows(relation_raw,{'university_openalex_institution_id','affiliated_organization_openalex_institution_id','relation_type','affiliated_organization_weight'})
    institutions={}
    for x in u:
        ident=iid(x['university_openalex_institution_id'])
        country=x['country_code'].strip().upper()
        if not re.fullmatch(r'[A-Z]{2}',country): raise ValueError('Ungültiger Ländercode.')
        row=dict(id=ident,name=x.get('university_full_name') or x['university'],country=country,ror=x['university_ror_id'])
        if ident in institutions and institutions[ident]!=row: raise ValueError('Mehrdeutige Universität: '+ident)
        institutions[ident]=row
    if len(institutions)<1000 or len({x['country'] for x in institutions.values()})<50: raise ValueError('Kein vollständiges internationales CWTS-Universitätsverzeichnis.')
    links={}; audit=[]
    for x in r:
        parent=iid(x['university_openalex_institution_id']); child=iid(x['affiliated_organization_openalex_institution_id'])
        relation=x['relation_type'].strip().lower()
        if relation not in ('component','joint','associated'): raise ValueError('Unbekannter CWTS-Beziehungstyp: '+relation)
        if parent not in institutions: continue
        if child==parent: raise ValueError('Selbstzuordnung.')
        if relation in ('component','joint'):
            # Positive CWTS weights establish membership. ESM counts each work once per university.
            try: weight=float(x['affiliated_organization_weight'])
            except ValueError: raise ValueError('Fehlendes Gewicht bei component/joint.')
            if not 0<weight<=1: raise ValueError('Ungültiges Gewicht bei component/joint.')
            links.setdefault(parent,set()).add(child)
        audit.append(dict(university=parent,organization=child,relation=relation,weight=x['affiliated_organization_weight']))
    if not links or not audit: raise ValueError('Keine CWTS-Zuordnungen gefunden.')
    digest=hashlib.sha256(university_raw+b'\0'+relation_raw).hexdigest()
    return institutions,{k:sorted(v) for k,v in links.items()},audit,digest

def select_universe(parsed,countries,consolidated=True):
    institutions,links,audit,digest=parsed
    selected=sorted([v for v in institutions.values() if v['country'] in countries],key=lambda x:x['id'])
    ids={x['id'] for x in selected}
    if not selected: raise ValueError('Keine CWTS-Universitäten in den gewählten Ländern.')
    mapping={k:v for k,v in links.items() if k in ids} if consolidated else {}
    # A shared joint institution can belong to multiple universities; no independent
    # comparator is added unless CWTS explicitly lists it as a university.
    if any(len(v)>49 for v in mapping.values()): raise ValueError('Mindestens eine Universität hat mehr als 49 zugeordnete Einrichtungen; der OpenAlex-OR-Filter muss zuerst erweitert werden.')
    return selected,mapping,[x for x in audit if x['university'] in ids],digest
