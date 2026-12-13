"""Configuration and integrity tests. Synthetic output is not model performance."""
import copy,json,hashlib,threading,time,uuid,socket
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import pytest
from app.core.config import Project,defaults,digest,write_json
from app.core.pipeline import run,prepare,Control
from app.core.protocol import request_for
from app.core.revalidation import revalidate
from app.core.existing import export_template,import_translations
from app.core.profiles import export_profile,apply_profile
from app.core.plan import execution_plan
from app.core.terminology import lookup
from app.validators.engine import validate,blocking,validation_state
from app.storage.database import Store
from app.adapters.files import adapter_for,ADAPTERS,register_adapter
from app.backends.http import TranslationBackend,Transport,decode_translations
from app.backends.capabilities import profile,DEDICATED
from app.backends.registry import register_backend,BACKENDS
from app.reviewers.service import export_request,import_result,review_online,choose_rows,edit_translation

def stored(project):
    with __import__('contextlib').closing(Store(project.state)) as db:return db.rows()
def original(project):return project.resolve(project.data['inputs'][0]).read_bytes()
def reply(packet,text):
    return {'request_id':packet['request_id'],'translations':[{'id':r['id'],'source_sha256':r['source_sha256'],'translation':text} for r in packet['units']]}
def accept(packet):
    result={k:packet[k] for k in ['request_id','project_id','export_id','validator_fingerprint']}
    result['repairs']=[{**{k:x[k] for k in ['translation_id','original_source','source_sha256','current_translation','current_translation_sha256']},
       'suggested_translation':'','issue_category':'none','severity':'INFO','reason':'Synthetic contract only','referenced_evidence':[],'review_decision':'ACCEPT'} for x in packet['items']]
    return result
@pytest.fixture
def wire():
    calls=[];responses=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            body={'models':[{'name':'synthetic-id'},{'name':'synthetic-test-provider'},{'name':'arbitrary-user-model'}]} if self.path=='/api/tags' else {'data':[{'id':'synthetic-id'},{'id':'synthetic-test-provider'},{'id':'arbitrary-user-model'}]}
            self.send_response(200);self.end_headers();self.wfile.write(json.dumps(body).encode())
        def do_POST(self):
            value=json.loads(self.rfile.read(int(self.headers['Content-Length'])));calls.append((self.path,value))
            status,body=responses.pop(0) if responses else (200,{'message':{'content':'{}'},'choices':[{'message':{'content':'{}'},'finish_reason':'stop'}]})
            self.send_response(status);self.end_headers();self.wfile.write(body if isinstance(body,bytes) else json.dumps(body).encode())
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    yield f'http://127.0.0.1:{server.server_port}',calls,responses
    server.shutdown();server.server_close();thread.join()

@pytest.mark.conformance('M01-01','contract')
@pytest.mark.parametrize('backend',['Ollama','Strata','OpenAI compatible','llama.cpp','Custom endpoint'])
def test_backend_swap_wire(project,wire,backend):
    """Select every Chat backend without core changes; verify model list, endpoint, model, sampling and response routing on local HTTP wire."""
    url,calls,responses=wire;e=project.data['engine'];e.update(backend=backend,endpoint=url if backend=='Ollama' else url+'/v1',model='arbitrary-user-model',temperature=.37,top_p=.83)
    b=TranslationBackend(e);assert 'synthetic-id' in b.models();assert b.complete([{'role':'user','content':'contract'}])[0]=='{}'
    route,body=calls[-1];assert body['model']=='arbitrary-user-model'
    assert (body.get('options') or body)['temperature']==.37
    assert (body.get('options') or body)['top_p']==.83
    assert route==('/api/chat' if backend=='Ollama' else '/v1/chat/completions')

@pytest.mark.conformance('M02-01','mock')
@pytest.mark.parametrize('model,verified',[('qwen3:8b',True),('qwen3:30b',False),('custom-new-model',False)])
def test_capabilities_do_not_invent_verification(model,verified):
    """Only the locally verified revision is marked verified; arbitrary compatible model IDs remain usable and explicitly unverified."""
    p=profile({**defaults()['engine'],'backend':'Ollama','model':model})
    assert (p['json_schema'] is True)==verified
    assert p['json_schema'] is None if not verified else p['translation']
    if not verified:assert all(p[k] is None for k in ['translation','review','system_prompt','context','terminology'])
    assert p['client_can_send']['reference_data'] is True

@pytest.mark.conformance('M02-02','mock')
def test_explicit_unsupported_capability_refused_before_call(project):
    """An explicitly unsupported JSON Schema capability is not silently ignored, and the backend is never called."""
    class Never:
        def __init__(self,*args):raise AssertionError('Unsupported backend must not be constructed')
    name='TEST ONLY explicitly unsupported';register_backend(name,Never,capabilities={'translation':True,'json_schema':False},test_only=True)
    try:
        project.data['engine']['backend']=name
        with pytest.raises(ValueError,match='JSON Schema'):run(project)
    finally:BACKENDS.pop(name)

