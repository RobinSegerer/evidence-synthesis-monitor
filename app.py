import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go
from storage import Store
from analysis import prepare,aggregate,normalized,fit_nb,METRICS
from admin_ui import render_admin, secret
from affiliations import FOCUS, focus_label
st.set_page_config(page_title='Evidence Synthesis Monitor',layout='wide')

# Presentation settings are session-local; no database writes or API calls.
FIELD_NAMES = {27: 'Medicine', 32: 'Psychology'}
def field_name(i):
    return FIELD_NAMES.get(int(i), f'OpenAlex field {i}') if str(i).isdigit() else str(i)

DISPLAY = {
    'name':'Institution', 'country':'Country (ISO code)', 'n':'Publication counts (full counting)',
    'year':'Publication year', 'subfield':'OpenAlex subfield (ID)', 'count':'Count',
    'share':'Share of all publications (%)', 'category':'Title category',
    'label':'Institution (number of meta-analyses)',
    'sr_among_ma_pct':'Meta-analyses with an SR label (%)',
    'ma_among_sr_pct':'Systematic reviews with an MA label (%)',
    'ma_minus_sr_pp':'MA share minus SR share (percentage points)',
    'adjusted_gap_pp':'Observed minus expected MA–SR gap (percentage points)',
    'norm_gap':'MA O/E ratio minus SR O/E ratio',
    'expected_gap_pp':'Expected MA–SR gap (percentage points)',
    'ma_sr_ratio':'MA-to-SR ratio', 'expected':'Expected count',
    'oe':'Observed / expected (O/E)', 'mid_quantile':'Mid-quantile residual',
    'prediction_low':'Lower prediction limit', 'prediction_high':'Upper prediction limit',
    'hi':'Distance to upper Wilson limit (percentage points)',
    'lo':'Distance to lower Wilson limit (percentage points)',
    'field':'Field', 'overlap_pct':'Overlap between SR and MA labels (%)',
    'discordance_pct':'Directional discordance (%)', 'institution':'OpenAlex institution ID',
    'sr_among_ma_low':'Lower Wilson limit (%)','sr_among_ma_high':'Upper Wilson limit (%)',
    'first':'First authorship count','corresponding':'Corresponding authorship count',
    'corresponding_reported':'Corresponding authorship reported','oa_known':'Open access status known','oa':'Open access count','title':'Title','doi':'DOI',
}
METRIC_NAMES = {
    'sr':'Systematic reviews (SR label)', 'ma':'Meta-analyses (MA label)',
    'all_syntheses':'Identified evidence syntheses', 'scoping':'Scoping reviews',
    'sr_only':'SR label only','ma_only':'MA label only','both':'Both SR and MA labels',
    'other':'Other evidence syntheses (neither SR nor MA label)',
}
for m, label in METRIC_NAMES.items():
    DISPLAY[m] = label + ' (count)'
    DISPLAY[m+'_pct'] = label + ' (% of all publications)'
    DISPLAY['exp_'+m] = label + ' (expected count)'
    DISPLAY['oe_'+m] = label + ' (observed / expected, O/E)'

def display_label(k):
    return DISPLAY.get(k,k)

def readable_table(df):
    return df.rename(columns=DISPLAY)

