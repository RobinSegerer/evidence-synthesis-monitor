import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go
from storage import Store
from analysis import prepare,aggregate,normalized,fit_nb,LABELS,METRICS
from admin_ui import render_admin, secret
from affiliations import FOCUS, focus_label
st.set_page_config(page_title='Evidence Synthesis Monitor',layout='wide')
st.title('Evidence Synthesis Monitor')
st.caption('Bibliometrisches Benchmarking · OpenAlex')
def go_to_collection():
    st.session_state['esm_page']='Datenerhebung (Admin)'

page=st.sidebar.radio('Bereich',['Datenerhebung (Admin)','Analyse'],key='esm_page')
if page=='Datenerhebung (Admin)':
    render_admin()
    st.stop()
with st.sidebar:
    minimum=st.number_input('Mindestpublikationen im gesamten Zeitraum',min_value=1,value=100,step=50)
    allow_partial=st.checkbox('Unvollständige Region explorativ zulassen',value=False,help='Nur Institutionen mit sämtlichen Jahren werden berücksichtigt.')
try:
    store=Store(dsn=secret('ESM_DATABASE_URL')); datasets=store.datasets()
except Exception:
    st.error('Datenbankverbindung fehlgeschlagen. Verbindungsdaten prüfen.'); st.stop()
if not datasets:
    st.info('Noch keine OpenAlex-Daten gespeichert. Starte zuerst eine Datenerhebung.')
    st.button('Zur Datenerhebung',on_click=go_to_collection,type='primary')
    st.stop()
names={d['id']:f"Field {d['config']['field_id']} · {d['config']['start']}–{d['config']['end']} · {d['config']['language']} · {d['id']}" for d in datasets}
id=st.sidebar.selectbox('Datensatz',list(names),format_func=names.get); dataset=next(d for d in datasets if d['id']==id); slices=store.slices(id)
if not slices:
    st.info('Die Institutionenliste ist vorbereitet, aber noch keine Institution-Jahr-Zelle wurde erhoben.')
    st.button('Datenerhebung starten oder fortsetzen',on_click=go_to_collection,type='primary')
    st.stop()
cfg=dataset['config']; frame,works,quality=prepare(dataset,slices,minimum)
if cfg.get('institution_universe')=='cwts-2026':
    st.caption('CWTS Leiden 2026 · '+('konsolidierte institutionelle Einheiten' if cfg.get('hospital_mapping_version')=='cwts-2026-full-count-v1' else 'direkte Universitätsaffiliation')+' · Full Counting')
elif cfg.get('hospital_mapping_version')=='ch-curated-v1' and any(c!='CH' for c in cfg['countries']):
    st.warning('Klinikzuordnung automatisch nur Schweiz. Internationale Vergleiche können durch uneinheitliche institutionelle Abgrenzung verzerrt sein.')
elif 'CH' in cfg.get('countries',[]) and not cfg.get('hospital_mapping_version'):
    st.warning('Dieser ältere Datensatz wurde ohne die neue automatische Klinikzuordnung erhoben.')
st.caption(f"Field {cfg['field_id']} · {cfg['start']}–{cfg['end']} · Sprache: {cfg['language']} · Snapshot: {cfg['snapshot']}")
if cfg.get('pilot'): st.warning('Pilotdatensatz – kein repräsentativer regionaler Benchmark.')
if quality['missing']:
    st.warning(f"{quality['missing']} von {quality['total']} Institutionen sind unvollständig. Fehlende Zellen werden nie als Null interpretiert.")
    if not allow_partial:
        st.button('Datenerhebung fortsetzen',on_click=go_to_collection)
        st.stop()
if frame.empty: st.info('Keine vollständig erhobenen Institutionen über dem Mindestwert.'); st.stop()
a=normalized(frame); years=aggregate(frame,['year']); countries=sorted(a.country.dropna().unique()); chosen=st.sidebar.multiselect('Angezeigte Länder (Referenz bleibt unverändert)',countries,default=countries); visible=a[a.country.isin(chosen)]
if visible.empty: st.stop()
options=visible.sort_values('name').institution.tolist(); labels=dict(zip(a.institution,a.name))
focus_ids=[i for i in FOCUS if i in options]
default=focus_ids or [i for i in options if a.loc[a.institution==i,'country'].iloc[0]=='CH'][:8] or options[:5]
selected=st.sidebar.multiselect('Weitere Institutionen für Detailplots',options,default=default,format_func=labels.get,key='esm_detail_'+id)
selected=list(dict.fromkeys(focus_ids+selected))
visible=visible.copy(); visible['focus_label']=visible.institution.map(focus_label)
if 'CH' in chosen:
    missing=[name for i,name in FOCUS.items() if i not in options]
    if missing: st.info('Fokusinstitutionen derzeit nicht in der Analyse (unvollständig, unter Mindestschwelle oder nicht im Datensatz): '+', '.join(missing))
