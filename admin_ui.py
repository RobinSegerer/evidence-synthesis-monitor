"""Simple collection UI with bounded, explicitly initiated requests."""
import os
import time
import streamlit as st
import pandas as pd
from collect import API, make_config, get_or_create_dataset, pending_cells
from admin_core import collection_lock, run_batch
from storage import Store
from leiden import get_tables, parse_tables, select_universe, VERSION as LEIDEN_VERSION, DOI as LEIDEN_DOI

FIELDS={32:'Psychology',27:'Medicine'}
EUROPE=set('AL AD AT BY BE BA BG HR CY CZ DK EE FI FR DE GR HU IS IE IT XK LV LI LT LU MT MD MC ME NL MK NO PL PT RO RU SM RS SK SI ES SE CH TR UA GB VA'.split())
REGIONS={'Switzerland':{'CH'},'DACH':{'DE','AT','CH'},'Europe':EUROPE,'Worldwide':None}

def secret(name):
    try:
        value=st.secrets.get(name)
        if value is not None: return str(value)
    except Exception:
        pass
    return os.getenv(name,'')

def report(api):
    st.caption(f'HTTP requests in this run: {api.calls}')
    if api.cost_reported:
        st.caption(f'Costs reported by OpenAlex: USD {api.cost_usd:.4f} ({api.cost_reported}/{api.calls} responses with cost information; not a definitive total).')

