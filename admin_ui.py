"""Protected Streamlit UI for explicit, bounded OpenAlex collection."""
import json
import os
import streamlit as st
import pandas as pd
from collect import API, COUNTRIES, catalog, sid, make_config, get_or_create_dataset, pending_cells
from admin_core import authorized, login, password_configured, collection_lock, run_batch
from storage import Store
from affiliations import FOCUS
from leiden import get_tables, parse_tables, select_universe, VERSION as LEIDEN_VERSION, DOI as LEIDEN_DOI

COUNTRY_NAMES = dict(AT='Österreich',BE='Belgien',CH='Schweiz',CZ='Tschechien',DE='Deutschland',FR='Frankreich',HU='Ungarn',IE='Irland',LI='Liechtenstein',LU='Luxemburg',MC='Monaco',NL='Niederlande',PL='Polen',SK='Slowakei',SI='Slowenien',GB='Vereinigtes Königreich')
BASE_FIELDS = {32:'Psychologie',27:'Medizin'}

def secret(name):
    # Never send secrets to the browser, log them or embed them in URLs shown to users.
    try:
        value = st.secrets.get(name)
        if isinstance(value, str):
            return value
    except Exception:
        pass
    return os.getenv(name, '')

def report(api):
    st.caption(f'HTTP-Anfragen in dieser Etappe: {api.calls}')
    if api.cost_reported:
        st.caption(f'Von OpenAlex gemeldete Kosten erfolgreicher Antworten: USD {api.cost_usd:.4f} ({api.cost_reported}/{api.calls} Antworten mit Kostenangabe; kein verbindlicher Gesamtbetrag).')

def auth_gate():
    password = secret('ESM_ADMIN_PASSWORD')
    if not password_configured(password):
        st.info('Datenerhebung ist deaktiviert. In den serverseitigen Secrets ESM_ADMIN_PASSWORD mit einem zufälligen Passwort von mindestens 20 Zeichen setzen.')
        return False
    if authorized(password, st.session_state.get('esm_admin_grant')):
        if st.sidebar.button('Admin abmelden',key='esm_logout'):
            st.session_state.pop('esm_admin_grant',None)
            st.rerun()
        return True
    st.session_state.pop('esm_admin_grant',None)
    message = st.session_state.pop('esm_login_message',None)
    if message:
        st.warning(message)
    with st.form('esm_login',clear_on_submit=True):
        candidate = st.text_input('Administrationspasswort',type='password')
        submit = st.form_submit_button('Anmelden')
    if submit:
        status, grant = login(password,candidate)
        if status == 'ok':
            st.session_state['esm_admin_grant'] = grant
        else:
            st.session_state['esm_login_message'] = 'Zu viele Anmeldeversuche. In einer Minute erneut versuchen.' if status == 'limited' else 'Anmeldung fehlgeschlagen.'
        st.rerun()
    return False