def pdf(path,text):
    from pypdf import PdfWriter
    from pypdf.generic import NameObject,DictionaryObject,DecodedStreamObject
    w=PdfWriter();p=w.add_blank_page(300,300);font=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')})
    p[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):w._add_object(font)})})
    stream=DecodedStreamObject();stream.set_data(('BT /F1 12 Tf 10 100 Td ('+text+') Tj ET').encode());p[NameObject('/Contents')]=w._add_object(stream)
    with path.open('wb') as f:w.write(f)

@pytest.mark.conformance('M03-01','mock')
@pytest.mark.parametrize('extension',['txt','md','csv','json','pdf'])
def test_rag_document_formats_and_wire(project,extension):
    """Add each supported original reference format, index, search, verify page/priority/similarity, and isolate reference text from target source."""
    from app.rag.knowledge import KnowledgeBase
    path=project.root/('ref.'+extension);text='crystals reference alpha'
    if extension=='pdf':pdf(path,text)
    else:path.write_text(text if extension!='json' else json.dumps({'note':text}),encoding='utf-8')
    project.data['rag'].update(enabled=True,documents=[{'path':str(path),'priority':2,'enabled':True}],threshold=-1)
    kb=KnowledgeBase(project);kb.rebuild();hits=kb.search('crystals')
    assert hits and hits[0]['priority']==2 and hits[0]['page']==(1 if extension=='pdf' else None)
    assert hits[0]['rank_score']==hits[0]['similarity']*2
    row=adapter_for(project).extract(project)[0];packet=request_for(project,[row],{row['id']:hits})
    unit=json.loads(packet['messages'][1]['content'].split('\n')[-1])['units'][0]
    assert text in unit['reference_data_not_translation_targets'][0]['text'] and 'reference alpha' not in unit['source']

@pytest.mark.conformance('M03-02','mock')
def test_rag_A_through_G_and_stale_index(project):
    """Run A no RAG, B A only, C B only, D both, E priority, F deletion, G disabled; never reuse stale index."""
    from app.rag.knowledge import KnowledgeBase
    a=project.root/'A.txt';b=project.root/'B.txt';a.write_text('crystals alpha');b.write_text('crystals beta')
    rag=project.data['rag'];rag.update(enabled=False,threshold=-1,top_k=2);assert KnowledgeBase(project).search('crystals')==[]
    for docs in [[a],[b],[a,b]]:
        rag.update(enabled=True,documents=[{'path':str(p),'priority':1} for p in docs]);kb=KnowledgeBase(project);kb.rebuild();assert {h['document'] for h in kb.search('crystals')}==set(map(str,docs))
    rag['documents'][1]['priority']=100
    with pytest.raises(ValueError,match='changed'):KnowledgeBase(project).search('crystals')
    kb=KnowledgeBase(project);kb.rebuild();assert kb.search('crystals')[0]['document']==str(b)
    rag['documents']=rag['documents'][1:]
    with pytest.raises(ValueError,match='changed'):KnowledgeBase(project).search('crystals')
    kb=KnowledgeBase(project);kb.rebuild();assert all(h['document']==str(b) for h in kb.search('crystals'))
    rag['enabled']=False;assert KnowledgeBase(project).search('crystals')==[]

@pytest.mark.conformance('M03-03','mock')
def test_return_to_cached_rag_configuration_retains_evidence(project,fake_backend):
    """Return A→B→A: exact-context translation cache is valid, but current retrieval/term evidence and the no-new-request reason must remain visible."""
    from app.rag.knowledge import KnowledgeBase
    ref=project.root/'ref.txt';ref.write_text('crystals alpha reference')
    rag=project.data['rag'];rag.update(enabled=True,threshold=-1,documents=[{'path':str(ref),'priority':1}])
    KnowledgeBase(project).rebuild();run(project,backend_factory=fake_backend)
    first=stored(project)[0]['references'];rag['documents'][0]['priority']=2;KnowledgeBase(project).rebuild();run(project,backend_factory=fake_backend)
    rag['documents'][0]['priority']=1;KnowledgeBase(project).rebuild();calls=fake_backend.calls
    run(project,backend_factory=fake_backend);row=stored(project)[0]
    assert fake_backend.calls==calls and row['references']==first and 'cache hit' in row['reason']
    assert row['term_hits']==lookup(project.data,row,first)

@pytest.mark.conformance('M04-01','mock')
def test_glossary_conflict_priority_disable(project):
    """Equal-priority conflicting terms stop; explicit priority selects the target; disabling a glossary removes it without changing user text."""
    project.data['terminology']['collections']=[{'name':'A','priority':1,'entries':[{'source':'crystals','target':'水晶','category':'Mandatory'}]}, {'name':'B','priority':1,'entries':[{'source':'crystals','target':'結晶','category':'Mandatory'}]}]
    row={'source':'Take crystals.'}
    with pytest.raises(ValueError,match='Conflicting'):lookup(project.data,row)
    project.data['terminology']['collections'][1]['priority']=2
    hits=lookup(project.data,row);assert [h['target'] for h in hits if h['applicable']]==['結晶']
    project.data['terminology']['collections'][1]['enabled']=False
    assert [h['target'] for h in lookup(project.data,row) if h['applicable']]==['水晶']

