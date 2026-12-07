"""Explicit institutional consolidation; resolved IDs are frozen in dataset config."""
import re
import unicodedata

FOCUS = {'I1850255':'Basel','I118564535':'Bern','I202697423':'Zürich'}
# Required main university hospitals and additional specialist university hospitals.
# Aliases are matched exactly after normalisation, not by relevance score alone.
SWISS_HOSPITALS = {
 'I1850255': [
  (True, ['University Hospital of Basel','University Hospital Basel','Universitätsspital Basel']),
  (False, ['University Children’s Hospital Basel',"University Children's Hospital Basel",'Universitäts-Kinderspital beider Basel','UKBB']),
  (False, ['Universitäre Psychiatrische Kliniken Basel','University Psychiatric Clinics Basel','University Psychiatric Hospital Basel']),
 ],
 'I118564535': [
  (True, ['University Hospital of Bern','University Hospital Bern','Inselspital','Inselspital, Bern University Hospital','Bern University Hospital']),
  (False, ['University Children’s Hospital Bern',"University Children's Hospital Bern",'Universitäts-Kinderspital Bern']),
  (False, ['Universitäre Psychiatrische Dienste Bern','University Psychiatric Services Bern','University Psychiatric Hospital Bern']),
 ],
 'I202697423': [
  (True, ['University Hospital Zurich','University Hospital of Zurich','Universitätsspital Zürich','UniversitätsSpital Zürich']),
  (False, ["University Children's Hospital Zurich",'University Children’s Hospital Zurich','Universitäts-Kinderspital Zürich','Kinderspital Zürich']),
  (False, ['Psychiatrische Universitätsklinik Zürich','University Psychiatric Hospital Zurich']),
  (False, ['Universitätsklinik Balgrist','Balgrist University Hospital']),
 ],
 'I97565354': [(True, ['Centre Hospitalier Universitaire Vaudois','Lausanne University Hospital','CHUV'])],
 'I114457229': [(True, ['University Hospital of Geneva','Geneva University Hospitals','Hôpitaux Universitaires de Genève','HUG'])],
}

def norm_name(s):
    return ''.join(c for c in unicodedata.normalize('NFKD',s or '').casefold() if c.isalnum())

def inst_id(s):
    return str(s or '').rstrip('/').split('/')[-1]

def names(record):
    return {norm_name(s) for s in [record.get('display_name'),*(record.get('display_name_alternatives') or []),*(record.get('display_name_acronyms') or [])] if s}

def resolve_swiss(api):
    """No guessed IDs: look up actual records; require main hospitals, report specialist omissions."""
    mapping={}; report=[]
    for parent, clinics in SWISS_HOSPITALS.items():
        resolved=[]
        for required, aliases in clinics:
            candidates={}
            targets={norm_name(x) for x in aliases}
            for alias in aliases[:2]:
                results=api.get('institutions',{'search':alias,'filter':'country_code:CH','per_page':25})['results']
                for record in results:
                    iid=inst_id(record.get('id'))
                    if re.fullmatch(r'I\d+',iid) and record.get('country_code')=='CH' and record.get('type')=='healthcare' and names(record)&targets:
                        candidates[iid]=record
                if len(candidates)==1: break
            if len(candidates)!=1:
                report.append(dict(university=parent,clinic=aliases[0],status='nicht eindeutig',id=None,required=required))
                if required: raise RuntimeError('Hauptklinikum nicht eindeutig in OpenAlex gefunden: '+aliases[0])
                continue
            iid, record=next(iter(candidates.items()))
            resolved.append(iid)
            report.append(dict(university=parent,clinic=record['display_name'],status='zugeordnet',id=iid,required=required))
        mapping[parent]=sorted(set(resolved))
    owners={}
    for parent,ids in mapping.items():
        for iid in ids:
            if iid in owners and owners[iid]!=parent: raise RuntimeError('Klinik mehrfach zugeordnet: '+iid)
            owners[iid]=parent
    return mapping,report

def combine_mappings(auto,manual):
    # Explicit manual entries override automatic groups; never count a mapped child as separate institution.
    result={**auto,**manual}
    seen={}
    for parent,children in result.items():
        for child in children:
            if child==parent or child in result: raise ValueError('Verschachtelte oder zyklische Klinikzuordnung')
            if child in seen and seen[child]!=parent: raise ValueError('Klinik mehreren Universitäten zugeordnet')
            seen[child]=parent
    return result

def focus_label(iid):
    return FOCUS.get(iid,'')
