"""Protected Streamlit UI for explicit, bounded OpenAlex collection."""
import json
import os
import streamlit as st
import pandas as pd
from collect import API, COUNTRIES, catalog, sid, make_config, get_or_create_dataset, pending_cells
from admin_core import authorized, login, password_configured, collection_lock, run_batch
from storage import Store
from affiliations import FOCUS, SWISS_HOSPITALS, resolve_swiss, combine_mappings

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
    with st.form('esm_create'):
        field=st.selectbox('OpenAlex Field',list(fields),format_func=lambda v:f'{fields[v]} ({v})')
        c1,c2=st.columns(2)
        start=c1.number_input('Startjahr',min_value=1900,max_value=2100,value=2024,step=1)
        end=c2.number_input('Endjahr',min_value=1900,max_value=2100,value=2025,step=1)
        countries=st.multiselect('Länder der Vergleichsregion',COUNTRIES,default=['CH'],format_func=lambda c:COUNTRY_NAMES[c])
        language=st.radio('Publikationssprache',['en','all'],format_func=lambda v:'Englisch in Zähler und Nenner' if v=='en' else 'Alle Sprachen (explorativ; Titelklassifikation nicht vollständig mehrsprachig)')
        auto_hospitals=st.checkbox('Schweizer Universitätsspitäler und ausgewählte universitäre Spezialkliniken zuordnen',value=True)
        pilot=st.checkbox('Kurzer Testabruf (bis zu 3 Institutionen; Basel, Bern, Zürich bevorzugt)',value=False)
        min_works=st.number_input('Institutionsweiter historischer Vorfilter',min_value=1,value=5000,step=1000)
        snapshot=st.text_input('Snapshot / Versionsname',value='v1',max_chars=60)
        with st.expander('Optionale manuelle Institutions- und Klinikzuordnung'):
            includes=st.text_input('Zusätzliche Institutions-IDs (mit Leerzeichen oder Komma getrennt)',max_chars=3000)
            excludes=st.text_input('Auszuschliessende Institutions-IDs',max_chars=3000)
            extra=st.text_area('Manuelle Ergänzung/Überschreibung je Universität als JSON, z. B. {"I123": ["I456"]} (Beispiel-IDs ersetzen)',value='{}',max_chars=20000)
        confirmed=st.checkbox('Institutionenliste darf abgerufen werden (max. 100 HTTP-Anfragen; API-Budget beachten).')
        create=st.form_submit_button('Datensatz vorbereiten',disabled=not enabled)
    if create:
        if not confirmed:
            st.warning('Bitte den Abruf bestätigen.')
        else:
            api=None
            try:
                if not snapshot.strip(): raise ValueError('Snapshot darf nicht leer sein.')
                manual=json.loads(extra)
                if not isinstance(manual,dict): raise ValueError('Klinikzuordnung muss ein Objekt sein.')
                # Validate manual mappings before using the API.
                make_config(field,start,end,countries,language,min_works,3 if pilot else 0,manual,includes.replace(',',' ').split(),excludes.replace(',',' ').split(),snapshot.strip())
                with collection_lock():
                    api=API(limit=100,key=key,max_seconds=120)
                    with st.spinner('Institutionenliste und Klinikzuordnung abrufen …'):
                        auto, audit = resolve_swiss(api) if auto_hospitals and 'CH' in countries else ({},[])
                        combined=combine_mappings(auto,manual)
                        include_ids=includes.replace(',',' ').split()
                        if 'CH' in countries:
                            include_ids=sorted(set(include_ids)|set(FOCUS)|set(auto))
                        cfg=make_config(field,start,end,countries,language,min_works,3 if pilot else 0,combined,include_ids,excludes.replace(',',' ').split(),snapshot.strip())
                        cfg['hospital_mapping_version']='ch-curated-v1' if auto else 'manual-v1'
                        cfg['hospital_mapping_audit']=audit
                        dataset=get_or_create_dataset(store,api,cfg)
                    st.session_state['esm_selected_dataset']=dataset['id']
                    st.success(f"Datensatz {dataset['id']} vorbereitet: {len(dataset['institutions'])} Institutionen.")
            except (ValueError, json.JSONDecodeError):
                st.error('Konfiguration ungültig: Jahre, Länderauswahl, Snapshot und Institutions-JSON prüfen.')
            except RuntimeError as e:
                st.error(str(e))
            except Exception:
                st.error('Datensatz konnte nicht vorbereitet werden. Key, API-Limit, Verbindung und Institutionenfilter prüfen.')
            finally:
                if api: api.session.close(); report(api)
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
    if 'CH' in cfg.get('countries',[]) and not cfg.get('hospital_mapping_version'):
        st.warning('Älterer Datensatz ohne automatische Klinikzuordnung. Für konsolidierte Ergebnisse einen neuen Datensatz vorbereiten.')
    if cfg.get('hospital_mapping_version')=='ch-curated-v1' and any(c!='CH' for c in cfg['countries']):
        st.warning('Klinikzuordnung automatisch nur für die Schweiz. Für einen fairen internationalen Vergleich ausländische Kliniken ergänzen oder eine separate Analyse ohne Klinikzuordnung erheben.')
    if cfg.get('hospital_mapping_audit'):
        with st.expander('Aufgelöste Schweizer Klinikzuordnungen',expanded=True):
            st.dataframe(pd.DataFrame(cfg['hospital_mapping_audit']),hide_index=True)
            st.caption('Nicht eindeutig identifizierte Spezialkliniken fehlen; manuell ergänzen. Manuelle Überschreibungen sind in der effektiven Konfiguration dokumentiert.')
    with st.expander('Institutionen und Abfragekonfiguration'):
        st.dataframe(pd.DataFrame(dataset['institutions']),hide_index=True)
        st.json(cfg)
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
    runnable=enabled and bool(dsn or cfg.get('pilot'))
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