@pytest.mark.conformance('M05-01','mock')
@pytest.mark.parametrize('rules',[[],['numbers'],['tags'],['terminology'],['numbers','tags','terminology']])
def test_only_selected_quality_rules(project,rules):
    """Apply only selected rules to the same damaged pair; identity safety is tested separately and never disabled."""
    project.data['glossary']={'crystals':'水晶'};project.data['validators']['enabled']=rules
    issues=validate({'source':'<b>3 crystals >= 2</b>'},'結晶4',project.data)
    assert {i['rule'] for i in issues}==set(rules)
    assert validation_state(project.data,issues)==('FAILED' if rules else 'UNCHECKED')

@pytest.mark.conformance('M05-02','mock')
@pytest.mark.parametrize('severity',['INFO','WARNING','ERROR','CRITICAL'])
def test_selected_severity(project,severity):
    """A user-selected quality severity is applied exactly, including the aggregate syntax rule."""
    project.data['validators'].update(enabled=['source_syntax'],severities={'source_syntax':severity})
    assert [i['severity'] for i in validate({'source':'{name}'},'missing',project.data)]==[severity]

@pytest.mark.conformance('M05-04','mock')
def test_units_independent_from_number_and_comparison_rules(project):
    """Unit/value bindings can be enabled alone; unrelated digit and comparison rules are not implicitly selected."""
    project.data['validators']['enabled']=['units']
    assert not validate({'source':'Move 5 meters.'},'5メートル移動。',project.data)
    assert {i['rule'] for i in validate({'source':'Move 5 meters.'},'5キログラム移動。',project.data)}=={'units'}
    assert not validate({'source':'3 crates >= 2'},'4 crates',project.data)

@pytest.mark.conformance('M06-01','mock')
def test_custom_name_target_condition_and_preset(project,tmp_path):
    """Custom rule carries name, target, applicability, severity and message; saved validator configuration restores exactly."""
    v=project.data['validators'];v.update(enabled=[],custom=[{'name':'Original ID','kind':'required','value':'ID:','target':'source','source_pattern':'Order','severity':'WARNING','message':'ID prefix missing'}])
    assert validate({'source':'No applicability'},'訳文',project.data)==[]
    assert validate({'source':'Order ID: 3'},'訳文',project.data)==[]
    issues=validate({'source':'Order 3'},'訳文',project.data);assert len(issues)==1 and issues[0]['severity']=='WARNING' and issues[0]['expected']=='Original ID'
    write_json(tmp_path/'rules.json',v);assert json.loads((tmp_path/'rules.json').read_text(encoding='utf-8'))==v

@pytest.mark.conformance('M05-03','mock')
@pytest.mark.parametrize('kind',['numbers','comparisons','tag_scope','tag_text'])
def test_explicit_equivalence_and_tag_modes(project,kind):
    """Known 0.1.3 limitations are selectable bounded modes; heuristics are warnings and never semantic guarantees."""
    v=project.data['validators']
    if kind=='numbers':
        v['enabled']=['numbers'];row={'source':'Stage one, two, zero.'};assert blocking(validate(row,'段階1、2、ゼロ。',project.data));v['number_mode']='equivalent';assert not validate(row,'段階1、2、ゼロ。',project.data)
    elif kind=='comparisons':
        v['enabled']=['comparisons'];row={'source':'count >= 4'};assert blocking(validate(row,'4以上',project.data));v['comparison_mode']='equivalent';assert not validate(row,'4以上',project.data);assert blocking(validate(row,'4超',project.data))
    elif kind=='tag_scope':
        v.update(enabled=['tags'],tag_scope=True);assert any(i['category']=='heuristic' for i in validate({'source':'<b>WARNING</b>: Stay.'},'<b>警告：待機。</b>',project.data))
    else:
        v['enabled']=['tag_text'];assert validate({'source':'<b>WARNING</b>: Stay.'},'<b>WARNING</b>: 待機。',project.data)[0]['severity']=='WARNING'

@pytest.mark.conformance('M07-01','mock')
@pytest.mark.parametrize('mode,expected',[('none',0),('violations',1),('sample',1),('all',2),('manual',1),('risk',2)])
def test_reviewer_scope_selection(project,mode,expected):
    """Only selected reviewer scope is eligible; explicit full-review approval is required and no human approval is implied."""
    rows=[{'id':str(i),'source':'Do not proceed.','translation':'進むな。','issues':[] if i else [{'severity':'ERROR'}],'fingerprint':str(i),'repairs':0} for i in range(2)]
    project.data['reviewer'].update(mode=mode,sample_rate=0,full_review_enabled=True,risk_threshold=0)
    assert len(choose_rows(project,rows,['1']))==expected

