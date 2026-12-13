"""Native PFML3 over an existing local llama.cpp completions server.

No process/model lifecycle operations, download, Chat wrapper or model-generated IDs.
"""
from pathlib import Path
import json,threading,hashlib
from urllib.parse import urlsplit
from collections import Counter
from app.backends.http import Transport,is_local
from app.core.config import canonical,digest,file_digest
from app.core.terminology import lookup

TAG='<|plamo:tag|>';MSG='<|plamo:msg|>';KEY='<|plamo:key|>';VAL='<|plamo:val|>'
MODEL_SHA='94e5d3f91b421f7c8900ddaac27b11a19f7441426c954bbb25a2fd60a1640187'
_verified={};_lock=threading.Lock()
LANG={'English':'en','Japanese':'ja','en':'en','ja':'ja','英語':'en','日本語':'ja'}

def bind_runtime(engine,config,model_sha256):
    import copy
    result=copy.deepcopy(engine)
    result['plamo'].update(model_path=config['model_file'],model_sha256=model_sha256,runner=config['executable'])
    return result

def detect():
    root=Path(__file__).parents[2]
    candidate=root.parent/'Brigand_Oaxaca_JP/private/plamo-150/model_verified.json'
    if not candidate.is_file():return {'detected':False,'reason':'Select a model file, SHA256 and existing local endpoint; server is never started automatically.'}
    data=json.loads(candidate.read_text(encoding='utf-8-sig'));model=Path(data['file'])
    if not model.is_file() or model.stat().st_size!=data['bytes']:return {'detected':False,'reason':'Recorded model file is unavailable'}
    return {'detected':True,'model_path':str(model),'model_sha256':data['sha256'],'model_bytes':data['bytes'],
        'endpoint':'http://127.0.0.1:8081','model':'plamo-3-translate','verification_record':str(candidate),
        'runner':str(model.parent.parent.parent/'hymt3-runtime/bin/llama-server.exe'),'model_load_performed':False}

def prepare_request(project,rows,references,feedback=None,request_id=None):
    from app.core.protocol import protect
    import uuid
    if len(rows)!=1:raise ValueError('PLaMo dedicated backend accepts exactly one translation per request')
    e=project.data['engine'];p=e['plamo'];row=rows[0]
    source_lang=LANG.get(project.data['source_language']);target_lang=LANG.get(project.data['target_language'])
    if not source_lang or not target_lang or source_lang==target_lang:raise ValueError('This verified driver exposes English↔Japanese; choose an explicit direction')
    if '<|plamo:' in canonical({'source':row['source'],'references':references,'terms':project.data['terminology'],'glossary':project.data['glossary'],'instructions':project.data['instructions']}):
        raise ValueError('Reserved PFML3 token in source/reference data')
    source,tokens=protect(row['source'])
    mode=p['mode']
    if mode not in {'native','terminology','context','external'}:raise ValueError('Unknown PLaMo assistance mode')
    terms=lookup(project.data,row,references.get(row['id'],[]))
    notes=[];pairs=[]
    if mode in {'terminology','context'}:
        pairs=[(t['source'],t['target']) for t in terms if t['applicable'] and t['category'] in {'Mandatory','Preferred'}]
    if mode=='context':
        notes=[project.data['instructions'],'Reference evidence, not additional translation targets: '+canonical(references.get(row['id'],[])),
               'Contextual/forbidden terminology evidence: '+canonical([t for t in terms if t['category'] in {'Contextual','Forbidden'}])]
    # Trusted mechanical feedback is separate from source text and never a target correction.
    if feedback and feedback.get(row['id']):notes.append('Mechanical validation constraints: '+canonical(feedback[row['id']]))
    if tokens:
        notes.append('Immutable source syntax: preserve each marker exactly once in order. Literal map: '+canonical(tokens))
        pairs += [(token,token) for token in tokens]
    raw=TAG+'dataset'+MSG+'translation'
    if notes:raw+=TAG+'context'+MSG+'\n'.join(notes)
    if pairs:raw+=TAG+'glossary'+''.join('<|plamo:index|>'+s+'<|plamo:item|>'+t for s,t in pairs)
    raw+=TAG+'input'+KEY+'lang'+VAL+source_lang+MSG+source+TAG+'output'+KEY+'lang'+VAL+target_lang
    if target_lang=='ja':raw+=KEY+'form'+VAL+p['form']
    raw+=MSG
    source_sha=hashlib.sha256(row['source'].encode('utf-8')).hexdigest()
    return {'transport':'pfml3','request_id':request_id or uuid.uuid4().hex,'source_sha256':{row['id']:source_sha},
        'units':[{'id':row['id'],'source_sha256':source_sha,'source':row['source']}],
        'prompt':raw,'messages':[],'schema':None,'masks':{row['id']:tokens},'segment_layouts':{},
        'prompt_sha256':hashlib.sha256(raw.encode('utf-8')).hexdigest(),
        'assistance_mode':mode,'external_context_processing_only':mode=='external','terminology_evidence':terms,
        'model_generated_identity':False,'hash_encoding':'UTF-8 source bytes'}

