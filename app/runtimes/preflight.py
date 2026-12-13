"""Run-level read-only validation before opening or changing translation state."""
import contextlib,copy,time,uuid
from app.core.config import defaults as project_defaults,merge,digest,write_json
from app.adapters.files import adapter_for
from app.backends.http import check_endpoint
from app.backends.registry import specification
from app.runtimes.connection import probe
from app.runtimes.manager import RuntimeManager,usage_lease,runtime_home
from app.runtimes.specs import defaults,endpoint_key,validate

class PreflightError(RuntimeError):
    def __init__(self,report):
        self.report=report
        super().__init__('Preflight: '+ '; '.join(c['detail'] for c in report['checks'] if c['status']=='FAIL'))

def engine_check(engine,permissions,manager=None):
    config={**defaults(),**engine.get('runtime',{})};manager=manager or RuntimeManager()
    validate(config)
    if config['mode']=='studio_managed':
        record=manager.records().get(manager.key(config))
        if not record or not manager.identity(record):raise ValueError('Selected Studio runtime is not running. Start it from Runtime Management or select External Runtime')
        if endpoint_key(record['origin'])!=endpoint_key(engine['endpoint']):raise ValueError('Runtime endpoint does not match the selected backend endpoint')
        if engine['model']!=record['model_alias']:raise ValueError('Runtime model alias does not match selected Model ID')
        if config['context_size'] and engine['context_length']>config['context_size']//config['parallel']:raise ValueError('Client context budget exceeds configured runtime context per slot')
    state=probe(engine,permissions)
    if not state.get('usable'):raise ValueError(state.get('error') or state.get('last_error') or 'Server/model is not available')
    return state

def check(project,network=True,manager=None):
    checks=[];manager=manager or RuntimeManager()
    def item(name,fn):
        try:
            detail=fn();checks.append({'name':name,'status':'PASS','detail':detail});return detail
        except Exception as error:checks.append({'name':name,'status':'FAIL','detail':str(error)});return None
    rows=item('Source files',lambda:len(adapter_for(project).extract(project)))
    if rows==0:checks.append({'name':'Source count','status':'FAIL','detail':'No translatable source found'})
    item('Primary permission',lambda:check_endpoint(project.data['engine']['endpoint'],project.data['permissions']) or 'Endpoint permitted')
    if project.data['rag']['enabled']:
        def rag():
            from app.rag.knowledge import KnowledgeBase
            import json
            kb=KnowledgeBase(project)
            if not kb.path.is_file():raise ValueError('Knowledge index missing. Rebuild it before starting translation')
            saved=json.loads(kb.path.read_text(encoding='utf-8'))
            if saved['signature']!=kb.signature():raise ValueError('Knowledge index is stale. Rebuild it before starting translation')
            return 'Current enabled documents and index signature match'
        item('RAG index',rag)
        if network and project.data['rag']['embedding_model']!='local-hash-512':
            def embedding():
                from app.backends.http import Transport
                settings=project.data['rag']
                # Existing embedding transport is local-only; do not grant new permissions.
                models=Transport(settings['embedding_endpoint'],timeout=3).call('/api/tags')['models']
                if settings['embedding_model'] not in [m['name'] for m in models]:raise ValueError('Selected embedding model is not installed on its configured server')
                return 'Embedding server responds and selected model is installed (on-demand loading)'
            item('RAG embedding',embedding)
    if network and not specification(project.data['engine']['backend']).get('test_only'):
        item('Translation runtime',lambda:engine_check(project.data['engine'],project.data['permissions'],manager))
    else:checks.append({'name':'Translation runtime','status':'NOT APPLICABLE','detail':'Injected/test-only backend; no real connection claimed'})
    settings=project.data['reviewer']
    if settings['backend'] not in {'disabled','manual','Codex CLI (JSON)'} and settings['mode']!='none':
        engine=merge(project_defaults()['engine'],settings['engine']);permissions={k:settings[k] for k in ['external_enabled','paid_enabled']}
        item('Reviewer permission',lambda:check_endpoint(engine['endpoint'],permissions) or 'Endpoint permitted')
        if network and not specification(engine['backend']).get('test_only'):item('Reviewer runtime',lambda:engine_check(engine,permissions,manager))
    report={'phase':'preflight','project_id':project.data.get('project_id'),'run_id':uuid.uuid4().hex,'at':time.time(),'checks':checks,'ok':not any(c['status']=='FAIL' for c in checks),'individual_translation_requests':0}
    path=manager.root/'preflight'/digest([str(project.path),project.data.get('project_id')])[:24]/(report['run_id']+'.json');write_json(path,report);report['audit_path']=str(path)
    if not report['ok']:raise PreflightError(report)
    return report

def project_engines(project):
    engines=[project.data['engine']];r=project.data['reviewer']
    if r['backend'] not in {'disabled','manual','Codex CLI (JSON)'} and r['mode']!='none':engines.append(merge(project_defaults()['engine'],r['engine']))
    return engines

def guard(project,network=True):
    check(project,network=network)
    return usage_lease(project_engines(project))