@pytest.mark.conformance('M07-02','mock')
@pytest.mark.parametrize('fault',['id','hash','accept-change','missing','duplicate','invalid-json-shape','stale-validator'])
def test_review_faults_atomic(project,fake_backend,tmp_path,fault):
    """Malformed/stale reviewer replies cannot modify any translation, approval or repair count."""
    run(project,backend_factory=fake_backend);project.data['reviewer'].update(protocol='doscoi-review-v3',mode='manual')
    with __import__('contextlib').closing(Store(project.state)) as db:
        export_request(project,db,tmp_path/'packet.json',[db.rows()[0]['id']]);packet=json.loads((tmp_path/'packet.json').read_text(encoding='utf-8'));r=accept(packet);before=copy.deepcopy(db.rows())
        if fault=='id':r['repairs'][0]['translation_id']='unknown'
        elif fault=='hash':r['repairs'][0]['source_sha256']='wrong'
        elif fault=='accept-change':r['repairs'][0]['suggested_translation']='Changed'
        elif fault=='missing':r['repairs']=[]
        elif fault=='duplicate':r['repairs']*=2
        elif fault=='invalid-json-shape':r['extra']=True
        else:project.data['validators']['max_chars']=10
        with pytest.raises(ValueError):import_result(project,db,r)
        assert db.rows()==before

@pytest.mark.conformance('M07-03','mock')
def test_invalid_suggestion_and_accept_conflict(project,fake_backend,tmp_path):
    """AI ACCEPT never overrides fresh mechanical failures; adopting a blocking AI suggestion is refused, while manual draft editing remains possible."""
    run(project,backend_factory=fake_backend);project.data['reviewer'].update(protocol='doscoi-review-v3',mode='manual')
    project.data['validators']['max_chars']=1;project.data['validators']['enabled'].append('length')
    with __import__('contextlib').closing(Store(project.state)) as db:
        row=db.rows()[0];export_request(project,db,tmp_path/'packet.json',[row['id']]);packet=json.loads((tmp_path/'packet.json').read_text(encoding='utf-8'));import_result(project,db,accept(packet))
        row=db.rows()[0];assert row['state']=='REVIEW_REQUIRED' and row['validation_state']=='FAILED' and row['approval_state']=='UNAPPROVED'
        assert json.loads(row['reason'])['accept_conflicts_with_validation']
        before=row['translation']
        with pytest.raises(ValueError):edit_translation(project,db,row['id'],'invalid','accept_suggestion')
        assert db.get(row['id'])['translation']==before

@pytest.mark.conformance('M07-04','mock')
@pytest.mark.parametrize('fault',[401,403,429,'timeout','disconnect','malformed-json'])
def test_reviewer_failures_stop_or_checkpoint_without_fallback(project,fake_backend,monkeypatch,fault):
    """Reviewer auth/quota failures stop after one request; timeout/disconnect/broken JSON checkpoint failed review without altering translations or using fallback."""
    import app.reviewers.service as service
    write_json(project.root/'source.json',['Take 3 crystals, {name}.','Take 3 crystals, {name}.'])
    run(project,backend_factory=fake_backend);before=[(r['id'],r['translation']) for r in stored(project)]
    class Bad:
        calls=0;last_model_output='';last_usage={}
        def __init__(self,*args):pass
        def complete(self,*args):
            Bad.calls+=1
            if fault=='malformed-json':return '{broken',{}
            if fault=='timeout':raise TimeoutError('Synthetic timeout')
            raise RuntimeError('HTTP '+str(fault)+'; provider response omitted' if isinstance(fault,int) else 'Synthetic disconnect')
    monkeypatch.setattr(service,'TranslationBackend',Bad)
    project.data['reviewer'].update(backend='Local LLM',mode='all',full_review_enabled=True,protocol='doscoi-review-v3')
    with __import__('contextlib').closing(Store(project.state)) as db:
        review_online(project,db,db.rows());assert [(r['id'],r['translation']) for r in db.rows()]==before
        assert all(r['approval_state']=='UNAPPROVED' for r in db.rows())
        assert db.metrics()['review_failed']==Bad.calls
    assert Bad.calls==(1 if isinstance(fault,int) else 2)

