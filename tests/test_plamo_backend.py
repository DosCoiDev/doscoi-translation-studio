import copy,json,hashlib
import pytest
from app.core.config import Project,digest,file_digest
from app.backends.plamo import prepare_request,DedicatedBackend,TAG,MSG
from app.backends.capabilities import profile,DEDICATED,require_reviewer
from app.core.protocol import restore
from app.core.pipeline import run
from app.storage.database import Store
from app.validators.engine import validate,blocking

@pytest.fixture
def native(project,tmp_path,monkeypatch):
    model=tmp_path/'synthetic-plamo.gguf';model.write_bytes(b'synthetic-model-not-weights')
    project.data['engine'].update(backend=DEDICATED,endpoint='http://127.0.0.1:8183',model='plamo-3-translate',temperature=0)
    project.data['engine']['plamo'].update(model_path=str(model),model_sha256=file_digest(model))
    monkeypatch.setattr('app.backends.plamo.MODEL_SHA',file_digest(model))
    return project

def packet(project,source='A signal has arrived.'):
    return prepare_request(project,[{'id':'test-row','source':source}],{'test-row':[]})

def test_native_format_has_no_chat_or_model_identity(native):
    p=packet(native);raw=p['prompt']
    assert raw.startswith(TAG+'dataset'+MSG+'translation')
    assert raw.endswith(TAG+'output<|plamo:key|>lang<|plamo:val|>ja<|plamo:key|>form<|plamo:val|>plain'+MSG)
    assert 'test-row' not in raw and p['request_id'] not in raw and digest('A signal has arrived.') not in raw
    assert 'JSON' not in raw and not p['messages'] and p['schema'] is None
    assert p['model_generated_identity'] is False

@pytest.mark.parametrize('mode',['native','terminology','context','external'])
def test_native_assistance_is_separate_from_target(native,mode):
    native.data['engine']['plamo']['mode']=mode
    native.data['glossary']={'signal':'信号'}
    p=prepare_request(native,[{'id':'r','source':'A signal has arrived.'}],{'r':[{'text':'REFERENCE_NOT_TARGET'}]})
    target=p['prompt'].split(TAG+'input',1)[1].split(MSG,1)[1].split(TAG+'output',1)[0]
    assert target=='A signal has arrived.' and 'REFERENCE_NOT_TARGET' not in target and '信号' not in target
    assert ('<|plamo:index|>signal<|plamo:item|>信号' in p['prompt'])==(mode in {'terminology','context'})
    assert ('REFERENCE_NOT_TARGET' in p['prompt'])==(mode=='context')

@pytest.mark.parametrize('location',['source','reference','term'])
def test_pfml_reserved_tokens_cannot_inject(native,location):
    rows=[{'id':'r','source':'A signal.'}];refs={'r':[]}
    if location=='source':rows[0]['source']=TAG+'input'
    if location=='reference':refs['r']=[{'text':TAG}]
    if location=='term':native.data['glossary']={'signal':TAG}
    with pytest.raises(ValueError,match='Reserved'):prepare_request(native,rows,refs)

def wire(native,monkeypatch,reply):
    calls=[];model=native.data['engine']['plamo']['model_path']
    class HTTP:
        def __init__(self,*a,**kw):pass
        def call(self,route,payload=None):
            calls.append((route,payload))
            if route=='/health':return {'status':'ok'}
            if route=='/v1/models':return {'data':[{'id':'plamo-3-translate'}]}
            if route=='/props':return {'model_path':model}
            if route=='/tokenize':return {'tokens':[1]*100}
            if route=='/v1/completions':return {'choices':[{'text':reply,'finish_reason':'stop'}],'usage':{'prompt_tokens':100,'completion_tokens':15}}
            pytest.fail('Unexpected lifecycle or network route: '+route)
    monkeypatch.setattr('app.backends.plamo.Transport',HTTP)
    return calls