@st.fragment
def chart_editor(fig, chart_id, title, x_label, y_label, legend_label='Country (ISO code)',
                 numeric_axes=('x','y'), model=False):
    # Fragment reruns must start from an unmodified figure and never reload stored data.
    fig = go.Figure(fig)
    key = 'chart_' + str(dataset['id']) + '_' + chart_id + '_'
    with st.expander('Customize chart · '+title):
        title_text = st.text_input('Chart title', title, key=key+'title')
        a,b = st.columns(2)
        xt = a.text_input('X-axis label', x_label, key=key+'x')
        yt = b.text_input('Y-axis label', y_label, key=key+'y')
        lt = a.text_input('Legend title', legend_label, key=key+'legend')
        show = b.checkbox('Show legend', True, key=key+'show')
        a,b,c = st.columns(3)
        height = a.slider('Chart height (px)', 320,1600,520,40,key=key+'height')
        font = b.slider('Font size (px)',10,24,14,key=key+'font')
        theme = c.selectbox('Theme',['plotly_white','simple_white','plotly_dark','ggplot2'],
            format_func={'plotly_white':'White with grid','simple_white':'Minimal white','plotly_dark':'Dark','ggplot2':'Grey with grid'}.get,key=key+'theme')
        a,b,c = st.columns(3)
        palette = a.selectbox('Colour palette',['Original','Plotly','D3','Safe','Dark24','Set2'],key=key+'palette')
        grid = b.checkbox('Show gridlines',True,key=key+'grid')
        angle = c.selectbox('Rotate x-axis tick labels',[0,-30,-45,-90],key=key+'angle')
        a,b = st.columns(2)
        pos = a.selectbox('Legend position',['Right','Below','Above'],key=key+'position')
        b.caption('Image export settings are available below.')
        edit = st.checkbox('Edit titles and annotations directly in the chart',False,key=key+'edit')
        if edit:
            st.caption('Direct edits are temporary. Use the settings above for reproducible exports.')
        ranges = {}
        for axis in numeric_axes:
            raw = st.text_input(f'{axis.upper()} axis: minimum; maximum (optional)', '',key=key+'range_'+axis,
                help='Example: 0; 10. Leave blank for the default range. For logarithmic axes, enter positive values in original units.')
            if raw.strip():
                try:
                    lo,hi = [float(v.strip().replace(',','.')) for v in raw.split(';')]
                    if not np.isfinite([lo,hi]).all() or lo>=hi: raise ValueError
                    if getattr(fig.layout,axis+'axis').type=='log':
                        if lo<=0: raise ValueError
                        lo,hi = np.log10([lo,hi])
                    ranges[axis] = [float(lo),float(hi)]
                except ValueError:
                    st.warning(f'Invalid range for the {axis.upper()} axis. The default range is retained.')
    legend = dict(orientation='v',x=1.02,y=1,xanchor='left',yanchor='top')
    if pos!='Right':
        legend = dict(orientation='h',x=0,xanchor='left',y=1.04 if pos=='Above' else -0.25,
                      yanchor='bottom' if pos=='Above' else 'top')
    fig.update_layout(template=theme,title=dict(text=title_text,x=0.02),height=height,font=dict(size=font),
        showlegend=show,legend_title_text=lt,legend=legend,margin=dict(l=24,r=24,t=100,b=110 if pos=='Below' else 45))
    fig.update_xaxes(title_text=xt,automargin=True,showgrid=grid,tickangle=angle)
    fig.update_yaxes(title_text=yt,automargin=True,showgrid=grid)
    for axis, bounds in ranges.items():
        fig.update_layout(**{axis+'axis':dict(range=bounds,autorange=False)})
    if palette!='Original':
        colors = getattr(px.colors.qualitative,palette)
        groups = {}
        for trace in fig.data:
            if model and 'markers' not in (getattr(trace,'mode',None) or ''): continue
            group = trace.legendgroup or trace.name or str(len(groups))
            if group not in groups: groups[group]=colors[len(groups)%len(colors)]
            if trace.type=='bar': trace.marker.color=groups[group]
            elif trace.type in ('scatter','scattergl'):
                trace.marker.color=groups[group]; trace.line.color=groups[group]
    if model and theme=='plotly_dark':
        for trace in fig.data:
            if trace.name=='NB2 expected count': trace.line.color='#f2f2f2'
    fmt = st.radio('Download image format', ['png','svg'], format_func=str.upper, horizontal=True, key=key+'format_v2')
    st.caption('Click the camera icon in the chart toolbar to download the selected image format at 2× resolution.')
    st.plotly_chart(fig,use_container_width=True,key=key+'plot',theme=None,
        config={'displaylogo':False,'displayModeBar':True,'scrollZoom':True,'editable':edit,
                'toImageButtonOptions':{'format':fmt,'filename':chart_id,'scale':2}})
    st.download_button('Download editable Plotly JSON',fig.to_json(),file_name=chart_id+'.json',
        mime='application/json',key=key+'export',on_click='ignore',
        help='Includes plotted values and settings for later editing.')


st.title('Evidence Synthesis Monitor')
st.caption('Bibliometric benchmarking · OpenAlex')
def go_to_collection():
    st.session_state['esm_page_simple']='Data collection'

page=st.sidebar.radio('Section',['Data collection','Analysis'],key='esm_page_simple')
if page=='Data collection':
    render_admin()
    st.stop()