def label_focus(fig, data, x, y):
    positions={'Basel':(-38,-28),'Bern':(38,-28),'Zürich':(38,30)}
    for _,r in data.iterrows():
        label=focus_label(r['institution'])
        if label and pd.notna(r[x]) and pd.notna(r[y]):
            ax,ay=positions[label]
            fig.add_annotation(x=float(r[x]),y=float(r[y]),text='<b>'+label+'</b>',showarrow=True,arrowhead=0,ax=ax,ay=ay,bgcolor='rgba(255,255,255,0.9)',font=dict(color='#182c49',size=13))
    return fig

st.caption(f"Referenz: {len(a)} vollständig erfasste Institutionen. Full Counting; eine Kooperation zählt für jede beteiligte Institution.")
c1,c2,c3,c4=st.columns(4)
c1.metric('Institutionen',len(visible)); c2.metric('Publikationszuordnungen',f'{visible.n.sum():,}'); c3.metric('SR-Label',f'{100*visible.sr.sum()/visible.n.sum():.2f}%'); c4.metric('MA-Label',f'{100*visible.ma.sum()/visible.n.sum():.2f}%')
tabs=st.tabs(['SR–MA-Diskrepanz','Benchmarking','Zeittrends','Subfields','Weitere Indikatoren','Fachvergleich','Daten & Export'])
with tabs[0]:
    st.subheader('Systematic Reviews und Meta-Analysen: Überschneidung und Diskrepanz')
    st.markdown('Die Klassifikation bezieht sich auf **Titelbezeichnungen**, nicht auf den Nachweis systematischer Methodik. Eine Meta-Analyse kann systematisch durchgeführt worden sein, ohne dies im Titel zu nennen.')
    z=visible[visible.institution.isin(selected)] if selected else visible
    cols=['sr_only','both','ma_only','other']; long=z.melt(id_vars=['name','n'],value_vars=cols,var_name='category',value_name='count'); long['share']=100*long['count']/long.n; long['category']=long.category.map(LABELS)
    st.plotly_chart(px.bar(long,x='share',y='name',color='category',orientation='h',labels={'share':'Pro 100 Publikationen','name':'Institution','category':'Titelkategorie'},hover_data=['count'],category_orders={'category':[LABELS[m] for m in cols]}),use_container_width=True)
    srma_fig=px.scatter(visible,x='sr_pct',y='ma_pct',color='country',size='n',hover_name='name',hover_data=['both','sr_only','ma_only'],labels={'sr_pct':'Systematic Reviews pro 100 Publikationen','ma_pct':'Meta-Analysen pro 100 Publikationen'}).add_shape(type='line',x0=0,y0=0,x1=max(visible.sr_pct.max(),visible.ma_pct.max()),y1=max(visible.sr_pct.max(),visible.ma_pct.max()),line=dict(dash='dash',color='gray'))
    st.plotly_chart(label_focus(srma_fig,visible,'sr_pct','ma_pct'),use_container_width=True)
    st.subheader('Feld- und jahresbereinigte Diskrepanz')
    choice=st.radio('Diskrepanzmass',['adjusted_gap_pp','norm_gap','ma_minus_sr_pp'],format_func={'adjusted_gap_pp':'Beobachtete minus erwartete MA–SR-Differenz (Prozentpunkte)','norm_gap':'O/E(MA) minus O/E(SR)','ma_minus_sr_pp':'Unbereinigte MA–SR-Differenz (Prozentpunkte)'}.get,horizontal=False)
    zz=z.sort_values(choice); st.plotly_chart(px.bar(zz,x=choice,y='name',color='country',orientation='h',hover_data=['sr','ma','exp_sr','exp_ma','oe_sr','oe_ma']).add_vline(x=0,line_dash='dash'),use_container_width=True)
    st.caption('Positiv = relativ mehr MA- als SR-Labels gegenüber der Referenz. Kein Qualitätsindikator; keine Aussage über fehlende systematische Suche.')
    tablecols=['name','country','n','sr','ma','both','sr_only','ma_only','ma_sr_ratio','ma_minus_sr_pp','adjusted_gap_pp','oe_sr','oe_ma','norm_gap','sr_among_ma_pct']
    st.dataframe(visible[tablecols].round(3),hide_index=True,use_container_width=True)
