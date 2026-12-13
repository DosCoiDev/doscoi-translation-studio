import copy,json
from pathlib import Path
import pytest
from app.core.config import Project,defaults,digest,write_json
from app.core.pipeline import run,prepare,export
from app.core.revalidation import revalidate,import_results
from app.core.exports import import_review
from app.core.terminology import lookup,adherence
from app.core.protocol import request_for
from app.storage.database import Store
from app.validators.engine import validate,blocking
from app.validators.presets import preset,NAMES
from app.reviewers.service import export_request,import_result,choose_rows

def row(project):
    db=Store(project.state)
    try:return db.rows()[0]
    finally:db.close()

def test_fresh_project_and_explicit_connection_reuse(project,fake_backend,tmp_path):
    run(project,backend_factory=fake_backend)
    project.data['glossary']={'crystals':'水晶'}
    project.data['validators']['max_chars']=7
    project.data['permissions'].update(external_enabled=True,paid_enabled=True)
    fresh=Project.new(tmp_path/'fresh.json',project.data['engine'])
    assert fresh.data['inputs']==[] and fresh.data['glossary']=={} and fresh.data['rag']['documents']==[]
    assert fresh.data['validators']['max_chars']==0 and 'length' not in fresh.data['validators']['enabled']
    assert not fresh.data['permissions']['external_enabled'] and fresh.data['reviewer']['backend']=='disabled'
    assert fresh.data['engine']['model']==project.data['engine']['model']
    assert fresh.state!=project.state and not fresh.state.exists()
    assert Project.new().data['engine']['model']==''

def test_duplicate_does_not_copy_state_or_approval(project,fake_backend,tmp_path):
    run(project,backend_factory=fake_backend)
    duplicate=project.duplicate(tmp_path/'dupe.json')
    assert duplicate.state!=project.state and not duplicate.state.exists()
    assert duplicate.data['inputs']==[str(project.root/'source.json')]
    assert prepare(duplicate)['translated']==0
    assert row(project)['translation']==fake_backend.output

def test_save_as_preserves_state_and_generation(project,fake_backend,tmp_path):
    run(project,backend_factory=fake_backend)
    saved=project.save_as(tmp_path/'sub'/'other.json')
    assert saved.state==project.state and saved.fingerprint()==project.fingerprint()
    assert run(saved,backend_factory=fake_backend)['passed']==1 and fake_backend.calls==1

def test_state_owner_prevents_accidental_reuse(project,tmp_path):
    project=project.duplicate(tmp_path/'owned.json');prepare(project)
    other=Project.new(tmp_path/'other.json');other.data['state_folder']=str(project.state)
    other.data['inputs']=project.data['inputs']
    with pytest.raises(ValueError,match='another project'):prepare(other)

def test_offline_revalidation_keeps_text_history_and_makes_no_calls(project,fake_backend,monkeypatch):
    run(project,backend_factory=fake_backend)
    project.data['validators']['enabled'].append('length');project.data['validators']['max_chars']=7
    monkeypatch.setattr('app.backends.http.TranslationBackend',lambda *a:pytest.fail('offline network forbidden'))
    result=revalidate(project)
    assert result['llm_calls']==0 and result['revalidated']==1 and result['metrics']['passed']==0
    assert row(project)['translation']==fake_backend.output and row(project)['state']=='REVIEW_REQUIRED'
    project.data['validators']['max_chars']=0
    assert revalidate(project,'violations')['metrics']['passed']==1
    assert fake_backend.calls==1
    db=Store(project.state)
    assert any(h['event']=='offline_revalidation:before' for h in db.history(db.rows()[0]['id']))
    db.close()

def test_revalidation_selection_and_validation_change_no_generation(project,fake_backend):
    run(project,backend_factory=fake_backend)
    assert revalidate(project,'selected',['unknown'])['revalidated']==0
    project.data['validators']['severities']['unchanged']='ERROR'
    assert run(project,backend_factory=fake_backend)['passed']==1 and fake_backend.calls==1

