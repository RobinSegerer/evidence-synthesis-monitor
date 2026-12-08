"""Simple collection UI; access must be restricted by the hosting platform."""
import os
import streamlit as st
import pandas as pd
from collect import API, make_config, get_or_create_dataset, pending_cells
from admin_core import collection_lock, run_batch
from storage import Store
from leiden import get_tables, parse_tables, select_universe, VERSION as LEIDEN_VERSION, DOI as LEIDEN_DOI

FIELDS={32:'Psychologie',27:'Medizin'}
EUROPE=set('AL AD AT BY BE BA BG HR CY CZ DK EE FI FR DE GR HU IS IE IT XK LV LI LT LU MT MD MC ME NL MK NO PL PT RO RU SM RS SK SI ES SE CH TR UA GB VA'.split())
REGIONS={'Schweiz':{'CH'},'DACH':{'DE','AT','CH'},'Europa':EUROPE,'Weltweit':None}

def secret(name):
    try:
        value=st.secrets.get(name)
        if value is not None: return str(value)
    except Exception:
        pass
    return os.getenv(name,'')

def collection_enabled():
    # Explicit deployment-owner assertion, not an independent authentication mechanism.
    # Set ONLY after making the hosted app private.
    return secret('ESM_PRIVATE_APP').strip().lower()=='true'

def report(api):
    st.caption(f'HTTP-Anfragen in dieser Etappe: {api.calls}')
    if api.cost_reported:
        st.caption(f'Von OpenAlex gemeldete Kosten: USD {api.cost_usd:.4f} ({api.cost_reported}/{api.calls} Antworten mit Kostenangabe; kein verbindlicher Gesamtbetrag).')

