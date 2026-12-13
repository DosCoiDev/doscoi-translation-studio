import copy,json,hashlib
from pathlib import Path
import pytest
from app.core.config import Project,defaults
from app.core.pipeline import run
from app.storage.database import Store
from app.reviewers.service import export_request,import_result,choose_rows
from app.reviewers.risk import assess

def prepare_reply(project,fake_backend,tmp_path):
    run(project,backend_factory=fake_backend)
    project.data['project_id']='independent-test-project'
    project.data['reviewer'].update(protocol='doscoi-review-v3',mode='manual')
    db=Store(project.state);item=db.rows()[0]
    export_request(project,db,tmp_path/'request.json',[item['id']])
    packet=json.loads((tmp_path/'request.json').read_text(encoding='utf-8'))
    reply={k:packet[k] for k in ['request_id','project_id','export_id','validator_fingerprint']}
    reply['repairs']=[{**{k:packet['items'][0][k] for k in ['translation_id','original_source','source_sha256','current_translation','current_translation_sha256']},
        'suggested_translation':'','issue_category':'none','severity':'INFO','reason':'synthetic test accepts faithful translation','referenced_evidence':[], 'review_decision':'ACCEPT'}]
    return db,packet,reply

def test_v3_roundtrip_has_all_bindings_without_approval(project,fake_backend,tmp_path):
    db,p,reply=prepare_reply(project,fake_backend,tmp_path)
    assert p['items'][0]['source_sha256']==hashlib.sha256(p['items'][0]['source'].encode()).hexdigest()
    assert import_result(project,db,reply)['reviewed']==1
    assert db.rows()[0]['approval_state']=='UNAPPROVED' and db.rows()[0]['semantic_state']=='ACCEPT'
    db.close()

@pytest.mark.parametrize('key',['project_id','export_id','validator_fingerprint','translation_id','source_sha256','current_translation_sha256'])
def test_v3_tampered_bindings_rejected(project,fake_backend,tmp_path,key):
    db,p,reply=prepare_reply(project,fake_backend,tmp_path)
    if key in reply:reply[key]='stale'
    else:reply['repairs'][0][key]='stale'
    with pytest.raises(ValueError):import_result(project,db,reply)
    assert db.rows()[0]['repairs']==0
    db.close()

def test_changed_validator_rejects_old_review(project,fake_backend,tmp_path):
    db,p,reply=prepare_reply(project,fake_backend,tmp_path)
    project.data['validators']['max_chars']=7
    with pytest.raises(ValueError,match='Validator'):import_result(project,db,reply)
    assert db.rows()[0]['semantic_state']=='UNREVIEWED'
    db.close()

def test_risk_explains_priority_and_is_not_probability(project):
    project.data['rag']['enabled']=True
    row={'source':'Do not grant access unless clearance is >= 2000.','references':[]}
    result=assess(project.data,row)
    assert result['priority']=='high' and not result['low_risk_guarantee'] and 'not mistranslation probability' in result['meaning']
    assert {'negation','condition','comparison','quantity_or_unit','insufficient_retrieval'} <= {r['factor'] for r in result['factors']}

def test_risk_mode_reviews_mechanically_passed_high_priority(project,fake_backend):
    run(project,backend_factory=fake_backend);db=Store(project.state);item=db.rows()[0]
    project.data['reviewer'].update(mode='risk',risk_threshold=1)
    assert choose_rows(project,[item])==[item]
    project.data['reviewer']['risk_threshold']=100
    assert choose_rows(project,[item])==[]
    db.close()

def test_request_stages_are_separate_and_unknown_is_not_relabelled(project,fake_backend):
    run(project,backend_factory=fake_backend);db=Store(project.state);item=db.rows()[0]
    db.attempt([item['id']],'separate-reviewer',2.5,{'prompt_tokens':1},'',project.data['engine'],stage='review')
    m=db.metrics()
    assert m['review_seconds_measured']==2.5 and m['translation_seconds_measured']>=0
    assert m['repair_success_rate'] is None and item['translation_state']=='GENERATED'
    db.close()

def test_native_backend_controls_disabled_in_gui(project):
    from PySide6.QtWidgets import QApplication
    from app.gui.main import Window
    from app.backends.capabilities import DEDICATED
    app=QApplication.instance() or QApplication([]);window=Window(project)
    from PySide6.QtWidgets import QGroupBox
    for group in window.findChildren(QGroupBox):
        if group.isCheckable():group.setChecked(True)
    window.bindings['engine.backend'][0].setCurrentText(DEDICATED);window.backend_selected()
    for key in ['engine.system_prompt','engine.structured_output','engine.thinking','engine.batch_size','engine.top_p']:
        assert not window.bindings[key][0].isEnabled()
    assert window.bindings['engine.temperature'][0].isEnabled() and window.bindings['engine.plamo.mode'][0].isEnabled()
    assert window.bindings['engine.batch_size'][0].value()==1
    assert 'dedicated_translation' in window.capability_info.toPlainText()
    window.close()

def test_cli_automatic_execution_fails_closed():
    from app.reviewers.codex_bridge import start
    with pytest.raises(PermissionError,match='file-read isolation'):start({'approved':True})

def test_real_controls_are_protected_independently_of_model():
    from app.core.protocol import protect,restore
    original='Hello\nnext\tvalue\x01'
    masked,codes=protect(original)
    assert '\n' not in masked and '\x01' not in masked and restore(masked,codes)==original
    with pytest.raises(ValueError):restore(masked+next(iter(codes)),codes)

def test_source_syntax_rule_detects_lost_real_newline_with_user_severity():
    from app.validators.engine import validate
    from app.core.config import Project
    project=Project.new();project.data['validators']['severities']['source_syntax']='INFO'
    assert any(i['rule']=='source_syntax' and i['severity']=='INFO' for i in validate({'source':'First.\nNext.'},'最初。次。',project.data))