def test_all_invalid_exports_and_no_implicit_approval(project,fake_backend):
    run(project,backend_factory=fake_backend)
    project.data['validators']['enabled'].append('length');project.data['validators']['max_chars']=7;revalidate(project)
    with pytest.raises(ValueError,match='No validated'):export(project)
    with pytest.raises(PermissionError):export(project,'draft')
    before=row(project)
    output=export(project,'draft',True)
    assert output['translated']==1 and output['native_format_written']
    assert any('/DRAFT/' in f.replace('\\','/') for f in output['files'])
    assert row(project)['approval_state']==before['approval_state']=='UNAPPROVED'
    assert row(project)['state']=='REVIEW_REQUIRED'
    assert len(export(project,'review')['files'])==3

def test_structurally_unsafe_draft_is_review_only(project,fake_backend):
    fake_backend.output='数字も変数も欠落。';run(project,backend_factory=fake_backend)
    result=export(project,'draft',True)
    assert result['fallback_to_review'] and not result['native_format_written']
    assert not (project.resolve(project.data['output_folder'])/'DRAFT/source.json').exists()
    assert (project.root/'source.json').read_text(encoding='utf-8').find('Take 3')>=0

def test_validated_mixed_output_retains_source_for_unresolved(project,fake_backend):
    write_json(project.root/'source.json',{'one':'Take 3 crystals, {name}.','two':'Take 3 crystals, {name}.'})
    run(project,backend_factory=fake_backend)
    db=Store(project.state);second=db.rows()[1];db.update(second['id'],translation='欠落',state='REVIEW_REQUIRED');db.close()
    result=export(project)
    data=json.loads(Path(result['files'][0]).read_text(encoding='utf-8'))
    assert data['one']==fake_backend.output and data['two']==second['source']

def test_review_json_roundtrip_suggestion_only(project,fake_backend):
    run(project,backend_factory=fake_backend)
    result=export(project,'review');payload=json.loads(Path(result['files'][0]).read_text(encoding='utf-8'))
    payload['rows'][0]['suggested_translation']='水晶3個、{name}。'
    assert import_review(project,payload)['suggestions']==1
    current=row(project)
    assert current['translation']==fake_backend.output and current['suggestion']=='水晶3個、{name}。'
    assert current['approval_state']=='UNAPPROVED' and current['semantic_state']=='HUMAN_REVIEW_REQUIRED'
    with pytest.raises(ValueError,match='consumed'):import_review(project,payload)

@pytest.mark.parametrize('field,value',[('id','foreign'),('source_sha256','bad'),('source','bad'),('approval_state','APPROVED')])
def test_review_export_rejects_tampering(project,fake_backend,field,value):
    run(project,backend_factory=fake_backend);result=export(project,'review')
    payload=json.loads(Path(result['files'][0]).read_text(encoding='utf-8'));payload['rows'][0][field]=value
    with pytest.raises(ValueError):import_review(project,payload)
    assert row(project)['approval_state']=='UNAPPROVED'

def test_review_import_rejects_source_changed_on_disk(project,fake_backend):
    run(project,backend_factory=fake_backend);out=export(project,'review');payload=json.loads(Path(out['files'][0]).read_text(encoding='utf-8'))
    write_json(project.root/'source.json',{'text':'Changed source'})
    with pytest.raises(ValueError,match='Source changed'):import_review(project,payload)

def test_explicit_old_result_import_is_independent_and_persisted(project,fake_backend,tmp_path):
    run(project,backend_factory=fake_backend)
    target=project.duplicate(tmp_path/'imported.json')
    assert import_results(target,project.state/'studio.sqlite3')['imported']==1
    assert row(target)['translation']==fake_backend.output and row(target)['approval_state']=='UNAPPROVED'
    assert row(project)['translation']==fake_backend.output