def render_admin():
    st.header('Datenerhebung')
    st.write('Wähle Fachgebiet, Region und Zeitraum. ESM verwendet das internationale CWTS-Leiden-Verzeichnis und fasst Universitäten mit ihren zugeordneten Einrichtungen zusammen. Anschliessend werden Publikationszahlen und Review-Titel pro Universität und Jahr aus OpenAlex erhoben und dauerhaft gespeichert.')
    if not collection_enabled():
        st.info('Datenerhebung noch nicht freigegeben. App in Streamlit auf privat stellen (Settings → Sharing) und danach ESM_PRIVATE_APP = true in den Secrets ergänzen. Kein separates Admin-Passwort nötig.')
        return
    key=secret('OPENALEX_API_KEY'); dsn=secret('ESM_DATABASE_URL')
    if not key or not dsn:
        st.error('Für die Datenerhebung müssen OPENALEX_API_KEY und ESM_DATABASE_URL in den Secrets hinterlegt sein.')
        return
    try:
        store=Store(dsn=dsn); datasets=store.datasets()
    except Exception:
        st.error('Verbindung zur ESM-Datenbank fehlgeschlagen. Verbindungsdaten und Berechtigungen prüfen.')
        return
    st.caption('Datenbank verbunden · keine Demodaten')
    st.subheader('Neuen Vergleich anlegen')
    with st.form('esm_simple_create'):
        c1,c2=st.columns(2)
        field=c1.selectbox('Fachgebiet',list(FIELDS),format_func=FIELDS.get)
        region=c2.selectbox('Vergleichsregion',list(REGIONS))
        c3,c4=st.columns(2)
        start=c3.number_input('Von',min_value=1900,max_value=2100,value=2015,step=1)
        end=c4.number_input('Bis',min_value=1900,max_value=2100,value=2025,step=1)
        with st.expander('Weitere Einstellungen (optional)'):
            mode=st.radio('Institutionelle Abgrenzung',['leiden','direct'],format_func=lambda v:'CWTS-Konsolidierung (Standard)' if v=='leiden' else 'Nur direkte Universitätsaffiliation')
            language=st.radio('Sprache',['en','all'],format_func=lambda v:'Englisch (Standard)' if v=='en' else 'Alle Sprachen (Titelklassifikation eingeschränkt)')
            pilot=st.checkbox('Kleiner Testabruf (bis zu drei Universitäten)',value=False)
            snapshot=st.text_input('Datenversion',value='v1',max_chars=60)
        create=st.form_submit_button('Vergleich vorbereiten',type='primary')
    if create:
        try:
            if not collection_enabled(): return
            if int(start)>int(end) or not snapshot.strip(): raise ValueError('Zeitraum und Datenversion prüfen.')
            with st.status('Vergleich wird vorbereitet …',expanded=True) as progress:
                with collection_lock():
                    parsed=st.session_state.get('esm_leiden')
                    if parsed is None:
                        progress.write('1. CWTS-Leiden-Universitätsliste und institutionelle Beziehungen laden (kein OpenAlex-Verbrauch).')
                        parsed=parse_tables(*get_tables())
                        st.session_state['esm_leiden']=parsed
                    else: progress.write('1. Bereits geladenes CWTS-Verzeichnis verwenden.')
                    available={x['country'] for x in parsed[0].values()}
                    codes=REGIONS[region]
                    countries=sorted(available if codes is None else available & codes)
                    progress.write('2. Universitäten der gewählten Region und zugehörige Einrichtungen auswählen.')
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
                    progress.write('3. Abfragekonfiguration und Universitäten in Supabase speichern oder vorhandenen Datensatz wiederverwenden.')
                    dataset=get_or_create_dataset(store,None,cfg,universe=universe)
                progress.update(label=f"Vergleich vorbereitet: {len(dataset['institutions'])} Universitäten",state='complete')
            st.session_state['esm_simple_dataset']=dataset['id']
            datasets=store.datasets()
        except ValueError as e:
            st.error(str(e))
        except Exception as e:
            st.error('Vorbereitung fehlgeschlagen ('+type(e).__name__+'). Bei einem Importproblem können die Originaltabellen unten hochgeladen werden.')
    with st.expander('Methodik und Datenquelle'):
        st.markdown('**Institutionen:** [CWTS Leiden Ranking Open Edition 2026](https://doi.org/'+LEIDEN_DOI+'). Components und Joint Facilities werden bei Konsolidierung einbezogen; Associated Organizations nicht pauschal. Europa schliesst hier auch Zypern, Russland und die Türkei ein.')
        st.markdown('**Publikationen:** OpenAlex, primäres Fachgebiet, Zeitschriftenartikel und Reviews, standardmässig englischsprachig. Systematic Reviews und Meta-Analysen werden anhand ihrer Titel klassifiziert. Eine Publikation zählt innerhalb einer Universität einmal, auch wenn mehrere zugeordnete Einrichtungen beteiligt sind.')
        st.markdown('**Benchmark:** Alle vollständig erhobenen Universitäten der ausgewählten Vergleichsregion bilden die Referenz. Die Analyse berücksichtigt Publikationsvolumen, Subfield und Jahr. Basel, Bern und Zürich werden hervorgehoben, sofern enthalten. Die Titelklassifikation ist kein Nachweis methodischer Qualität.')
        st.caption('Falls der automatische Import scheitert: die beiden entpackten Originaltabellen (tab-getrennt) hochladen.')
        u=st.file_uploader('university',type=['txt','tsv','csv'],key='leiden_u')
        r=st.file_uploader('university_affiliated_organization',type=['txt','tsv','csv'],key='leiden_r')
        if st.button('Originaltabellen übernehmen',disabled=not(u and r)):
            try:
                st.session_state['esm_leiden']=parse_tables(u.getvalue(),r.getvalue())
                st.success('Verzeichnis validiert. Vergleich erneut vorbereiten.')
            except (ValueError,UnicodeError) as e: st.error(str(e))
    st.subheader('Datenerhebung starten oder fortsetzen')
    if not datasets:
        st.info('Noch kein Datensatz. Lege zuerst einen Vergleich an.'); return
    by_id={d['id']:d for d in datasets}
    def label(i):
        c=by_id[i]['config']; cc=set(c.get('countries',[]))
        region=next((n for n,v in REGIONS.items() if v==cc),None)
        area=region or (', '.join(sorted(cc)) if len(cc)<=4 else f'{len(cc)} Länder')
        return f"{FIELDS.get(c['field_id'],'Fach '+str(c['field_id']))} · {area} · {c['start']}–{c['end']} · {c['snapshot']} · {i}"
    if st.session_state.get('esm_simple_dataset') not in by_id:
        st.session_state['esm_simple_dataset']=datasets[0]['id']
    ident=st.selectbox('Vergleich',list(by_id),format_func=label,key='esm_simple_dataset')
    dataset=by_id[ident]; cfg=dataset['config']
    total=len(dataset['institutions'])*(cfg['end']-cfg['start']+1)
    pending=pending_cells(store,dataset); done=total-len(pending)
    bar=st.progress(done/total if total else 0,text=f'{done}/{total} Universität-Jahr-Einheiten gespeichert')
    st.caption(f"{len(dataset['institutions'])} Universitäten · {cfg['end']-cfg['start']+1} Jahre. Bereits vollständig gespeicherte Einheiten werden nicht erneut abgerufen.")
    with st.expander('Universitäten und institutionelle Zuordnungen'):
        inst=pd.DataFrame(dataset['institutions'])
        inst['zugeordnete_einrichtungen']=inst['id'].map(lambda i:len(cfg['extra_affiliations'].get(i,[])))
        st.dataframe(inst,hide_index=True)
        if cfg.get('hospital_mapping_audit'): st.dataframe(pd.DataFrame(cfg['hospital_mapping_audit']),hide_index=True)
        st.json(cfg)
    if not pending:
        st.success('Datenerhebung vollständig. Wechsle zu Analyse.'); return
    if not cfg.get('institution_universe'):
        st.warning('Dieser alte Datensatz hat keine einheitliche CWTS-Definition. Bitte neuen Vergleich anlegen.'); return
    st.caption(f"Nächste Einheit: {pending[0][0]['name']} · {pending[0][1]}")
    with st.expander('Abrufgrenzen (optional)'):
        cells=st.number_input('Max. Universität-Jahr-Einheiten pro Etappe',1,30,30)
        budget=st.number_input('Max. HTTP-Anfragen pro Etappe',10,1000,300,step=10)
        seconds=st.number_input('Max. Dauer pro Etappe (Sekunden)',30,600,180,step=30)
    st.caption(f'Pro Klick höchstens {cells} Einheiten, {budget} HTTP-Anfragen und ca. {seconds} Sekunden. OpenAlex kann Kosten berechnen. Keine automatischen Folgeabrufe.')
    if st.button('Datenerhebung starten' if done==0 else 'Datenerhebung fortsetzen',type='primary'):
        if not collection_enabled(): return
        api=None; status=st.empty()
        try:
            with collection_lock():
                api=API(limit=int(budget),key=key,max_seconds=int(seconds))
                current=['']
                def started(name,year):
                    current[0]=f'{name} · {year}'
                    status.info(f'{current[0]}: Publikationsdaten werden abgefragt …')
                def request_progress(phase,calls):
                    status.info(f'{current[0]}: {phase} · HTTP-Anfrage {calls}')
                api.on_request=request_progress
                def progress(n,t,name,year,calls):
                    bar.progress(n/t,text=f'{n}/{t} Universität-Jahr-Einheiten gespeichert')
                    status.success(f'{name} · {year}: geprüft und in Supabase gespeichert ({calls} HTTP-Anfragen).')
                result=run_batch(store,api,dataset,int(cells),progress,started=started)
            if result['reason']: st.warning(result['reason'])
            st.success(f"{result['completed']} neue Einheiten gespeichert; insgesamt {result['done']}/{result['total']}.")
            if result['done']==result['total']: st.info('Fertig. Öffne Analyse.')
            elif not result['completed']: st.info('Keine vollständige neue Einheit. Bei grossen Universitäten können höhere Abrufgrenzen erforderlich sein.')
            else: st.info('Mit Datenerhebung fortsetzen die nächste Etappe abrufen.')
        except RuntimeError as e:
            st.error(str(e))
        except Exception as e:
            st.error('Abruf unterbrochen ('+type(e).__name__+'). Vollständig gespeicherte Einheiten bleiben erhalten.')
        finally:
            if api: api.session.close(); report(api)