with st.sidebar:
    minimum=st.number_input('Minimum publications over the entire period',min_value=1,value=100,step=50)
    allow_partial=st.checkbox('Allow incomplete regions (exploratory analysis)',value=False,help='Only institutions with complete coverage of all years are included.')
try:
    store=Store(dsn=secret('ESM_DATABASE_URL')); datasets=store.datasets()
except Exception:
    st.error('Database connection failed. Check connection settings.'); st.stop()
if not datasets:
    st.info('No OpenAlex data stored yet. Start data collection first.')
    st.button('Go to data collection',on_click=go_to_collection,type='primary')
    st.stop()
names={d['id']:f"{field_name(d['config']['field_id'])} · {d['config']['start']}–{d['config']['end']} · {d['config']['language']} · {d['id']}" for d in datasets}
id=st.sidebar.selectbox('Dataset',list(names),format_func=names.get); dataset=next(d for d in datasets if d['id']==id); slices=store.slices(id)
if not slices:
    st.info('The institution list is ready, but no institution-year cell has been collected yet.')
    st.button('Start or resume data collection',on_click=go_to_collection,type='primary')
    st.stop()
cfg=dataset['config']; frame,works,quality=prepare(dataset,slices,minimum)
if cfg.get('institution_universe')=='cwts-2026':
    st.caption('CWTS Leiden 2026 · '+('Consolidated institutional units' if cfg.get('hospital_mapping_version')=='cwts-2026-full-count-v1' else 'Direct university affiliation')+' · Full Counting')
elif cfg.get('hospital_mapping_version')=='ch-curated-v1' and any(c!='CH' for c in cfg['countries']):
    st.warning('Automatic hospital mapping applies only to Switzerland. International comparisons may be affected by inconsistent institutional boundaries.')
elif 'CH' in cfg.get('countries',[]) and not cfg.get('hospital_mapping_version'):
    st.warning('This older dataset was collected without automatic hospital mapping.')
st.caption(f"{field_name(cfg['field_id'])} · {cfg['start']}–{cfg['end']} · Language: {cfg['language']} · Snapshot: {cfg['snapshot']}")
if cfg.get('pilot'): st.warning('Pilot dataset – not a representative regional benchmark.')
if quality['missing']:
    st.warning(f"{quality['missing']} of {quality['total']} institutions have incomplete coverage. Missing cells are never treated as zero.")
    if not allow_partial:
        st.button('Resume data collection',on_click=go_to_collection)
        st.stop()
if frame.empty: st.info('No fully collected institutions meet the minimum publication count.'); st.stop()
a=normalized(frame); years=aggregate(frame,['year']); countries=sorted(a.country.dropna().unique()); chosen=st.sidebar.multiselect('Countries displayed (reference remains unchanged)',countries,default=countries); visible=a[a.country.isin(chosen)]
if visible.empty: st.stop()
options=visible.sort_values('name').institution.tolist(); labels=dict(zip(a.institution,a.name))
focus_ids=[i for i in FOCUS if i in options]
default=focus_ids or [i for i in options if a.loc[a.institution==i,'country'].iloc[0]=='CH'][:8] or options[:5]
selected=st.sidebar.multiselect('Institutions for detailed charts',options,default=default,format_func=labels.get,key='esm_detail_'+id)
selected=list(dict.fromkeys(focus_ids+selected))
visible=visible.copy(); visible['focus_label']=visible.institution.map(focus_label)
if 'CH' in chosen:
    missing=[name for i,name in FOCUS.items() if i not in options]
    if missing: st.info('Focus institutions not included (incomplete, below threshold, or absent from dataset): '+', '.join(missing))
def label_focus(fig, data, x, y):
    positions={'Basel':(-38,-28),'Bern':(38,-28),'Zürich':(38,30)}
    for _,r in data.iterrows():
        label=focus_label(r['institution'])
        if label and pd.notna(r[x]) and pd.notna(r[y]):
            ax,ay=positions[label]
            fig.add_annotation(x=float(r[x]),y=float(r[y]),text='<b>'+label+'</b>',showarrow=True,arrowhead=0,ax=ax,ay=ay,bgcolor='rgba(255,255,255,0.9)',font=dict(color='#182c49',size=13))
    return fig

