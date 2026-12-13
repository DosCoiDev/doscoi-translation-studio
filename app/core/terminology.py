"""Deterministic source-term lookup; independent of document similarity retrieval."""
import re
from app.core.config import digest

CATEGORIES=('Mandatory','Preferred','Forbidden','Contextual')


def entries(project_data):
    if not project_data.get('terminology',{}).get('enabled',True):return []
    legacy=[{'source':s,'target':t,'category':'Mandatory','severity':'ERROR','evidence':'legacy project glossary'}
            for s,t in project_data.get('glossary',{}).items()]
    result=legacy+project_data.get('terminology',{}).get('entries',[])
    for collection in project_data.get('terminology',{}).get('collections',[]):
        if not collection.get('enabled',True):continue
        result += [{**entry,'collection':collection['name'],'priority':collection.get('priority',0)} for entry in collection['entries']]
    return result


def lookup(project_data,row,references=None):
    context=' '.join([row['source'],str(row.get('context_before','')),str(row.get('context_after','')),
                      str(project_data.get('instructions','')),str(references or '')]).casefold()
    result=[]
    for entry in entries(project_data):
        if not entry.get('enabled',True):continue
        source=entry.get('source','')
        target=entry.get('target','')
        category=entry.get('category','Mandatory')
        if category not in CATEGORIES or not isinstance(target,str) or not target:
            raise ValueError('Invalid terminology entry')
        flags=0 if entry.get('case_sensitive',False) else re.I
        pattern=re.escape(source)
        if entry.get('match','word')=='word' and source:
            pattern=r'(?<!\w)'+pattern+r'(?!\w)'
        if (not source and category!='Forbidden') or (source and not re.search(pattern,row['source'],flags)):
            continue
        keywords=entry.get('context_keywords',[])
        if isinstance(keywords,str):keywords=[s.strip() for s in keywords.split(',') if s.strip()]
        grounded=not keywords or any(k.casefold() in context for k in keywords)
        result.append({**entry,'category':category,'target':target,'applicable':grounded,
                       'id':digest(entry)[:16],'match_reason':'exact source-term lookup',
                       'requires_context_review':category=='Contextual'})
    groups={}
    for hit in result:
        if hit['applicable'] and hit['category'] in {'Mandatory','Preferred'}:groups.setdefault(hit['source'].casefold(),[]).append(hit)
    for source,hits in groups.items():
        priority=max(float(x.get('priority',0)) for x in hits)
        best=[x for x in hits if float(x.get('priority',0))==priority]
        if len({x['target'] for x in best})>1:raise ValueError('Conflicting terminology: '+source+'; choose a glossary or change its priority')
        for hit in hits:
            if hit not in best:hit.update(applicable=False,suppressed_by_priority=priority)
    return result


def adherence(project_data,rows):
    expected=matched=0
    for row in rows:
        for hit in lookup(project_data,row,row.get('references')):
            if hit['category']=='Mandatory' and hit['applicable']:
                expected+=1;matched+=hit['target'] in row['translation']
    return {'mandatory_occurrences':expected,'compliant_occurrences':matched,'rate':matched/expected if expected else None}