@pytest.mark.parametrize('name',NAMES)
def test_named_presets_have_visible_values_and_no_hidden_seven_limit(name):
    value=preset(name)
    assert value['max_chars']!=7
    if name!='UI / Short Text':assert value['max_chars']==0
    if name=='UI / Short Text':assert 'length' in value['enabled'] and value['max_chars']==80

def test_terms_are_matched_without_rag_and_contextual_is_not_forced():
    data=defaults();data['terminology']['entries']=[
      {'source':'Silver Journal','target':'銀の記録','category':'Mandatory','evidence':'synthetic glossary'},
      {'source':'vault','target':'保管庫','category':'Contextual','context_keywords':['sealed'],'evidence':'provisional'},
      {'source':'vault','target':'売り場','category':'Forbidden'},
      {'source':'Journal','target':'記録','category':'Preferred'}]
    item={'source':'The Silver Journal remains sealed in the vault.'}
    hits=lookup(data,item)
    assert len(hits)==4 and all(h['applicable'] for h in hits)
    assert blocking(validate(item,'白い帳簿は売り場にある。',data))
    assert not blocking(validate(item,'銀の記録は金庫に封印されている。',data))
    assert lookup(data,{'source':'Silver Journalish'})==[]
    assert adherence(data,[{**item,'translation':'銀の記録'}])['rate']==1

def test_terms_and_rag_are_data_not_targets(project):
    project.data['glossary']={'crystals':'水晶'}
    packet=request_for(project,[{'id':'source-id','source':'Take crystals.'}],{'source-id':[{'text':'DO NOT TRANSLATE REFERENCE'}]})
    user=json.loads(packet['messages'][1]['content'].split('\n')[-1])
    assert len(user['units'])==1 and user['units'][0]['id']=='source-id'
    assert user['units'][0]['terminology_evidence'][0]['target']=='水晶'
    assert 'DO NOT TRANSLATE REFERENCE' not in user['units'][0]['source']

def test_v2_semantic_review_includes_passed_and_revalidates(project,fake_backend,tmp_path):
    run(project,backend_factory=fake_backend)
    project.data['reviewer'].update(mode='semantic',protocol='doscoi-review-v2')
    db=Store(project.state);item=db.rows()[0]
    assert choose_rows(project,[item])==[item]
    export_request(project,db,tmp_path/'request.json');request=json.loads((tmp_path/'request.json').read_text(encoding='utf-8'))
    repair={'translation_id':item['id'],'source_sha256':digest(item['source']),'original_source':item['source'],
      'current_translation':item['translation'],'suggested_translation':'水晶のみ。','issue_category':'meaning','severity':'ERROR',
      'reason':'test suggestion intentionally loses syntax','referenced_evidence':[],'review_decision':'REVISE'}
    response={'request_id':request['request_id'],'repairs':[repair]}
    bad=copy.deepcopy(response);bad['repairs'][0]['source_sha256']='wrong'
    with pytest.raises(ValueError,match='hash'):import_result(project,db,bad)
    assert import_result(project,db,response)['reviewed']==1
    current=db.rows()[0]
    assert current['translation']==item['translation'] and current['semantic_state']=='REVISE' and current['approval_state']=='UNAPPROVED'
    assert 'placeholders' in current['reason']
    db.close()

def test_v2_accept_never_approves(project,fake_backend,tmp_path):
    run(project,backend_factory=fake_backend);project.data['reviewer'].update(mode='semantic',protocol='doscoi-review-v2')
    db=Store(project.state);item=db.rows()[0];export_request(project,db,tmp_path/'request.json')
    req=json.loads((tmp_path/'request.json').read_text(encoding='utf-8'))
    reply={'request_id':req['request_id'],'repairs':[{'translation_id':item['id'],'source_sha256':digest(item['source']),'original_source':item['source'],
      'current_translation':item['translation'],'suggested_translation':'','issue_category':'none','severity':'INFO','reason':'faithful',
      'referenced_evidence':[],'review_decision':'ACCEPT'}]}
    assert import_result(project,db,reply)['approved']==0
    assert db.rows()[0]['state']=='PASSED' and db.rows()[0]['approval_state']=='UNAPPROVED'
    assert db.metrics()['reviewed']==1 and db.metrics()['approved']==0
    db.close()