st.caption(f"Reference: {len(a)} fully collected institutions. Full counting: a collaboration counts for each participating institution.")
c1,c2,c3,c4=st.columns(4)
c1.metric('Institutions',len(visible)); c2.metric('Publication counts (full counting)',f'{visible.n.sum():,}'); c3.metric('SR label',f'{100*visible.sr.sum()/visible.n.sum():.2f}%'); c4.metric('MA label',f'{100*visible.ma.sum()/visible.n.sum():.2f}%')
tabs=st.tabs(['SR–MA gap','Benchmarking','Trends over time','Subfields','Additional indicators','Field comparison','Data & export'])
with tabs[0]:
    st.subheader('Systematic reviews and meta-analyses: overlap and gap')
    st.markdown('Classification is based on **title labels**, not evidence of systematic methodology. A meta-analysis may have been conducted systematically without stating this in its title.')
    z=visible[visible.institution.isin(selected)] if selected else visible
    cols=['sr_only','both','ma_only','other']; long=z.melt(id_vars=['name','n'],value_vars=cols,var_name='category',value_name='count'); long['share']=100*long['count']/long.n; long['category']=long.category.map(METRIC_NAMES)
    chart_editor(px.bar(long,x='share',y='name',color='category',orientation='h',labels=DISPLAY,hover_data=['count'],category_orders={'category':[METRIC_NAMES[m] for m in cols]}),'categories','Evidence syntheses by title category',DISPLAY['share'],DISPLAY['name'],'Title category',numeric_axes=('x',))
    srma_fig=px.scatter(visible,x='sr_pct',y='ma_pct',color='country',size='n',hover_name='name',hover_data=['both','sr_only','ma_only'],labels=DISPLAY).add_shape(type='line',x0=0,y0=0,x1=max(visible.sr_pct.max(),visible.ma_pct.max()),y1=max(visible.sr_pct.max(),visible.ma_pct.max()),line=dict(dash='dash',color='gray'))
    chart_editor(label_focus(srma_fig,visible,'sr_pct','ma_pct'),'sr_ma','Systematic reviews and meta-analyses compared',DISPLAY['sr_pct'],DISPLAY['ma_pct'])
    st.subheader('Field- and year-adjusted gap')
    choice=st.radio('Gap measure',['adjusted_gap_pp','norm_gap','ma_minus_sr_pp'],format_func={'adjusted_gap_pp':'Observed minus expected MA–SR gap (percentage points)','norm_gap':'O/E(MA) minus O/E(SR)','ma_minus_sr_pp':'Unadjusted MA–SR gap (percentage points)'}.get,horizontal=False)
    zz=z.sort_values(choice); chart_editor(px.bar(zz,x=choice,y='name',color='country',orientation='h',labels=DISPLAY,hover_data=['sr','ma','exp_sr','exp_ma','oe_sr','oe_ma']).add_vline(x=0,line_dash='dash'),'gap_'+choice,'Gap between MA and SR labels',display_label(choice),'Institution',numeric_axes=('x',))
    st.caption('Positive values indicate a higher MA than SR share (unadjusted gap), or relatively more MA labels compared with the reference (adjusted measures). Not a quality indicator.')
    tablecols=['name','country','n','sr','ma','both','sr_only','ma_only','ma_sr_ratio','ma_minus_sr_pp','adjusted_gap_pp','oe_sr','oe_ma','norm_gap','sr_among_ma_pct']
    st.dataframe(readable_table(visible[tablecols].round(3)),hide_index=True,use_container_width=True)