def render_admin():
    st.header('Datenerhebung · Administration')
    if not auth_gate():
        return
    st.caption('Anmeldung gilt 30 Minuten. Keine automatischen oder öffentlichen Abrufe.')
    key = secret('OPENALEX_API_KEY')
    dsn = secret('ESM_DATABASE_URL')
    if not key:
        st.warning('OPENALEX_API_KEY fehlt in den Secrets. Kein Abruf möglich.')
    if not dsn:
        st.warning('SQLite auf dem App-Server: nur für Pilotversuche. Bei Reboot, Neu-Deployment oder Serverwechsel können Daten verloren gehen. Für umfangreiche Analysen zuerst ESM_DATABASE_URL des vorbereiteten ESM-Datenbankbereichs hinterlegen.')
        allow_sqlite=st.checkbox('Ich möchte den temporären SQLite-Speicher für einen Test verwenden.',key='esm_temp_ok')
    else:
        st.caption('Supabase: privater ESM-Datenbankbereich konfiguriert.')
        allow_sqlite=True
    try:
        store=Store(dsn=dsn)
    except Exception:
        st.error('Datenbankverbindung oder Tabelleninitialisierung fehlgeschlagen. Verbindung und Berechtigungen prüfen.')
        return
    if dsn:
        st.success('Verbindung zur ESM-Datenbank erfolgreich.')
    enabled=bool(key and allow_sqlite)
    st.subheader('1. Datensatz vorbereiten')
    if st.button('Weitere OpenAlex-Fachgebiete laden',disabled=not enabled):
        api=None
        try:
            with collection_lock():
                api=API(limit=5,key=key,max_seconds=30)
                fields=catalog(api)
                st.session_state['esm_fields']={int(sid(f['id'])):f['display_name'] for f in fields if sid(f['id']).isdigit()}
                st.success('Fachkatalog geladen.')
        except Exception:
            st.error('Fachkatalog konnte nicht geladen werden. Key, API-Limit und Verbindung prüfen.')
        finally:
            if api: api.session.close(); report(api)
    fields={**BASE_FIELDS,**st.session_state.get('esm_fields',{})}
    mode=st.radio('Institutionelle Abgrenzung',['leiden','direct'],format_func=lambda x: 'Leiden 2026 – Universität inkl. Components und Joint Facilities (Full Counting)' if x=='leiden' else 'Direkte Universitätsaffiliation – gleiche Leiden-Vergleichsgruppe')
    st.caption('Einheitliche internationale Vergleichsgruppe gemäss CWTS Leiden Ranking 2026. Keine automatische Sonderzuordnung für die Schweiz. Die direkten Affiliationsdaten bilden die Sensitivitätsanalyse.')
    st.markdown('[CWTS-Quelldaten (CC0, 2026)](https://doi.org/'+LEIDEN_DOI+')')
    with st.expander('1a. Internationales Universitätsverzeichnis laden',expanded='esm_leiden' not in st.session_state):
        st.caption('Einmalig pro Sitzung: nur die beiden Zuordnungstabellen aus dem ZIP laden, nicht das gesamte 5,1-GB-Archiv. Kein OpenAlex-Abruf.')
        if st.button('Leiden-Tabellen automatisch laden'):
            try:
                with st.spinner('CWTS-Tabellen über HTTP-Teilabruf laden …'):
                    st.session_state['esm_leiden']=parse_tables(*get_tables())
                st.success('CWTS-Verzeichnis validiert.')
            except Exception as e:
                st.error('Automatischer Teilabruf fehlgeschlagen ('+type(e).__name__+'). Bitte alternativ die beiden entpackten TSV-Tabellen hochladen.')
        ufile=st.file_uploader('university (tab-getrennt)',type=['txt','tsv','csv'],key='leiden_u')
        rfile=st.file_uploader('university_affiliated_organization (tab-getrennt)',type=['txt','tsv','csv'],key='leiden_r')
        if st.button('Hochgeladene Tabellen validieren',disabled=not (ufile and rfile)):
            try:
                st.session_state['esm_leiden']=parse_tables(ufile.getvalue(),rfile.getvalue())
                st.success('CWTS-Verzeichnis validiert.')
            except (ValueError,UnicodeError) as e:
                st.error(str(e))
        parsed=st.session_state.get('esm_leiden')
        if parsed:
            st.success(f'{len(parsed[0])} Universitäten · {len(parsed[2])} Beziehungen · SHA-256 {parsed[3][:16]}…')
    parsed=st.session_state.get('esm_leiden')
    with st.form('esm_create'):
        field=st.selectbox('OpenAlex Field',list(fields),format_func=lambda v:f'{fields[v]} ({v})')
        c1,c2=st.columns(2)
        start=c1.number_input('Startjahr',min_value=1900,max_value=2100,value=2015,step=1)
        end=c2.number_input('Endjahr',min_value=1900,max_value=2100,value=2025,step=1)
        region_codes=sorted({x['country'] for x in parsed[0].values()}) if parsed else COUNTRIES
        countries=st.multiselect('Länder der Vergleichsregion',region_codes,default=['CH'] if 'CH' in region_codes else [],format_func=lambda c:COUNTRY_NAMES.get(c,c))
        language=st.radio('Publikationssprache',['en','all'],format_func=lambda v:'Englisch in Zähler und Nenner' if v=='en' else 'Alle Sprachen (explorativ; Titelklassifikation nicht vollständig mehrsprachig)')
        pilot=st.checkbox('Kurzer Testabruf (bis zu 3 Institutionen; Basel, Bern, Zürich bevorzugt)',value=False)
        snapshot=st.text_input('Snapshot / Versionsname',value='v1',max_chars=60)
        st.caption('Die CWTS-Auswahl ersetzt den historischen OpenAlex-Publikationsvorfilter. In der Analyse bleibt die fachbezogene Mindestpublikationszahl separat einstellbar.')
        confirmed=st.checkbox('Datensatz mit den gewählten Einstellungen anlegen. Noch keine Publikationsabfragen.')
        create=st.form_submit_button('Datensatz vorbereiten',disabled=not (enabled and parsed))
    if create:
        if not confirmed:
            st.warning('Bitte die Erstellung bestätigen.')
        else:
            try:
                if not snapshot.strip(): raise ValueError('Snapshot darf nicht leer sein.')
                universe,mapping,audit,digest=select_universe(parsed,countries,mode=='leiden')
                if pilot:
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
                with collection_lock():
                    dataset=get_or_create_dataset(store,None,cfg,universe=universe)
                st.session_state['esm_selected_dataset']=dataset['id']
                st.success(f"Datensatz {dataset['id']} vorbereitet: {len(dataset['institutions'])} Institutionen.")
            except ValueError as e:
                st.error(str(e))
            except Exception:
                st.error('Datensatz konnte nicht gespeichert werden. Datenbank und Konfiguration prüfen.')
    st.subheader('2. Daten erheben oder fortsetzen')
    try:
        datasets=store.datasets()
    except Exception:
        st.error('Datensatzliste konnte nicht gelesen werden.'); return
    if not datasets:
        st.info('Zuerst einen Datensatz vorbereiten.'); return
    by_id={d['id']:d for d in datasets}
    def label(i):
        c=by_id[i]['config']
        return f"Field {c['field_id']} · {c['start']}–{c['end']} · {','.join(c.get('countries',[]))} · {c['snapshot']} · {i}"
    if st.session_state.get('esm_selected_dataset') not in by_id:
        st.session_state['esm_selected_dataset']=datasets[0]['id']
    ident=st.selectbox('Datensatz',list(by_id),format_func=label,key='esm_selected_dataset')
    dataset=by_id[ident]; cfg=dataset['config']; total=len(dataset['institutions'])*(cfg['end']-cfg['start']+1)
    pending=pending_cells(store,dataset); done=total-len(pending)
    if not cfg.get('institution_universe'):
        st.warning('Älterer Datensatz ohne einheitliche CWTS-Vergleichsgruppe. Für internationale Vergleiche einen neuen Datensatz vorbereiten.')
    if cfg.get('hospital_mapping_version')=='ch-curated-v1' and any(c!='CH' for c in cfg['countries']):
        st.warning('Klinikzuordnung automatisch nur für die Schweiz. Für einen fairen internationalen Vergleich ausländische Kliniken ergänzen oder eine separate Analyse ohne Klinikzuordnung erheben.')
    if cfg.get('hospital_mapping_audit'):
        with st.expander('Dokumentierte institutionelle Zuordnungen',expanded=False):
            st.dataframe(pd.DataFrame(cfg['hospital_mapping_audit']),hide_index=True)
            st.caption('Bei CWTS-Konsolidierung zählen component und joint; associated wird nicht zusätzlich pauschal eingerechnet. Im direkten Modus werden keine zusätzlichen Institutionen einbezogen.')
    with st.expander('Institutionen und Abfragekonfiguration'):
        st.dataframe(pd.DataFrame(dataset['institutions']),hide_index=True)
        st.json(cfg)
    large_groups=[i['name'] for i in dataset['institutions'] if len(set([i['id'],*cfg['extra_affiliations'].get(i['id'],[])]))>100]
    if large_groups:
        st.info('Mehr als 100 Affiliations-IDs: zusätzliche Teilabfragen mit Deduplikation aller Publikations-IDs erforderlich für '+', '.join(large_groups)+'. Diese Zellen können mehr Zeit und API-Anfragen benötigen.')
    bar=st.progress(done/total if total else 0,text=f'{done}/{total} Institution-Jahr-Zellen vollständig gespeichert')
    if not pending:
        st.success('Datenerhebung vollständig. Im Menü Analyse diesen Datensatz wählen.')
        return
    st.caption(f"Nächste Zelle: {pending[0][0]['name']} · {pending[0][1]}. Abgeschlossene Zellen werden nicht erneut abgerufen.")
    if cfg.get('pilot'): st.info('Testabruf mit realen OpenAlex-Daten – kein repräsentativer Hochschulvergleich.')
    if not dsn and not cfg.get('pilot'):
        st.warning('Für Nicht-Pilotdatensätze wird eine dauerhafte PostgreSQL-Datenbank vorausgesetzt.')
    c1,c2,c3=st.columns(3)
    cells=c1.number_input('Max. Institution-Jahr-Zellen',min_value=1,max_value=30,value=3,step=1)
    budget=c2.number_input('Max. HTTP-Anfragen',min_value=10,max_value=1000,value=100,step=10)
    seconds=c3.number_input('Zeitbudget in Sekunden (ca.)',min_value=30,max_value=600,value=120,step=30)
    confirm=st.checkbox('Ich bestätige diesen Abruf und das mögliche OpenAlex-Kostenbudget.',key='esm_run_confirm')
    runnable=enabled and bool(dsn or cfg.get('pilot')) and cfg.get('institution_universe')=='cwts-2026'
    if not cfg.get('institution_universe'):
        st.warning('Neue Abrufe mit älterer Institutionsdefinition sind deaktiviert. Bereits gespeicherte Daten bleiben erhalten.')
    if st.button('Nächste Etappe abrufen',type='primary',disabled=not (runnable and confirm)):
        # Recheck authorisation before expensive or mutating work.
        if not authorized(secret('ESM_ADMIN_PASSWORD'),st.session_state.get('esm_admin_grant')):
            st.error('Anmeldung abgelaufen.'); return
        api=None
        status=st.empty()
        try:
            with collection_lock():
                api=API(limit=int(budget),key=key,max_seconds=int(seconds))
                def progress(n,t,name,year,calls):
                    bar.progress(n/t,text=f'{n}/{t} Zellen vollständig gespeichert')
                    status.caption(f'Gespeichert: {name}, {year}; {calls} HTTP-Anfragen')
                result=run_batch(store,api,dataset,int(cells),progress)
            if result['reason']:
                st.warning(result['reason'])
            st.success(f"{result['completed']} neue vollständige Zellen; insgesamt {result['done']}/{result['total']}.")
            if result['done']==result['total']:
                st.info('Erhebung abgeschlossen. Wechsel zu Analyse.')
            elif not result['completed']:
                st.info('Keine vollständige Zelle in dieser Etappe. Bei einer sehr grossen Institution Request- oder Zeitbudget erhöhen.')
            else:
                st.info('Für weitere Daten dieselbe Etappe erneut starten.')
        except Exception:
            st.error('Abruf unterbrochen. Vollständig gespeicherte Zellen bleiben erhalten. Key, Budget und API-Filter prüfen; unvollständige Zelle wird beim nächsten Abruf wiederholt.')
        finally:
            if api: api.session.close(); report(api)