@pytest.mark.conformance('M08-01','mock')
@pytest.mark.parametrize('configuration',list('ABCDEFGH'))
def test_pipeline_configurations(project,fake_backend,tmp_path,configuration):
    """Construct A–H with optional steps; validation/review-only imports require zero translation calls and keep approval separate."""
    project.data['reviewer']['backend']='disabled';project.data['validators']['enabled']=[] if configuration in 'AB' else ['numbers','placeholders','tags','terminology']
    project.data['terminology']['enabled']=configuration!='A'
    if configuration in 'BCDEF':project.data['glossary']={'crystals':'水晶'}
    if configuration=='C':project.data['validators']['custom']=[{'kind':'forbidden','value':'incorrect-test-word','name':'Strict project rule','severity':'ERROR'}]
    if configuration in 'BDE':
        ref=tmp_path/'ref.txt';ref.write_text('crystals reference');project.data['rag'].update(enabled=True,documents=[{'path':str(ref)}],threshold=-1)
        from app.rag.knowledge import KnowledgeBase
        KnowledgeBase(project).rebuild()
    reviewer_name='TEST ONLY configuration '+configuration
    if configuration in 'DH':
        class Reviewer:
            def __init__(self,*args):pass
            def complete(self,messages,schema):return json.dumps(accept(json.loads(messages[1]['content']))),{}
        register_backend(reviewer_name,Reviewer,test_only=True)
        project.data['reviewer'].update(backend='Local LLM',mode='all',full_review_enabled=True,protocol='doscoi-review-v3',engine={'backend':reviewer_name,'model':'test-only-reviewer'})
    if configuration=='E':project.data['reviewer'].update(backend='Codex CLI (JSON)',mode='manual',protocol='doscoi-review-v3')
    calls=fake_backend.calls
    if configuration in 'GH':
        packet=export_template(project,tmp_path/'existing.json')
        for item in packet['items']:item['translation']='水晶を3個、{name}。'
        import_translations(project,packet);assert fake_backend.calls==calls
    else:run(project,backend_factory=fake_backend)
    if configuration=='E':
        with __import__('contextlib').closing(Store(project.state)) as db:
            export_request(project,db,tmp_path/'review.json',[r['id'] for r in db.rows()])
    if configuration=='H':
        with __import__('contextlib').closing(Store(project.state)) as db:review_online(project,db,db.rows())
        assert fake_backend.calls==calls
    if configuration in 'DH':
        assert stored(project)[0]['semantic_state']=='ACCEPT';BACKENDS.pop(reviewer_name)
    plan=execution_plan(project);assert next(s for s in plan if s['stage']=='Quality validation')['enabled']==(configuration not in 'AB')
    assert stored(project)[0]['approval_state']=='UNAPPROVED'
    if configuration=='F':
        with __import__('contextlib').closing(Store(project.state)) as db:edit_translation(project,db,db.rows()[0]['id'],db.rows()[0]['translation'],'approve')
        assert stored(project)[0]['approval_state']=='APPROVED'

@pytest.mark.conformance('M09-01','mock')
def test_profile_roundtrip_and_privacy(project,tmp_path):
    """Shareable profile omits private text, paths, state and permission; local profile restores settings on a different project and reports missing references."""
    project.data['glossary']={'private-source':'private-target'};project.data['rag'].update(enabled=True,documents=[{'path':'missing-private.txt'}]);project.data['validators']['custom']=[{'kind':'required','value':'private-word'}]
    shared=export_profile(project,'Reusable',True);text=json.dumps(shared)
    assert 'private-' not in text and 'project_id' not in shared and 'permissions' not in shared
    project.data['engine']['plamo'].update(mode='context',seed=17,model_path='C:/private-model.gguf',runner='C:/private-runner.exe')
    shared=export_profile(project,'Native settings',True)
    assert shared['engine']['plamo']['mode']=='context' and shared['engine']['plamo']['seed']==17
    assert 'model_path' not in shared['engine']['plamo'] and 'runner' not in shared['engine']['plamo']
    project.data['output_policy']['default_mode']='review'
    local=export_profile(project,'Local',False);other=Project.new(tmp_path/'other.json');original_id=other.data['project_id'];candidate,missing=apply_profile(other,local)
    assert candidate.data['output_policy']['default_mode']=='review'
    assert candidate.data['project_id']==original_id and candidate.data['inputs']==[] and candidate.data['glossary']==project.data['glossary'] and missing
    assert not candidate.data['reviewer']['external_enabled'];write_json(tmp_path/'profile.json',local)
    assert apply_profile(other,json.loads((tmp_path/'profile.json').read_text(encoding='utf-8')))[0].data['engine']['model']==project.data['engine']['model']
    from app.core.destinations import guard_artifact
    assert guard_artifact(other,tmp_path/'empty-project-profile.json')==tmp_path/'empty-project-profile.json'

@pytest.mark.conformance('M10-01','mock')
def test_existing_import_atomic_and_project_isolation(project,tmp_path):
    """Wrong project, source hash or incomplete coverage cannot touch data; valid import has no generation and no approval."""
    packet=export_template(project,tmp_path/'template.json')
    for item in packet['items']:item['translation']='水晶3個、{name}。'
    before=original(project);bad=copy.deepcopy(packet);bad['items'][0]['source_sha256']='wrong'
    with pytest.raises(ValueError):import_translations(project,bad)
    assert not (project.state/'studio.sqlite3').exists()
    assert import_translations(project,packet)['llm_calls']==0
    other=Project.new(tmp_path/'different.json');other.data['inputs']=project.data['inputs'];other.data['state_folder']=str(project.state)
    with pytest.raises(ValueError):import_translations(other,{**packet,'project_id':other.data['project_id']})
    assert original(project)==before