with tabs[1]:
    metric=st.selectbox('Outcome',METRICS,format_func=METRIC_NAMES.get)
    try:
        scores,curve,stats=fit_nb(a,metric); ss=scores[scores.country.isin(chosen)].copy(); ss['label']=np.where(ss.institution.isin(selected),ss.name,''); ss.loc[ss.institution.isin(FOCUS),'label']=ss.loc[ss.institution.isin(FOCUS),'institution'].map(FOCUS)
        fig=go.Figure(); fig.add_trace(go.Scatter(x=curve.n,y=curve.pi_low,line=dict(dash='dash',color='gray'),name='95% prediction limits')); fig.add_trace(go.Scatter(x=curve.n,y=curve.pi_high,line=dict(dash='dash',color='gray'),showlegend=False)); fig.add_trace(go.Scatter(x=curve.n,y=curve.ci_low,line=dict(width=0),showlegend=False)); fig.add_trace(go.Scatter(x=curve.n,y=curve.ci_high,fill='tonexty',line=dict(width=0),name='95% confidence interval for the expected count')); fig.add_trace(go.Scatter(x=curve.n,y=curve.expected,line=dict(color='black'),name='NB2 expected count'))
        for country,g in ss.groupby('country'):
            fig.add_trace(go.Scatter(x=g.n,y=g[metric],mode='markers+text',text=g.label,textposition='top center',name=country,customdata=g[['name','oe','mid_quantile']],hovertemplate='%{customdata[0]}<br>Publications %{x}<br>Count %{y}<br>O/E %{customdata[1]:.2f}<br>Quantile score %{customdata[2]:.2f}<extra></extra>'))
        fig.update_layout(xaxis_type='log',xaxis_title='Publication count (log scale)',yaxis_title=display_label(metric)); chart_editor(fig,'nb_'+metric,'Negative binomial benchmark: '+METRIC_NAMES[metric],'Publication count (log scale)',display_label(metric),'',model=True)
        st.write(f"Elasticity β = {stats['slope']:.3f} (95% CI {stats['slope_low']:.3f}–{stats['slope_high']:.3f}); Test β=1: p={stats['p_proportional']:.3g}; α={stats['alpha']:.3f}")
        st.caption('MLE-NB2; conditional prediction intervals exclude parameter uncertainty. Mid-quantile scores are descriptive, not formal outlier tests.')
        st.dataframe(readable_table(ss[['name','n',metric,'expected','oe','mid_quantile','prediction_low','prediction_high']].sort_values('mid_quantile').round(3)),hide_index=True)
    except Exception as e: st.info(f'Model unavailable ({type(e).__name__}); descriptive analysis remains available.')
    st.subheader('Subfield- and year-normalized O/E ratios')
    zz=visible[visible.institution.isin(selected)] if selected else visible; chart_editor(px.bar(zz.sort_values('oe_'+metric),x='oe_'+metric,y='name',color='country',orientation='h',labels=DISPLAY).add_vline(x=1,line_dash='dash'),'oe_'+metric,'Field- and year-normalized benchmark: '+METRIC_NAMES[metric],display_label('oe_'+metric),'Institution',numeric_axes=('x',))
with tabs[2]:
    metric2=st.selectbox('Trend indicator',['sr_pct','ma_pct','all_syntheses_pct','scoping_pct','ma_minus_sr_pp','sr_among_ma_pct'],format_func=display_label); rolling=st.checkbox('Pooled rolling three-year windows',value=False)
    v=frame[frame.institution.isin(selected)]; t=aggregate(v,['institution','name','year']) if not v.empty else pd.DataFrame(); ref=aggregate(frame,['year']); ref['name']='Overall reference'; t=pd.concat([t,ref],ignore_index=True)
    if rolling:
        from analysis import add_indicators
        parts=[]
        for name,g in t.groupby('name'):
            g=g.sort_values('year').copy(); g[['n',*METRICS]]=g[['n',*METRICS]].rolling(3,min_periods=3).sum(); parts.append(add_indicators(g))
        t=pd.concat(parts,ignore_index=True)
    chart_editor(px.line(t,x='year',y=metric2,color='name',markers=True,labels=DISPLAY).update_xaxes(tickformat='d'),'trend_'+metric2,'Trends over time: '+display_label(metric2),'Publication year',display_label(metric2),'Institution')
    st.caption('Reference pooled by publication counts; the institutional sample is constant across the period.')
with tabs[3]:
    sf=aggregate(frame,['subfield']); st.dataframe(readable_table(sf.round(3)),hide_index=True); chart_editor(px.scatter(sf,x='sr_pct',y='ma_pct',size='n',hover_name='subfield',labels=DISPLAY),'subfields','Comparison of OpenAlex subfields',DISPLAY['sr_pct'],DISPLAY['ma_pct'],'')
    st.caption('Subfield ID from OpenAlex (primary_topic). Expected counts are calculated by subfield and publication year.')