with tabs[1]:
    metric=st.selectbox('Zielgrösse',METRICS,format_func=LABELS.get)
    try:
        scores,curve,stats=fit_nb(a,metric); ss=scores[scores.country.isin(chosen)].copy(); ss['label']=np.where(ss.institution.isin(selected),ss.name,''); ss.loc[ss.institution.isin(FOCUS),'label']=ss.loc[ss.institution.isin(FOCUS),'institution'].map(FOCUS)
        fig=go.Figure(); fig.add_trace(go.Scatter(x=curve.n,y=curve.pi_low,line=dict(dash='dash',color='gray'),name='95%-Vorhersagegrenzen')); fig.add_trace(go.Scatter(x=curve.n,y=curve.pi_high,line=dict(dash='dash',color='gray'),showlegend=False)); fig.add_trace(go.Scatter(x=curve.n,y=curve.ci_low,line=dict(width=0),showlegend=False)); fig.add_trace(go.Scatter(x=curve.n,y=curve.ci_high,fill='tonexty',line=dict(width=0),name='95%-KI Erwartung')); fig.add_trace(go.Scatter(x=curve.n,y=curve.expected,line=dict(color='black'),name='NB2-Erwartung'))
        for country,g in ss.groupby('country'):
            fig.add_trace(go.Scatter(x=g.n,y=g[metric],mode='markers+text',text=g.label,textposition='top center',name=country,customdata=g[['name','oe','mid_quantile']],hovertemplate='%{customdata[0]}<br>Publikationen %{x}<br>Reviews %{y}<br>O/E %{customdata[1]:.2f}<br>Quantilscore %{customdata[2]:.2f}<extra></extra>'))
        fig.update_layout(xaxis_type='log',xaxis_title='Publikationszahl (log)',yaxis_title=LABELS[metric]); st.plotly_chart(fig,use_container_width=True)
        st.write(f"Elastizität β = {stats['slope']:.3f} (95%-KI {stats['slope_low']:.3f}–{stats['slope_high']:.3f}); Test β=1: p={stats['p_proportional']:.3g}; α={stats['alpha']:.3f}")
        st.caption('MLE-NB2; bedingte Vorhersageintervalle ohne Parameterschätzunsicherheit. Mid-Quantilscore deskriptiv; kein formaler Ausreissertest.')
        st.dataframe(ss[['name','n',metric,'expected','oe','mid_quantile','prediction_low','prediction_high']].sort_values('mid_quantile').round(3),hide_index=True)
    except Exception as e: st.info(f'Modell nicht verfügbar ({type(e).__name__}); deskriptive Auswertung bleibt verfügbar.')
    st.subheader('Subfield- und jahresnormalisierte O/E-Werte')
    zz=visible[visible.institution.isin(selected)] if selected else visible; st.plotly_chart(px.bar(zz.sort_values('oe_'+metric),x='oe_'+metric,y='name',color='country',orientation='h').add_vline(x=1,line_dash='dash'),use_container_width=True)
with tabs[2]:
    metric2=st.selectbox('Zeittrend-Indikator',['sr_pct','ma_pct','all_syntheses_pct','scoping_pct','ma_minus_sr_pp','sr_among_ma_pct']); rolling=st.checkbox('Gepoolte gleitende 3-Jahres-Fenster',value=False)
    v=frame[frame.institution.isin(selected)]; t=aggregate(v,['institution','name','year']) if not v.empty else pd.DataFrame(); ref=aggregate(frame,['year']); ref['name']='Gesamtreferenz'; t=pd.concat([t,ref],ignore_index=True)
    if rolling:
        from analysis import add_indicators
        parts=[]
        for name,g in t.groupby('name'):
            g=g.sort_values('year').copy(); g[['n',*METRICS]]=g[['n',*METRICS]].rolling(3,min_periods=3).sum(); parts.append(add_indicators(g))
        t=pd.concat(parts,ignore_index=True)
    st.plotly_chart(px.line(t,x='year',y=metric2,color='name',markers=True),use_container_width=True)
    st.caption('Referenz gepoolt nach Publikationszuordnungen; institutionelle Stichprobe über den gesamten Zeitraum konstant.')
with tabs[3]:
    sf=aggregate(frame,['subfield']); st.dataframe(sf.round(3),hide_index=True); st.plotly_chart(px.scatter(sf,x='sr_pct',y='ma_pct',size='n',hover_name='subfield'),use_container_width=True)
    st.caption('Subfield-ID aus OpenAlex primary_topic. Die normalisierten Erwartungswerte verwenden Subfield × Jahr.')