def render_admin():
    st.header('Data collection')
    st.write('Select a field, region and time period. ESM uses the international CWTS Leiden directory to consolidate universities and their affiliated organisations. Publication counts and review titles are then collected from OpenAlex for each university and year and stored persistently.')
    key=secret('OPENALEX_API_KEY'); dsn=secret('ESM_DATABASE_URL')
    if not key or not dsn:
        st.error('Data collection requires OPENALEX_API_KEY and ESM_DATABASE_URL in the app secrets.')
        return
    try:
        store=Store(dsn=dsn); datasets=store.datasets()
    except Exception:
        st.error('Could not connect to the ESM database. Check connection settings and permissions.')
        return
    st.caption('Database connected · no demonstration data')
    st.subheader('Create a new comparison')
    with st.form('esm_simple_create'):
        c1,c2=st.columns(2)
        field=c1.selectbox('Field',list(FIELDS),format_func=FIELDS.get)
        region=c2.selectbox('Comparison region',list(REGIONS))
        c3,c4=st.columns(2)
        start=c3.number_input('From',min_value=1900,max_value=2100,value=2015,step=1)
        end=c4.number_input('To',min_value=1900,max_value=2100,value=2025,step=1)
        with st.expander('Advanced settings (optional)'):
            mode=st.radio('Institutional boundaries',['leiden','direct'],format_func=lambda v:'CWTS consolidation (default)' if v=='leiden' else 'Direct university affiliation only')
            language=st.radio('Language',['en','all'],format_func=lambda v:'English (default)' if v=='en' else 'All languages (limited title classification)')
            pilot=st.checkbox('Small pilot (up to three universities)',value=False)
            snapshot=st.text_input('Data version',value='v1',max_chars=60)
        create=st.form_submit_button('Prepare comparison',type='primary')
    if create:
        try:
            if int(start)>int(end) or not snapshot.strip(): raise ValueError('Check the time period and data version.')
            with st.status('Preparing comparison …',expanded=True) as progress:
                with collection_lock():
                    parsed=st.session_state.get('esm_leiden')
                    if parsed is None:
                        progress.write('1. Load the CWTS Leiden university list and institutional relationships (no OpenAlex usage).')
                        parsed=parse_tables(*get_tables())
                        st.session_state['esm_leiden']=parsed
                    else: progress.write('1. Reuse the previously loaded CWTS directory.')
                    available={x['country'] for x in parsed[0].values()}
                    codes=REGIONS[region]
                    countries=sorted(available if codes is None else available & codes)
                    progress.write('2. Select universities and affiliated organisations in the chosen region.')
                    universe,mapping,audit,digest=select_universe(parsed,countries,mode=='leiden')
                    if pilot:
                        from affiliations import FOCUS
                        universe=sorted(universe,key=lambda i:(i['id'] not in FOCUS,i['id']))[:3]
                        ids={i['id'] for i in universe}
                        mapping={k:v for k,v in mapping.items() if k in ids}
                        audit=[x for x in audit if x['university'] in ids]
                    cfg=make_config(field,start,end,countries,language,1,3 if pilot else 0,mapping,[],[],snapshot.strip(),allow_shared=True)
                    cfg['hospital_mapping_version']=LEIDEN_VERSION if mode=='leiden' else 'cwts-2026-direct-v1'
                    cfg['institution_universe']='cwts-2026'
                    cfg['institution_source_doi']=LEIDEN_DOI
                    cfg['institution_source_hash']=digest
                    cfg['hospital_mapping_audit']=audit
                    progress.write('3. Save the query configuration and universities in Supabase or reuse the existing dataset.')
                    dataset=get_or_create_dataset(store,None,cfg,universe=universe)
                progress.update(label=f"Comparison ready: {len(dataset['institutions'])} universities",state='complete')
            st.session_state['esm_simple_dataset']=dataset['id']
            datasets=store.datasets()
        except ValueError as e:
            st.error(str(e))
        except Exception as e:
            st.error('Preparation failed ('+type(e).__name__+'). If the import fails, upload the original tables below.')
    with st.expander('Methods and data source'):
        st.markdown('**Institutions:** [CWTS Leiden Ranking Open Edition 2026](https://doi.org/'+LEIDEN_DOI+'). Components and joint facilities are included in consolidation; associated organisations are not automatically included. Europe also includes Cyprus, Russia and Türkiye here.')
        st.markdown('**Publications:** OpenAlex, primary field, journal articles and reviews, English by default. Systematic reviews and meta-analyses are classified by their titles. A publication is counted once per university, even if multiple affiliated organisations are involved.')
        st.markdown('**Benchmark:** All fully collected universities in the selected region form the reference. The analysis accounts for publication volume, subfield and year. Basel, Bern and Zurich are highlighted when included. Title classification is not evidence of methodological quality.')
        st.caption('If automatic import fails, upload the two extracted original tables (tab-separated).')
        u=st.file_uploader('university',type=['txt','tsv','csv'],key='leiden_u')
        r=st.file_uploader('university_affiliated_organization',type=['txt','tsv','csv'],key='leiden_r')
        if st.button('Import original tables',disabled=not(u and r)):
            try:
                st.session_state['esm_leiden']=parse_tables(u.getvalue(),r.getvalue())
                st.success('Directory validated. Prepare the comparison again.')
            except (ValueError,UnicodeError) as e: st.error(str(e))
    st.subheader('Start or resume data collection')
    if not datasets:
        st.info('No datasets yet. Create a comparison first.'); return
    by_id={d['id']:d for d in datasets}
    def label(i):
        c=by_id[i]['config']; cc=set(c.get('countries',[]))
        region=next((n for n,v in REGIONS.items() if v==cc),None)
        area=region or (', '.join(sorted(cc)) if len(cc)<=4 else f'{len(cc)} countries')
        return f"{FIELDS.get(c['field_id'],'Field '+str(c['field_id']))} · {area} · {c['start']}–{c['end']} · {c['snapshot']} · {i}"
    if st.session_state.get('esm_simple_dataset') not in by_id:
        st.session_state['esm_simple_dataset']=datasets[0]['id']
    ident=st.selectbox('Comparison',list(by_id),format_func=label,key='esm_simple_dataset')
    dataset=by_id[ident]; cfg=dataset['config']
    total=len(dataset['institutions'])*(cfg['end']-cfg['start']+1)
    pending=pending_cells(store,dataset); done=total-len(pending)
    bar=st.progress(done/total if total else 0,text=f'{done}/{total} university-year cells saved')
    st.caption(f"{len(dataset['institutions'])} universities · {cfg['end']-cfg['start']+1} years. Fully saved cells are not collected again.")
    with st.expander('Universities and institutional affiliations'):
        inst=pd.DataFrame(dataset['institutions'])
        inst['Affiliated organisations (count)']=inst['id'].map(lambda i:len(cfg['extra_affiliations'].get(i,[])))
        st.dataframe(inst,hide_index=True)
        if cfg.get('hospital_mapping_audit'): st.dataframe(pd.DataFrame(cfg['hospital_mapping_audit']),hide_index=True)
        st.json(cfg)
    if not pending:
        st.success('Data collection complete. Open Analysis.'); return
    if not cfg.get('institution_universe'):
        st.warning('This older dataset does not use consistent CWTS boundaries. Create a new comparison.'); return
    st.caption(f"Next cell: {pending[0][0]['name']} · {pending[0][1]}")
    # One explicitly initiated run; no recurring or automatically restarted jobs.
    budget=50000
    seconds=8*60*60
    st.caption('One click processes all remaining cells. The run ends on completion, API limit, error, manual stop or after approximately eight hours (maximum 50,000 HTTP requests). OpenAlex may charge for requests; the request budget is not a spending limit.')
    st.caption('Keep the app open during collection. A Streamlit restart or disconnection may interrupt the run. Use the Streamlit stop control to stop; start again to resume.')
    if st.button('Start data collection' if done==0 else 'Resume data collection',type='primary'):
        api=None; status=st.empty()
        try:
            with collection_lock():
                api=API(limit=int(budget),key=key,max_seconds=int(seconds))
                current=['']
                started_at=time.monotonic()
                def elapsed():
                    mins=int((time.monotonic()-started_at)//60)
                    return f'{mins//60} h {mins%60:02d} min' if mins>=60 else f'{mins} min'
                def started(name,year):
                    current[0]=f'{name} · {year}'
                    status.info(f'{current[0]}: Retrieving publication data …')
                def request_progress(phase,calls):
                    status.info(f'{current[0]}: {phase} · HTTP request {calls} · elapsed {elapsed()}')
                api.on_request=request_progress
                def progress(n,t,name,year,calls):
                    bar.progress(n/t,text=f'{n}/{t} university-year cells saved')
                    status.success(f'{name} · {year}: validated and saved in Supabase ({calls} HTTP requests).')
                result=run_batch(store,api,dataset,None,progress,started=started)
            if result['reason']: st.warning(result['reason'])
            st.success(f"{result['completed']} new cells saved; total {result['done']}/{result['total']}.")
            if result['done']==result['total']: st.info('Complete. Open Analysis.')
            elif not result['completed']: st.info('No new complete cell was saved. Check the API quota or reported error, then resume.')
            else: st.info('Run ended. Resume data collection from the saved checkpoint.')
        except RuntimeError as e:
            st.error(str(e))
        except Exception as e:
            st.error('Collection interrupted ('+type(e).__name__+'). All fully saved cells are retained.')
        finally:
            if api: api.session.close(); report(api)
