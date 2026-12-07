"""Private persistent store: local SQLite or optional dedicated PostgreSQL/Supabase."""
import json, os, sqlite3
from pathlib import Path
from datetime import datetime, timezone
from contextlib import contextmanager
from dotenv import load_dotenv
ROOT=Path(__file__).resolve().parent
load_dotenv(ROOT/'.env')

def now(): return datetime.now(timezone.utc).isoformat()

class Store:
    def __init__(self, path=None, dsn=None):
        self.dsn = dsn if dsn is not None else os.getenv('ESM_DATABASE_URL','')
        self.pg=bool(self.dsn)
        self.path=Path(path or os.getenv('ESM_SQLITE_PATH',str(ROOT/'data'/'esm.sqlite3')))
        if not self.pg: self.path.parent.mkdir(parents=True,exist_ok=True)
        self.prefix='esm_private.' if self.pg else ''
        with self.connect() as c:
            if self.pg:
                c.execute('CREATE SCHEMA IF NOT EXISTS esm_private')
                c.execute('REVOKE ALL ON SCHEMA esm_private FROM PUBLIC')
            c.execute(f'CREATE TABLE IF NOT EXISTS {self.prefix}datasets (id TEXT PRIMARY KEY, config TEXT NOT NULL, institutions TEXT NOT NULL, created TEXT NOT NULL)')
            c.execute(f'CREATE TABLE IF NOT EXISTS {self.prefix}slices (dataset TEXT NOT NULL, institution TEXT NOT NULL, year INTEGER NOT NULL, payload TEXT NOT NULL, fetched TEXT NOT NULL, PRIMARY KEY(dataset,institution,year))')
            if self.pg:
                for role in ('anon','authenticated'):
                    if c.execute('SELECT 1 FROM pg_roles WHERE rolname=%s',(role,)).fetchone():
                        c.execute(f'REVOKE ALL ON SCHEMA esm_private FROM {role}')
                        c.execute(f'REVOKE ALL ON ALL TABLES IN SCHEMA esm_private FROM {role}')
    @contextmanager
    def connect(self):
        if self.pg:
            import psycopg
            c=psycopg.connect(self.dsn,connect_timeout=10,sslmode='require')
        else:
            c=sqlite3.connect(self.path,timeout=30)
            c.execute('PRAGMA journal_mode=WAL')
        try:
            yield c; c.commit()
        except BaseException:
            c.rollback(); raise
        finally: c.close()
    def sql(self,q): return q.replace('?', '%s') if self.pg else q
    def put_dataset(self,id,config,institutions):
        with self.connect() as c:
            c.execute(self.sql(f'INSERT INTO {self.prefix}datasets VALUES (?,?,?,?) ON CONFLICT(id) DO NOTHING'),(id,json.dumps(config,ensure_ascii=False),json.dumps(institutions,ensure_ascii=False),now()))
    def datasets(self):
        with self.connect() as c: rows=c.execute(f'SELECT id,config,institutions,created FROM {self.prefix}datasets ORDER BY created DESC').fetchall()
        return [dict(id=r[0],config=json.loads(r[1]),institutions=json.loads(r[2]),created=r[3]) for r in rows]
    def put_slice(self,dataset,institution,year,payload):
        with self.connect() as c:
            c.execute(self.sql(f'INSERT INTO {self.prefix}slices VALUES (?,?,?,?,?) ON CONFLICT(dataset,institution,year) DO UPDATE SET payload=excluded.payload,fetched=excluded.fetched'),(dataset,institution,year,json.dumps(payload,ensure_ascii=False),now()))
    def done(self,id):
        with self.connect() as c: return set(c.execute(self.sql(f'SELECT institution,year FROM {self.prefix}slices WHERE dataset=?'),(id,)).fetchall())
    def slices(self,id):
        with self.connect() as c:
            rows=c.execute(self.sql(f'SELECT institution,year,payload,fetched FROM {self.prefix}slices WHERE dataset=?'),(id,)).fetchall()
        return [dict(institution=r[0],year=r[1],fetched=r[3],**json.loads(r[2])) for r in rows]
