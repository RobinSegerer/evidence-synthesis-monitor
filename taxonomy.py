import re, unicodedata

TERMS = {
 'systematic_review':['systematic review','systematic literature review','systematic evidence review','systematic research synthesis','systematische übersichtsarbeit','systematisches review','systematische literaturübersicht','revue systématique','revue systématique de la littérature','przegląd systematyczny','systematische review'],
 'meta_analysis':['meta analysis','meta-analysis','meta analyses','meta-analyses','meta analytic review','meta-analytic review','meta analytic synthesis','meta-analytic synthesis','meta analyse','meta-analyse','meta-analysen','méta-analyse','méta-analyses','metaanalyse','meta-analiza','metaanaliza'],
 'scoping_review':['scoping review','scoping literature review'],
 'umbrella_review':['umbrella review','review of reviews','overview of reviews','overview of systematic reviews'],
 'rapid_review':['rapid review','rapid evidence review','rapid systematic review'],
 'evidence_map':['evidence map','evidence mapping','systematic map','systematic mapping','mapping review','evidence and gap map','evidence gap map'],
 'realist_synthesis':['realist review','realist synthesis','realist syntheses'],
 'integrative_review':['integrative review','integrative literature review'],
 'qualitative_synthesis':['qualitative evidence synthesis','qualitative evidence syntheses','meta ethnography','meta-ethnography','meta synthesis','meta-synthesis','metasynthesis'],
 'cochrane_label':['cochrane review','cochrane systematic review'],
 'network_meta_analysis':['network meta-analysis','network meta analysis','network meta-analyses','network meta analyses'],
 'ipd_label':['individual participant data','individual patient data','ipd meta-analysis','ipd meta analysis'],
 'diagnostic_label':['diagnostic test accuracy','diagnostic accuracy'],
 'living_label':['living systematic review','living evidence synthesis','living meta-analysis','living meta analysis'],
}
CORE = ['systematic_review','meta_analysis','scoping_review','umbrella_review','rapid_review','evidence_map','realist_synthesis','integrative_review','qualitative_synthesis','cochrane_label','network_meta_analysis','living_label']
# Add plural variants for phrase endings. Unicode hyphens normalized locally.
def variants(terms):
    result=set(terms)
    for s in terms:
        for end in ('review','map','übersichtsarbeit','synthesis'):
            if s.endswith(end):
                result.add(s[:-len(end)]+{'review':'reviews','map':'maps','übersichtsarbeit':'übersichtsarbeiten','synthesis':'syntheses'}[end])
    return sorted(result)
TERMS={k:variants(v) for k,v in TERMS.items()}
# Broad single words retrieve all English review variants; other phrases extend recall.
# Phrase variants also retrieved explicitly; API stemming/tokenisation is not a gold standard.
SEARCH_TERMS=sorted(set(sum([TERMS[k] for k in CORE],[])))
SEARCH=' OR '.join('"'+s+'"' for s in SEARCH_TERMS)
PATTERNS={k:re.compile(r'(?<!\w)(?:'+'|'.join(re.escape(s).replace(r'\ ',r'[\s-]+').replace(r'\-',r'[\s-]+') for s in sorted(v,key=len,reverse=True))+r')(?!\w)',re.I) for k,v in TERMS.items()}
EXCLUDE=re.compile(r'(?:^\s*(?:study\s+)?protocol\s+(?:for|of)\b|:\s*(?:a\s+)?(?:study\s+)?protocol\b|\b(?:systematic review|meta-analysis|scoping review)\s+protocol\b|^\s*(?:correction|corrigendum|erratum|editorial|commentary)\s*[:–-]|\bprotocol for (?:a|an)\s+(?:systematic|scoping|rapid|umbrella)\s+review\b)',re.I)
def normalize(s):
    return re.sub(r'[‐‑‒–—−]', '-', unicodedata.normalize('NFKC',s or '')).lower()
def classify(title):
    s=normalize(title)
    flags={k:bool(p.search(s)) for k,p in PATTERNS.items()}
    excluded=bool(EXCLUDE.search(s))
    flags['meta_analysis'] |= flags['network_meta_analysis']
    flags['systematic_review'] |= flags['living_label'] and 'systematic review' in s
    flags['ipd_meta_analysis']=flags['ipd_label'] and flags['meta_analysis']
    flags['diagnostic_review']=flags['diagnostic_label'] and any(flags[k] for k in CORE)
    flags['is_synthesis']=any(flags[k] for k in CORE) and not excluded
    flags['excluded_title']=excluded
    return flags


VERSION = "2026-12-07-v1"