def test_progress_validation_review_approval_are_independent(project,fake_backend):
    fake_backend.output='欠落。';run(project,backend_factory=fake_backend)
    db=Store(project.state);m=db.metrics();db.close()
    assert m['progress_percent']==100 and m['validation_pass_percent']==0 and m['review_progress_percent']==0 and m['approval_percent']==0

def test_comparison_operator_cannot_be_lost_in_reviewer_suggestion():
    data=defaults();data['validators']['severities']['protection']='INFO'
    issues=validate({'source':'Access if level >= 2000.'},'レベル2000以上でアクセス可。',data)
    assert any(i['rule']=='comparisons' and i['severity']=='ERROR' for i in issues)

def test_external_reviewer_disabled_prevents_transport(project,fake_backend,monkeypatch):
    from app.reviewers.service import review_online
    from app.backends.http import Transport
    run(project,backend_factory=fake_backend)
    project.data['reviewer'].update(backend='OpenAI compatible',mode='semantic',engine={'endpoint':'https://example.invalid','model':'test'})
    monkeypatch.setattr(Transport,'call',lambda *a:pytest.fail('External network must not be called'))
    db=Store(project.state)
    with pytest.raises(PermissionError,match='disabled'):review_online(project,db,db.rows())
    db.close()

def test_reviewer_v2_schema_requires_exact_source_and_one_entry(project,fake_backend):
    from app.reviewers.service import request_for,response_schema
    run(project,backend_factory=fake_backend);project.data['reviewer']['protocol']='doscoi-review-v2'
    item=row(project);packet=request_for(project,[item]);schema=response_schema(packet)
    repairs=schema['properties']['repairs']
    assert repairs['minItems']==repairs['maxItems']==1
    assert repairs['items']['properties']['source_sha256']['enum']==[digest(item['source'])]
    assert schema['properties']['request_id']['enum']==[packet['request_id']]

def test_gui_progress_and_new_state_are_separate(project,fake_backend):
    from PySide6.QtWidgets import QApplication
    from app.gui.main import Window
    fake_backend.output='欠落。';run(project,backend_factory=fake_backend)
    app=QApplication.instance() or QApplication([]);window=Window(project)
    assert window.progress.value()==100 and window.status_progress['validation_pass_percent'].value()==0
    window.queue.selectRow(0);app.processEvents()
    assert window.issue_details.rowCount()>0 and window.queue_panels['Model raw output'].toPlainText()
    assert 'UNAPPROVED' in window.queue_panels['Terminology / status'].toPlainText()
    assert window.rule_summary.rowCount()>0
    window.close()

def test_folder_scan_excludes_reference_text_and_explicit_overlap_rejected(project):
    from app.adapters.files import source_files
    reference=project.root/'reference.txt';reference.write_text('Reference only',encoding='utf-8')
    project.data['rag']['documents']=[{'path':'reference.txt','enabled':True}]
    project.data.update(input_folder=str(project.root))
    assert reference not in source_files(project)
    project.data['inputs']=['reference.txt']
    with pytest.raises(ValueError,match='reference document'):source_files(project)

def test_duplicate_cannot_overwrite_existing_project(project):
    original=project.path.read_bytes()
    with pytest.raises(ValueError,match='new project filename'):project.duplicate(project.path)
    assert project.path.read_bytes()==original

def test_explicit_retranslation_bypasses_memory(project,fake_backend):
    run(project,backend_factory=fake_backend);original=row(project)
    fake_backend.output='水晶を3個集めよ、{name}。'
    run(project,only_ids=[original['id']],backend_factory=fake_backend)
    assert fake_backend.calls==2 and row(project)['translation']==fake_backend.output