class DedicatedBackend:
    def __init__(self,settings,permissions=None):
        if not is_local(settings['endpoint']):raise PermissionError('PLaMo dedicated backend is local-only')
        if urlsplit(settings['endpoint']).path not in {'','/'}:raise ValueError('PLaMo endpoint must be a local HTTP origin without /v1 suffix')
        self.settings=settings;self.http=Transport(settings['endpoint'],timeout=settings['timeout'])
        self.last_usage={};self.last_diagnostics={};self.last_model_output=''

    def models(self):return [r['id'] for r in self.http.call('/v1/models')['data']]

    def verify(self):
        e=self.settings;p=e['plamo'];path=Path(p['model_path'])
        if not path.is_file() or not p['model_sha256']:raise ValueError('Set an existing model path and verified SHA256 first')
        if p['model_sha256']!=MODEL_SHA:raise ValueError('Unverified PLaMo revision; this driver is verified for the recorded 8B Q4_K_M SHA256 only')
        key=(str(path.resolve()),path.stat().st_size,path.stat().st_mtime_ns)
        with _lock:
            if key not in _verified:_verified[key]=file_digest(path)
        if _verified[key]!=p['model_sha256']:raise ValueError('PLaMo model SHA256 mismatch')
        health=self.http.call('/health');models=self.models();props=self.http.call('/props')
        if health.get('status')!='ok' or e['model'] not in models:raise ValueError('Requested PLaMo server/model is not ready; no load requested')
        if Path(props.get('model_path','')).resolve()!=path.resolve():raise ValueError('Running model path differs from selected PLaMo model')
        return {'health':health,'models':models,'model_path':str(path),'model_sha256':p['model_sha256'],'model_load_performed':False}

    def translate(self,request):
        if request.get('transport')!='pfml3' or len(request['units'])!=1:raise ValueError('Dedicated translation packet required')
        row=request['units'][0]
        if request.get('prompt_sha256')!=hashlib.sha256(request['prompt'].encode('utf-8')).hexdigest():raise ValueError('Prepared prompt hash mismatch')
        sha=hashlib.sha256(row['source'].encode('utf-8')).hexdigest()
        if row['source_sha256']!=sha or request['source_sha256']!={row['id']:sha}:raise ValueError('Prepared source identity mismatch')
        self.verify();e=self.settings;p=e['plamo']
        count=self.http.call('/tokenize',{'content':request['prompt'],'add_special':True,'parse_special':True})
        if len(count['tokens'])+e['max_tokens']>min(32768,e['context_length']):raise ValueError('Context budget exceeded for native PFML3')
        payload={'model':e['model'],'prompt':request['prompt'],'temperature':e['temperature'],'max_tokens':e['max_tokens'],
            'seed':p['seed'],'repeat_penalty':p['repeat_penalty'],'stream':False,'stop':[TAG,'<|plamo:bos|>']}
        response=self.http.call('/v1/completions',payload)
        self.last_usage=response.get('usage',{})
        if not isinstance(response.get('choices'),list) or len(response['choices'])!=1:raise ValueError('Expected exactly one native completion')
        choice=response['choices'][0];text=choice.get('text')
        self.last_model_output=text if isinstance(text,str) else ''
        self.last_diagnostics={'finish_reason':choice.get('finish_reason'),'protocol':'PFML3','identity_owned_by':'application','assistance_mode':p['mode']}
        if choice.get('finish_reason') in {'length','content_filter'}:raise ValueError('Truncated or blocked native translation')
        if not isinstance(text,str) or not text.strip() or '<|plamo:' in text:raise ValueError('Empty or malformed PFML3 output')
        from app.core.protocol import MARKER
        expected=list(request['masks'][request['units'][0]['id']])
        if MARKER.findall(text)!=expected:raise ValueError('Native protection markers missing, duplicated, unknown or reordered')
        row=request['units'][0]
        # This envelope is created locally; no IDs, JSON or hash instructions go to the model.
        value={'request_id':request['request_id'],'translations':[{'id':row['id'],'source_sha256':row['source_sha256'],'translation':text.strip()}]}
        return canonical(value),self.last_usage

    def complete(self,*args):raise ValueError('Dedicated translator does not accept Chat/Reviewer requests')
