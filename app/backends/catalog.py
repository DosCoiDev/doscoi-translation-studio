"""Read-only model catalog. Reuses backend model APIs; never loads a model."""
import copy
from pathlib import Path
from app.backends.http import translation_backend,check_endpoint
from app.backends.registry import specification

def configured_models(engine):
    if not specification(engine['backend']).get('prepare'):return []
    names=[engine.get('model',''),engine.get('runtime',{}).get('alias','')]
    return [{'id':name,'state':'configured'} for name in dict.fromkeys(names) if name]

def fetch_models(engine,permissions):
    check_endpoint(engine['endpoint'],permissions)
    settings=copy.deepcopy(engine);settings['timeout']=min(settings['timeout'],5)
    configured=configured_models(settings)
    try:
        backend=translation_backend(settings,permissions)
        if not callable(getattr(backend,'models',None)):raise ValueError('This backend does not expose a model list')
        names=backend.models()
        if not isinstance(names,list) or any(not isinstance(n,str) or not n.strip() for n in names):raise ValueError('Invalid model list response')
    except Exception as error:
        if not configured:raise
        return {'models':configured,'source':'configuration','warning':str(error),'loaded_observed':False}
    names=list(dict.fromkeys(names));loaded=set();loaded_observed=False;warning=''
    if settings['backend']=='Ollama':
        try:
            loaded={m.get('name') or m.get('model') for m in backend.http.call('/api/ps')['models']};loaded_observed=True
        except Exception as error:warning='Loaded model status unavailable: '+str(error)
    rows=[{'id':name,'state':('loaded' if name in loaded else 'installed' if loaded_observed else 'installed_unknown') if settings['backend']=='Ollama' else 'advertised'} for name in names]
    rows.extend(row for row in configured if row['id'] not in names)
    return {'models':rows,'source':'api','warning':warning,'loaded_observed':loaded_observed}
