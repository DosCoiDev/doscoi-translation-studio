"""Explicit trusted-code registration. Project files cannot import Python modules."""
BACKENDS={}
def available_backends():
    names=['Strata','Ollama','llama.cpp','OpenAI compatible','Custom endpoint','PLaMo Dedicated Backend']
    return names+[name for name,spec in BACKENDS.items() if name not in names and not spec['test_only']]
def register_backend(name,factory,*,prepare=None,capabilities=None,requirements=None,test_only=False,runtime_bind=None,runtime_hints=None,runtime_detect=None):
    if name in BACKENDS:raise ValueError('Backend already registered: '+name)
    BACKENDS[name]={'factory':factory,'prepare':prepare,'capabilities':capabilities,'requirements':requirements or {},'test_only':test_only,'runtime_bind':runtime_bind,'runtime_hints':runtime_hints or {},'runtime_detect':runtime_detect}
def specification(name):
    if name not in BACKENDS and name=='PLaMo Dedicated Backend':
        from app.backends.plamo import DedicatedBackend,prepare_request,bind_runtime,detect
        register_backend(name,DedicatedBackend,prepare=prepare_request,requirements={'batch_size':1,'concurrency':1,'protect_syntax':True},runtime_bind=bind_runtime,runtime_hints={'jinja':True,'prefill_assistant':False,'flash_attention':'on'},runtime_detect=detect)
    return BACKENDS.get(name,{})
def prepare_native(project,rows,references,feedback,request_id):
    handler=specification(project.data['engine']['backend']).get('prepare')
    return handler(project,rows,references,feedback,request_id) if handler else None