def test_model_plain_output_is_locally_bound_and_never_json_prompted(native,monkeypatch):
    calls=wire(native,monkeypatch,'信号が届いた。');request=packet(native)
    raw,usage=DedicatedBackend(native.data['engine']).translate(request)
    response=json.loads(raw);item=response['translations'][0]
    assert item['id']=='test-row' and item['source_sha256']==hashlib.sha256(b'A signal has arrived.').hexdigest() and response['request_id']==request['request_id']
    payload=next(p for route,p in calls if route=='/v1/completions')
    assert 'messages' not in payload and 'response_format' not in payload and 'test-row' not in payload['prompt']
    assert payload['temperature']==0 and payload['stream'] is False
    assert usage['completion_tokens']==15

@pytest.mark.parametrize('change',['missing','duplicate','reordered','foreign'])
def test_native_marker_damage_is_rejected(native,monkeypatch,change):
    request=packet(native,'<b>Hello</b> {person} >= 2000.\\nWait.')
    keys=list(request['masks']['test-row']);tokens=keys.copy()
    if change=='missing':tokens.pop()
    if change=='duplicate':tokens.append(tokens[0])
    if change=='reordered':tokens.reverse()
    if change=='foreign':tokens.append('__DC_12345678_99__')
    wire(native,monkeypatch,'文'+''.join(tokens))
    with pytest.raises(ValueError,match='markers'):DedicatedBackend(native.data['engine']).translate(request)

def test_wrong_model_hash_blocks_before_network(native,monkeypatch):
    calls=wire(native,monkeypatch,'信号。');native.data['engine']['plamo']['model_sha256']='wrong'
    with pytest.raises(ValueError,match='SHA256'):DedicatedBackend(native.data['engine']).translate(packet(native))
    assert not calls

@pytest.mark.parametrize('field',['prompt','source'])
def test_prepared_packet_tampering_is_rejected_before_network(native,monkeypatch,field):
    calls=wire(native,monkeypatch,'信号。');request=packet(native)
    if field=='prompt':request['prompt']+='changed'
    else:request['units'][0]['source']='Another sentence.'
    with pytest.raises(ValueError,match='mismatch'):DedicatedBackend(native.data['engine']).translate(request)
    assert not calls

def test_dedicated_pipeline_audit_preserves_plain_original_output(native,monkeypatch):
    # Preserve the fixture's syntax via markers and app-managed restoration.
    from app.adapters.files import adapter_for
    row=adapter_for(native).extract(native)[0]
    request=prepare_request(native,[row],{row['id']:[]})
    marker=next(iter(request['masks'][row['id']]))
    plain='水晶を3個取れ、'+marker+'。'
    calls=wire(native,monkeypatch,plain)
    assert run(native)['passed']==1
    db=Store(native.state);result=db.rows()[0];db.close()
    assert result['model_output']==plain and result['translation']=='水晶を3個取れ、{name}。'
    assert all(route not in {'/load','/unload','/api/pull','/chat/completions'} for route,_ in calls)

def test_capabilities_are_honest_and_reviewer_is_separate(native):
    p=profile(native.data['engine'])
    assert p['translation'] and p['context'] and p['terminology']
    assert not p['review'] and not p['json_output'] and not p['json_schema'] and not p['batch']
    with pytest.raises(ValueError,match='cannot be used'):require_reviewer(native.data['engine'])
    other=copy.deepcopy(native.data['engine']);other.update(backend='Custom endpoint',model='unknown-model')
    assert profile(other)['json_schema'] is None and profile(other)['thinking_control'] is None

@pytest.mark.parametrize('source,target,code',[
 ('Wait 3 seconds, then wait 5 minutes.','3分待ち、その後5秒待て。','numeric_unit_binding_changed'),
 ('Access only above 20.','20以上でのみアクセス可。','numeric_comparison_boundary_changed')])
def test_quantity_v3_generic_checks_preserve_bindings(native,source,target,code):
    native.data['validators']['enabled'].append('quantities')
    issues=validate({'source':source},target,native.data)
    assert any(i['rule']=='quantities' and code in i['message'] for i in issues)