with tabs[4]:
    st.subheader('SR-Label unter Meta-Analysen')
    zz=visible[visible.ma>=5].copy(); zz['label']=zz.name+' (n='+zz.ma.astype(str)+')'; zz['lo']=zz.sr_among_ma_pct-zz.sr_among_ma_low; zz['hi']=zz.sr_among_ma_high-zz.sr_among_ma_pct
    st.plotly_chart(px.scatter(zz,x='sr_among_ma_pct',y='label',error_x='hi',error_x_minus='lo',color='country',range_x=[0,100],labels={'sr_among_ma_pct':'MA mit SR-Label (%)'}),use_container_width=True)
    st.caption('Wilson-Intervalle; n≥5. Keine Aussage zur methodischen Qualität; Publikationen sind wegen Kooperationen nicht unabhängig.')
    if not works.empty:
        w=works[works.institution.isin(visible.institution)].copy(); lead=w.groupby(['name']).agg(n=('id','size'),first=('first','sum'),corresponding=('corresponding','sum'),corresponding_reported=('corresponding_reported','sum'),oa_known=('oa','count'),oa=('oa','sum')).reset_index(); st.dataframe(lead,hide_index=True); st.caption('Erst-/Korrespondenzautorenschaft: erfasste Metadaten, nicht zwingend vollständige Autorenschaft.')
with tabs[5]:
    st.subheader('Direkter Fachvergleich bei identischen Institutionen')
    def comparable(d):
        keys=['start','end','countries','language','min_all_works','pilot','extra_affiliations','include','exclude','snapshot','taxonomy_version','search_terms','filter_version','hospital_mapping_version','institution_universe','institution_source_hash']
        return d['config']['field_id']!=cfg['field_id'] and all(d['config'].get(k)==cfg.get(k) for k in keys)
    others=[d for d in datasets if comparable(d)]
    if not others: st.info('Kein weiterer Datensatz mit identischen Abfrageparametern vorhanden.')
    else:
        otherid=st.selectbox('Vergleichsdatensatz',[d['id'] for d in others],format_func=names.get)
        otherds=next(d for d in others if d['id']==otherid); otherframe,_,oq=prepare(otherds,store.slices(otherid),minimum)
        if (oq['missing'] or quality['missing']) and not allow_partial: st.warning('Vergleichsdatensatz unvollständig.')
        else:
            common=set(frame.institution)&set(otherframe.institution)
            if not common: st.info('Keine gemeinsamen Institutionen über dem Mindestwert.')
            else:
                aa=normalized(frame[frame.institution.isin(common)]); bb=normalized(otherframe[otherframe.institution.isin(common)])
                aa['field']='Field '+str(cfg['field_id']); bb['field']='Field '+str(otherds['config']['field_id']); both=pd.concat([aa,bb]); pooled=aggregate(both,['field']); st.dataframe(pooled[['field','n','sr','ma','both','sr_pct','ma_pct','ma_minus_sr_pp','sr_among_ma_pct']].round(3),hide_index=True)
                metric3=st.selectbox('Fachvergleich-Indikator',['sr_pct','ma_pct','ma_minus_sr_pp','adjusted_gap_pp','oe_sr','oe_ma','sr_among_ma_pct']); compare=aa[['institution','name','country',metric3]].merge(bb[['institution',metric3]],on='institution',suffixes=('_a','_b')); compare=compare[compare.country.isin(chosen)]
                st.plotly_chart(px.scatter(compare,x=metric3+'_a',y=metric3+'_b',hover_name='name',color='country',text=compare.institution.map(focus_label),labels={metric3+'_a':aa.field.iloc[0],metric3+'_b':bb.field.iloc[0]}).update_traces(textposition='top center'),use_container_width=True)
                st.caption(f'{len(common)} gemeinsame Institutionen, Referenzen je Fach neu berechnet. Unterschiedliche Fachgrössen und Kooperationsprofile bleiben relevant.')
                st.download_button('Fachvergleich CSV',compare.to_csv(index=False).encode('utf-8-sig'),file_name='field_comparison.csv')
with tabs[6]:
    st.json(dict(dataset=dataset['id'],config=cfg,quality=quality)); st.dataframe(visible,hide_index=True)
    for title,df in [('Institutionen und Scores',a),('Subfield-Jahr-Zellen',frame),('Erkannte Titel',works)]:
        st.download_button(title+' (CSV)',df.to_csv(index=False).encode('utf-8-sig'),file_name=f'{dataset["id"]}_{title.split()[0]}.csv',mime='text/csv')
    if not works.empty: st.dataframe(works[['name','year','title','doi','sr','ma','both']].head(2000),hide_index=True)