@pytest.mark.conformance('M12-01','contract')
@pytest.mark.parametrize('fault',[400,401,403,404,429,500,'malformed','empty','duplicate-choices','truncated'])
def test_fault_injection_transport(project,wire,fault):
    """Local HTTP faults fail without fallback, secret echo, source write or fabricated output."""
    url,calls,responses=wire;project.data['engine'].update(endpoint=url+'/v1',retries=0)
    if isinstance(fault,int):responses.append((fault,b'private source and credential echo'))
    elif fault=='malformed':responses.append((200,b'not json'))
    elif fault=='empty':responses.append((200,{'choices':[{'message':{'content':''}}]}))
    elif fault=='duplicate-choices':responses.append((200,{'choices':[{'message':{'content':'{}'}}]*2}))
    else:responses.append((200,{'choices':[{'finish_reason':'length','message':{'content':'{}'}}]}))
    before=original(project);result=run(project)
    assert result['failed']==1 and original(project)==before and len(calls)==1
    row=stored(project)[0];assert row['translation']=='' and 'private source and credential echo' not in row['reason']

@pytest.mark.conformance('M12-02','mock')
@pytest.mark.parametrize('fault',['missing-document','bad-pdf','bad-regex','bad-endpoint','connection-refused'])
def test_configuration_faults(project,tmp_path,fault):
    """Missing/corrupt inputs and invalid settings produce explicit errors without changing source or selecting a fallback."""
    before=original(project)
    if fault in ['missing-document','bad-pdf']:
        from app.rag.knowledge import KnowledgeBase
        path=tmp_path/'bad.pdf'
        if fault=='bad-pdf':path.write_text('not a PDF')
        project.data['rag']['documents']=[{'path':str(path)}]
        with pytest.raises(Exception):KnowledgeBase(project).rebuild()
    elif fault=='bad-regex':
        project.data['validators']['custom']=[{'kind':'regex','value':'[','severity':'ERROR'}]
        with pytest.raises(ValueError):validate({'source':'a'},'b',project.data)
    elif fault=='bad-endpoint':
        with pytest.raises(ValueError):Transport('file:///private')
    else:
        sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.close()
        with pytest.raises(RuntimeError):Transport(f'http://127.0.0.1:{port}',timeout=1).call('/models')
    assert original(project)==before

@pytest.mark.conformance('M13-01','mock')
def test_stop_and_resume_without_duplicate_generation(project,fake_backend):
    """Stop persists one completed response, resume reuses it, and simulated interrupted state recovers under bounded retry budget."""
    control=Control();control.stop.set();assert run(project,control,backend_factory=fake_backend)['processed']==0
    assert run(project,backend_factory=fake_backend)['translated']==1;calls=fake_backend.calls
    assert run(project,backend_factory=fake_backend)['translated']==1 and fake_backend.calls==calls
    with __import__('contextlib').closing(Store(project.state)) as db:db.update(db.rows()[0]['id'],state='TRANSLATING')
    prepare(project);assert stored(project)[0]['state'] in {'PENDING','PASSED'}

@pytest.mark.conformance('M13-02','mock')
def test_pause_resume_and_bounded_retry(project,fake_backend):
    """Pause prevents scheduling, resume completes, and exhausted failure budgets do not silently retry or select another model."""
    control=Control();control.paused.set();started=threading.Event();done=[]
    thread=threading.Thread(target=lambda:done.append(run(project,control,lambda e:started.set() if e['event']=='start' else None,backend_factory=fake_backend)))
    calls=fake_backend.calls;thread.start()
    try:
        assert started.wait(5);assert fake_backend.calls==calls
        control.paused.clear();thread.join(8);assert not thread.is_alive() and done[0]['translated']==1
    finally:control.stop.set();control.paused.clear();thread.join(8)
    class Fail:
        calls=0
        def __init__(self,*a):pass
        def complete(self,*a):Fail.calls+=1;raise RuntimeError('Synthetic disconnect')
    other=project.duplicate(project.root/'failure.json');other.data['engine']['retries']=1
    run(other,backend_factory=Fail);assert Fail.calls==2
    run(other,backend_factory=Fail);assert Fail.calls==2

@pytest.mark.conformance('M13-03','mock')
def test_actual_child_process_crash_recovery(project,fake_backend):
    """A child process exits abnormally after committing TRANSLATING; a new process context recovers durable state without modifying the source."""
    import subprocess,os,sys
    before=original(project);prepare(project)
    script="import os,sys;from pathlib import Path;from app.storage.database import Store;db=Store(Path(sys.argv[1]));db.update(db.rows()[0]['id'],state='TRANSLATING');os._exit(73)"
    env=dict(os.environ);env['PYTHONPATH']=str(Path(__file__).resolve().parents[2])
    result=subprocess.run([sys.executable,'-c',script,str(project.state)],env=env,timeout=10,capture_output=True)
    assert result.returncode==73 and stored(project)[0]['state']=='TRANSLATING'
    prepare(project);assert stored(project)[0]['state']=='PENDING'
    assert run(project,backend_factory=fake_backend)['translated']==1 and original(project)==before