with tabs[4]:
    st.subheader('SR labels among meta-analyses')
    zz=visible[visible.ma>=5].copy(); zz['label']=zz.name+' (n='+zz.ma.astype(str)+')'; zz['lo']=zz.sr_among_ma_pct-zz.sr_among_ma_low; zz['hi']=zz.sr_among_ma_high-zz.sr_among_ma_pct
    chart_editor(px.scatter(zz,x='sr_among_ma_pct',y='label',error_x='hi',error_x_minus='lo',color='country',range_x=[0,100],labels=DISPLAY),'sr_within_ma','Share of meta-analyses with an SR label (95% Wilson intervals)',DISPLAY['sr_among_ma_pct'],DISPLAY['label'],numeric_axes=('x',))
    st.caption('Wilson intervals; n≥5. Not a measure of methodological quality; publications are not independent because of collaborations.')
    if not works.empty:
        w=works[works.institution.isin(visible.institution)].copy(); lead=w.groupby(['name']).agg(n=('id','size'),first=('first','sum'),corresponding=('corresponding','sum'),corresponding_reported=('corresponding_reported','sum'),oa_known=('oa','count'),oa=('oa','sum')).reset_index(); st.dataframe(readable_table(lead),hide_index=True); st.caption('First and corresponding authorship: recorded metadata may not cover all authors.')
with tabs[5]:
    st.subheader('Direct field comparison across the same institutions')
    def comparable(d):
        keys=['start','end','countries','language','min_all_works','pilot','extra_affiliations','include','exclude','snapshot','taxonomy_version','search_terms','filter_version','hospital_mapping_version','institution_universe','institution_source_hash']
        return d['config']['field_id']!=cfg['field_id'] and all(d['config'].get(k)==cfg.get(k) for k in keys)
    others=[d for d in datasets if comparable(d)]
    if not others: st.info('No other dataset has identical query parameters.')
    else:
        otherid=st.selectbox('Comparison dataset',[d['id'] for d in others],format_func=names.get)
        otherds=next(d for d in others if d['id']==otherid); otherframe,_,oq=prepare(otherds,store.slices(otherid),minimum)
        if (oq['missing'] or quality['missing']) and not allow_partial: st.warning('Comparison dataset is incomplete.')
        else:
            common=set(frame.institution)&set(otherframe.institution)
            if not common: st.info('No common institutions meet the minimum publication count.')
            else:
                aa=normalized(frame[frame.institution.isin(common)]); bb=normalized(otherframe[otherframe.institution.isin(common)])
                aa['field']=field_name(cfg['field_id']); bb['field']=field_name(otherds['config']['field_id']); both=pd.concat([aa,bb]); pooled=aggregate(both,['field']); st.dataframe(readable_table(pooled[['field','n','sr','ma','both','sr_pct','ma_pct','ma_minus_sr_pp','sr_among_ma_pct']].round(3)),hide_index=True)
                metric3=st.selectbox('Field comparison indicator',['sr_pct','ma_pct','ma_minus_sr_pp','adjusted_gap_pp','oe_sr','oe_ma','sr_among_ma_pct'],format_func=display_label); compare=aa[['institution','name','country',metric3]].merge(bb[['institution',metric3]],on='institution',suffixes=('_a','_b')); compare=compare[compare.country.isin(chosen)]
                x_label=aa.field.iloc[0]+': '+display_label(metric3); y_label=bb.field.iloc[0]+': '+display_label(metric3)
                chart_editor(px.scatter(compare,x=metric3+'_a',y=metric3+'_b',hover_name='name',color='country',text=compare.institution.map(focus_label),labels={**DISPLAY,metric3+'_a':x_label,metric3+'_b':y_label}).update_traces(textposition='top center'),'field_'+str(otherid)+'_'+metric3,'Field comparison: '+display_label(metric3),x_label,y_label)
                st.caption(f'{len(common)} common institutions; reference values are recalculated for each field. Differences in field size and collaboration profiles remain relevant.')
                st.download_button('Field comparison CSV',compare.to_csv(index=False).encode('utf-8-sig'),file_name='field_comparison.csv')
with tabs[6]:
    st.json(dict(dataset=dataset['id'],config=cfg,quality=quality)); st.dataframe(readable_table(visible),hide_index=True)
    for title,filename,df in [('Institutions and scores','Institutionen',a),('Subfield-year cells','Subfield-Jahr-Zellen',frame),('Identified titles','Erkannte',works)]:
        st.download_button(title+' (CSV)',df.to_csv(index=False).encode('utf-8-sig'),file_name=f'{dataset["id"]}_{filename}.csv',mime='text/csv')
    if not works.empty: st.dataframe(readable_table(works[['name','year','title','doi','sr','ma','both']].head(2000)),hide_index=True)
