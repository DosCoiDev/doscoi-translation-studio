"""Transparent review priority; never a calibrated error probability."""
import re
from app.core.config import digest
from app.core.terminology import lookup

def assess(project_data,row):
    text=row['source'];reasons=[]
    checks=[('negation',r'\b(?:not|never|no|cannot|without|unless)\b',18),
        ('condition',r'\b(?:if|unless|until|only when|provided that)\b',14),
        ('comparison',r'>=|<=|!=|==|\b(?:above|below|at least|at most|more than|less than)\b',16),
        ('quantity_or_unit',r'\d|\b(?:seconds?|minutes?|hours?|metres?|meters?|kg|litres?|liters?)\b',10),
        ('obligation_prohibition_permission',r'\b(?:must|shall|should|do not|may|allow|permit|authorize|required)\b',14)]
    for code,pattern,weight in checks:
        if re.search(pattern,text,re.I):reasons.append({'factor':code,'weight':weight,'evidence':'source lexical cue'})
    terms=lookup(project_data,row,row.get('references'))
    if any(t['category']=='Contextual' for t in terms):reasons.append({'factor':'context_dependent_term','weight':20,'evidence':'matching contextual terminology'})
    if any(t.get('source','')[:1].isupper() for t in terms) or re.search(r'\b[A-Z][a-z]+(?:[- ][A-Z][a-z]+)+\b',text):
        reasons.append({'factor':'proper_name','weight':10,'evidence':'name-like source / terminology; heuristic'})
    if len(text)>300:reasons.append({'factor':'long_text','weight':15,'evidence':len(text)})
    if project_data['rag']['enabled'] and not row.get('references'):reasons.append({'factor':'insufficient_retrieval','weight':10,'evidence':'RAG enabled with zero references'})
    if row.get('model_disagreement'):reasons.append({'factor':'model_disagreement','weight':20,'evidence':'supplied comparison metadata'})
    if digest(text) in project_data['reviewer'].get('risk_history_source_hashes',[]) or row.get('past_semantic_error'):
        reasons.append({'factor':'past_semantic_error','weight':25,'evidence':'explicit recorded history'})
    score=min(100,sum(r['weight'] for r in reasons))
    return {'score':score,'priority':'high' if score>=40 else 'medium' if score>=20 else 'low','factors':reasons,
        'meaning':'review priority, not mistranslation probability','low_risk_guarantee':False}