@pytest.mark.conformance('M14-01','mock')
@pytest.mark.parametrize('fault',['id','source-hash','request','duplicate','missing'])
def test_translation_identity_with_quality_disabled(project,fault):
    """Even with all quality rules disabled, wrong ID/source/request, duplicate and incomplete replies cannot be decoded."""
    project.data['validators']['enabled']=[];rows=adapter_for(project).extract(project);request=request_for(project,rows,{r['id']:[] for r in rows});packet=json.loads(request['messages'][1]['content'].split('\n')[-1]);r=reply(packet,'訳文')
    if fault=='id':r['translations'][0]['id']='other'
    elif fault=='source-hash':r['translations'][0]['source_sha256']='other'
    elif fault=='request':r['request_id']='other'
    elif fault=='duplicate':r['translations']*=2
    else:r['translations']=[]
    with pytest.raises(ValueError):decode_translations(json.dumps(r),rows,request['request_id'],request['source_sha256'],request['segment_layouts'])

@pytest.mark.conformance('M15-01','mock')
@pytest.mark.parametrize('kind',['review-packet','existing-template','artifact'])
def test_all_artifact_paths_protect_sources(project,fake_backend,kind):
    """Review/template/profile/preset destinations cannot overwrite source or state, including when source is valid JSON."""
    run(project,backend_factory=fake_backend);before=original(project);source=project.resolve(project.data['inputs'][0])
    if kind=='review-packet':
        project.data['reviewer']['mode']='manual'
        with __import__('contextlib').closing(Store(project.state)) as db:
            with pytest.raises(ValueError):export_request(project,db,source,[db.rows()[0]['id']])
    elif kind=='existing-template':
        with pytest.raises(ValueError):export_template(project,source)
    else:
        from app.core.destinations import guard_artifact
        with pytest.raises(ValueError):guard_artifact(project,source)
        with pytest.raises(ValueError):guard_artifact(project,project.state/'studio.sqlite3')
    assert original(project)==before

@pytest.mark.conformance('M15-02','mock')
def test_output_write_failure_preserves_source_and_existing_target(project,fake_backend,monkeypatch):
    """A denied atomic output write leaves source, saved translation and an existing output untouched and reports the failure."""
    from app.core.exports import export_results
    run(project,backend_factory=fake_backend);before=original(project);text=stored(project)[0]['translation'];out=project.root/'export-test';folder=out/'validated';folder.mkdir(parents=True);target=folder/'source.json';target.write_bytes(b'previous output')
    import os
    original_replace=os.replace
    def denied(source,destination):
        if Path(destination)==target:raise PermissionError('Synthetic output denial')
        return original_replace(source,destination)
    monkeypatch.setattr('app.core.config.os.replace',denied)
    with pytest.raises(PermissionError):export_results(project,destination=out)
    assert target.read_bytes()==b'previous output' and original(project)==before and stored(project)[0]['translation']==text

@pytest.mark.conformance('M16-01','mock')
@pytest.mark.parametrize('permissions',[{}, {'external_enabled':True}, {'paid_enabled':True}])
def test_external_permission_not_inferred(permissions):
    """External/potentially paid permission requires both explicit gates; profiles cannot grant it and no real request is sent."""
    with pytest.raises(PermissionError):Transport('https://example.invalid/v1',permissions)

@pytest.mark.conformance('M17-01','mock')
def test_manifest_and_history_match_effective_settings(project,fake_backend):
    """Run manifest, source digest, selected model, raw decode, stage decisions and adoption history match effective configuration."""
    run(project,backend_factory=fake_backend);manifest=json.loads(next(project.state.glob('runs/*/manifest.json')).read_text(encoding='utf-8'));row=stored(project)[0]
    assert manifest['effective_settings']['engine']['model']==project.data['engine']['model']
    assert manifest['source_utf8_sha256'][row['id']]==hashlib.sha256(row['source'].encode()).hexdigest()
    assert manifest['execution_plan']==execution_plan(project)
    with __import__('contextlib').closing(Store(project.state)) as db:
        assert db.request_history(row['id']) and db.history(row['id'])
        edit_translation(project,db,row['id'],row['translation'],'approve');assert any(h['event'].startswith('approve') for h in db.history(row['id']))

@pytest.mark.conformance('M18-01','mock')
def test_backend_reviewer_and_validator_extensions(project,tmp_path):
    """Explicit test-only backend/reviewer registration and validator compose without editing the translation core or changing its selected model."""
    from app.validators.engine import register_validator,PLUGINS,RULES
    class Echo:
        last_diagnostics={};last_model_output=''
        def __init__(self,*a):pass
        def complete(self,messages,schema):
            packet=json.loads(messages[1]['content'].split('\n')[-1]);r=accept(packet) if 'items' in packet else reply(packet,'水晶3個、{name}。');return json.dumps(r),{}
    backend='TEST ONLY conformance translator';reviewer='TEST ONLY conformance reviewer';name='test_only_validator'
    register_backend(backend,Echo,test_only=True);register_backend(reviewer,Echo,test_only=True)
    register_validator(name,'TEST ONLY check',lambda row,text,config:[] if '水晶' in text else [{'rule':name,'severity':'ERROR','category':'test','message':'missing'}])
    try:
        project.data['engine']['backend']=backend;project.data['validators']['enabled'].append(name)
        assert run(project)['passed']==1
        before=copy.deepcopy(project.data['engine']);project.data['reviewer'].update(backend='Custom reviewer',mode='all',full_review_enabled=True,protocol='doscoi-review-v3',engine={'backend':reviewer,'model':'test-review'})
        with __import__('contextlib').closing(Store(project.state)) as db:review_online(project,db,db.rows());assert db.rows()[0]['semantic_state']=='ACCEPT'
        assert project.data['engine']==before and stored(project)[0]['approval_state']=='UNAPPROVED'
    finally:BACKENDS.pop(backend);BACKENDS.pop(reviewer);PLUGINS.pop(name);RULES.pop(name)

