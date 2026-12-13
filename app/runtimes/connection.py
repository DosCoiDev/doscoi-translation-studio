"""Read-only connection probes and official model-level Ollama operations."""
import copy
from app.backends.http import Transport,translation_backend,is_local,check_endpoint
from app.core.config import defaults,merge

def protocol(engine):
    from app.backends.registry import specification
    return 'ollama' if engine['backend']=='Ollama' else 'native' if specification(engine['backend']).get('prepare') else 'openai'

def bind(engine,config,model_sha256=''):
    from app.runtimes.specs import origin
    from app.backends.registry import specification
    result=copy.deepcopy(engine);result['runtime']=copy.deepcopy(config)
    result.update(endpoint=origin(config)+('/v1' if protocol(engine)=='openai' else ''),model=config['alias'])
    if model_sha256:result['model_revision']=model_sha256
    hook=specification(engine['backend']).get('runtime_bind')
    return hook(result,config,model_sha256) if hook else result

def probe(engine,permissions=None):
    check_endpoint(engine['endpoint'],permissions)
    e=copy.deepcopy(engine);e['timeout']=min(e['timeout'],3)
    backend=translation_backend(e,permissions)
    base={'backend':e['backend'],'endpoint':e['endpoint'],'model':e['model'],'server_state':'UNKNOWN','model_state':'UNKNOWN','connection_state':'UNKNOWN','usable':False,'verified':False}
    if not e['model']:return {**base,'error':'Select a model ID','server_state':'NOT_CONFIGURED'}
    if callable(getattr(backend,'verify',None)):
        details=backend.verify();return {**base,'server_state':'RUNNING','model_state':'LOADED','connection_state':'CONNECTED','usable':True,'verified':True,'details':details}
    if not callable(getattr(backend,'models',None)):
        return {**base,'usable':True,'warning':'Registered backend has no connection probe; availability unverified'}
    try:models=backend.models()
    except RuntimeError as error:
        if protocol(e)=='openai' and str(error).startswith(('HTTP 404','HTTP 405')):
            return {**base,'server_state':'EXTERNAL','connection_state':'RESPONDED','usable':e.get('runtime',{}).get('allow_unverified_models',True),'warning':'Endpoint responds but does not expose model listing; model availability unverified'}
        raise
    if e['model'] not in models:return {**base,'server_state':'RUNNING','connection_state':'CONNECTED','models':models,'error':'Selected model ID is not listed by this endpoint'}
    result={**base,'server_state':'EXTERNAL','model_state':'AVAILABLE','connection_state':'CONNECTED','models':models,'usable':True,'verified':True}
    if protocol(e)=='ollama':
        loaded=backend.http.call('/api/ps')['models'];match=next((m for m in loaded if (m.get('name') or m.get('model'))==e['model']),None)
        result.update(server_state='RUNNING',model_state='LOADED' if match else 'AVAILABLE_ON_DEMAND',loaded_models=loaded)
    return result

def model_operation(engine,operation,confirmed=False):
    if engine.get('runtime',{}).get('mode')!='backend_managed':raise ValueError('Select Backend Managed Model mode for model load/unload')
    if protocol(engine)!='ollama' or not is_local(engine['endpoint']):raise ValueError('Model load/unload is available only for a local Ollama server')
    if not confirmed:raise PermissionError('Explicit confirmation of the target model is required')
    if operation not in {'load','unload'}:raise ValueError('Unknown model operation')
    transport=Transport(engine['endpoint'],timeout=engine['timeout'],api_key_env=engine['api_key_env'])
    installed=[m['name'] for m in transport.call('/api/tags')['models']]
    if engine['model'] not in installed:raise ValueError('Model is not installed; no download will be attempted')
    if engine['model'].endswith(':cloud'):raise PermissionError('Cloud model management is not supported')
    payload={'model':engine['model'],'prompt':'','stream':False,'keep_alive':'10m' if operation=='load' else 0}
    if operation=='load':payload['options']={'num_ctx':engine['context_length']}
    reply=transport.call('/api/generate',payload)
    state=probe(engine)
    if operation=='load' and state['model_state']!='LOADED':raise RuntimeError('Load returned without confirming a loaded model')
    if operation=='unload' and state['model_state']=='LOADED':raise RuntimeError('Model remains loaded; another client may be using it')
    return {'operation':operation,'target_model':engine['model'],'server_stopped':False,'state':state,'provider_response':reply}