@pytest.mark.conformance('M18-02','mock')
def test_adapter_extension_extract_and_rebuild(project,tmp_path):
    """A small KEY::text adapter preserves key metadata, stable identity and source bytes while rebuilding a separate translated copy."""
    class PairAdapter:
        def extract(self,p):
            path=p.resolve(p.data['inputs'][0]);raw=path.read_text(encoding='utf-8');key,text=raw.split('::',1)
            return [{'id':digest([str(path),key])[:24],'source':text,'path':str(path),'location':[key],'file_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}]
        def render(self,path,rows,translations):return (rows[0]['location'][0]+'::'+translations.get(rows[0]['id'],rows[0]['source'])).encode()
    path=tmp_path/'source.pair';path.write_text('key-1::Hello world',encoding='utf-8');project.data.update(adapter='test-only-pair',inputs=[str(path)])
    register_adapter('test-only-pair',PairAdapter)
    try:
        rows=adapter_for(project).extract(project);assert adapter_for(project).extract(project)==rows
        assert adapter_for(project).render(path,rows,{rows[0]['id']:'こんにちは'})=='key-1::こんにちは'.encode()
        assert path.read_text()=='key-1::Hello world'
    finally:ADAPTERS.pop('test-only-pair')

@pytest.mark.conformance('M19-01','mock')
def test_common_evaluation_separate_from_runtime(project,fake_backend):
    """Compare already generated outputs under common evaluation rules; runtime Validator metadata and absent performance/ratings remain separate."""
    from app.benchmark.lab import compare,snapshot
    run(project,backend_factory=fake_backend);a=snapshot(project,'A');a['runtime_validator_fingerprint']=project.validation_fingerprint();b=copy.deepcopy(a);b['label']='B'
    project.data['validators'].update(enabled=['length'],max_chars=1);before=fake_backend.calls
    report=compare(project,[a,b]);assert fake_backend.calls==before and report['evaluation_validator_fingerprint']!=a['runtime_validator_fingerprint']
    assert all(x['validator_pass_rate']==0 for x in report['summary']) and report['rows'][0]['ratings_subjective']=={}

@pytest.mark.conformance('M19-02','mock')
def test_arbitrary_profile_execution_and_common_comparison(project):
    """Run two registered model-agnostic profiles in isolated states, reuse the same source IDs, and compare with common evaluation rules."""
    from app.benchmark.lab import run_profiles,compare
    class Backend:
        last_diagnostics={};last_model_output=''
        def __init__(self,*args):pass
        def complete(self,messages,schema):return json.dumps(reply(json.loads(messages[1]['content'].split('\n')[-1]),'水晶3個、{name}。')),{}
    name='TEST ONLY profile transport';register_backend(name,Backend,test_only=True)
    try:
        project.data['engine']['backend']=name
        first=export_profile(project,'One',False);second=copy.deepcopy(first);second['validators']['enabled']=[]
        results=run_profiles(project,{'One':first,'Two':second})
        assert len(results)==2 and results[0]['rows'][0]['id']==results[1]['rows'][0]['id']
        assert results[0]['runtime_validator_fingerprint']!=results[1]['runtime_validator_fingerprint']
        assert results[1]['rows'][0]['validation_state']=='UNCHECKED'
        for item in results:
            loaded=Project.load(item['project_file']);assert stored(loaded)[0]['translation']==item['rows'][0]['translation']
        assert len(compare(project,results)['summary'])==2
    finally:BACKENDS.pop(name)

@pytest.mark.conformance('M20-01','mock')
def test_old_project_load_and_revalidate_retains_history(project,fake_backend,tmp_path):
    """0.1.3-style Project JSON loads with existing results; Validator-only revalidation generates no translation and retains history."""
    run(project,backend_factory=fake_backend);row=stored(project)[0];calls=fake_backend.calls
    old=copy.deepcopy(project.data)
    for k in ['number_mode','comparison_mode','tag_scope']:old['validators'].pop(k,None)
    write_json(tmp_path/'legacy.json',old);loaded=Project.load(tmp_path/'legacy.json');revalidate(loaded)
    assert fake_backend.calls==calls and stored(loaded)[0]['translation']==row['translation']

@pytest.mark.conformance('M01-LIVE-EXTERNAL','live')
def test_external_real_connection_not_authorized():
    """No external AI was authorized for 0.1.4; local contracts do not count as real provider tests."""
    pytest.skip('No external API approval/credentials; real external connection BLOCKED, local contracts tested separately')
