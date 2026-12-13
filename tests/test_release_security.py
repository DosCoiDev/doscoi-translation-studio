"""Release audit regressions; synthetic credentials and temporary files only."""
import io,json,os
from pathlib import Path
from unittest.mock import Mock
import pytest
from app.core.config import Project,write_json
from app.core.pipeline import run,export
from app.storage.database import Store
from app.adapters.files import export_files,adapter_for,leaves
from app.backends.http import Transport
from app.runtimes.specs import defaults as runtime_defaults,export_profile

def test_export_ignores_preexisting_temporary_hardlink(project,fake_backend):
    run(project,backend_factory=fake_backend);source=project.root/'source.json';before=source.read_bytes()
    folder=project.resolve(project.data['output_folder'])/'validated';folder.mkdir(parents=True,exist_ok=True)
    os.link(source,folder/'source.json.doscoi-tmp')
    export(project)
    assert source.read_bytes()==before

def test_legacy_export_cannot_overwrite_reference(project,fake_backend):
    run(project,backend_factory=fake_backend);ref=project.resolve(project.data['output_folder'])/'source.json';ref.parent.mkdir(parents=True,exist_ok=True);ref.write_text('private reference fixture',encoding='utf-8')
    project.data['rag']['documents']=[{'path':str(ref),'enabled':False}]
    store=Store(project.state)
    try:
        with pytest.raises(ValueError):export_files(project,store.rows())
        assert ref.read_text(encoding='utf-8')=='private reference fixture'
    finally:store.close()

def test_save_as_does_not_overwrite_foreign_project(project,tmp_path):
    other=Project.new(tmp_path/'another-project.json');other.save();before=other.path.read_bytes()
    with pytest.raises(ValueError):project.save_as(other.path)
    assert other.path.read_bytes()==before

def test_cyclic_yaml_is_rejected_before_recursing():
    import yaml
    cyclic=yaml.safe_load('root: &node [*node]')
    with pytest.raises(ValueError,match='[Cc]yclic'):list(leaves(cyclic))

def test_alias_expansion_has_a_node_budget(monkeypatch):
    from app.core import input_policy
    monkeypatch.setattr(input_policy,'MAX_STRUCTURE_NODES',40)
    repeated=['text'];payload={'rows':[repeated]*100}
    with pytest.raises(ValueError,match='node limit'):list(leaves(payload))

def test_xml_dtd_is_not_supported(project):
    (project.root/'source.xml').write_text('<!DOCTYPE root [<!ENTITY x "expanded">]><root>&x;</root>',encoding='utf-8')
    project.data.update(inputs=['source.xml'],format='XML')
    with pytest.raises(ValueError,match='DTD|DOCTYPE'):adapter_for(project).extract(project)

def test_source_size_limit_precedes_parsing(project,monkeypatch):
    from app.core import input_policy
    monkeypatch.setattr(input_policy,'MAX_TEXT_BYTES',16)
    with pytest.raises(ValueError,match='size limit'):adapter_for(project).extract(project)

def test_configured_credentials_never_reach_success_response_audit(monkeypatch):
    synthetic='AUDIT_TEST_CREDENTIAL_NOT_A_REAL_KEY';monkeypatch.setenv('DOSCOI_AUDIT_TEST_KEY',synthetic)
    transport=Transport('http://127.0.0.1:12345',api_key_env='DOSCOI_AUDIT_TEST_KEY')
    response=io.BytesIO(json.dumps({'echo':synthetic}).encode());transport.opener.open=Mock(return_value=response)
    records=[];transport.observer=lambda kind,value:records.append((kind,value))
    with pytest.raises(RuntimeError,match='credential'):transport.call('/models')
    assert synthetic not in json.dumps(records)

def test_local_runtime_profile_rejects_credential_arguments():
    config=runtime_defaults();config['extra_args']=['--api-key','AUDIT_TEST_NOT_A_REAL_KEY']
    with pytest.raises(ValueError,match='credential'):export_profile(config,'local',False)

def test_rag_rebuild_cannot_overwrite_another_project_index(project,tmp_path):
    from app.rag.knowledge import KnowledgeBase
    other=Project.new(tmp_path/'owner-project.json');ref=tmp_path/'reference.md';ref.write_text('Original reference content',encoding='utf-8')
    other.data['inputs']=['source.json']
    from app.core.pipeline import prepare
    prepare(other)
    other.data['rag'].update(enabled=True,documents=[{'path':str(ref)}]);KnowledgeBase(other).rebuild()
    original=(other.state/'knowledge.json').read_bytes();db_before=(other.state/'studio.sqlite3').read_bytes()
    project.data['state_folder']=str(other.state);project.data['rag'].update(enabled=True,documents=[{'path':str(ref)}])
    with pytest.raises(ValueError,match='another project'):KnowledgeBase(project).rebuild()
    assert (other.state/'knowledge.json').read_bytes()==original and (other.state/'studio.sqlite3').read_bytes()==db_before

def test_runtime_remote_argument_aliases_and_controls_are_rejected(tmp_path):
    import sys
    from app.runtimes.specs import LlamaCpp,validate
    model=tmp_path/'fixture.gguf';model.write_bytes(b'not-a-model')
    config={**runtime_defaults(),'mode':'studio_managed','executable':sys._base_executable,'model_file':str(model),'alias':'fixture'}
    flags=['--model','--host','--port','--alias','--ctx-size','--gpu-layers','--parallel','--batch-size','--flash-attn','--jinja','--prefill-assistant','--hf-repo-draft','-H']
    inspection={'options':flags,'option_groups':[['-H','--host']]}
    for args in [['--hf-repo-draft','repo/model'],['-H','0.0.0.0'],['https://example.invalid/model.gguf']]:
        with pytest.raises(ValueError):LlamaCpp().command({**config,'extra_args':args},inspection)
    with pytest.raises(ValueError):validate({**config,'alias':'fixture\n--host 0.0.0.0'})

def test_missing_registered_backend_is_not_silently_replaced(project):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication,QLabel
    from app.gui.main import Window
    project.data['engine']['backend']='Fixture extension not installed';project.data['engine']['model']='fixture-id'
    app=QApplication.instance() or QApplication([]);window=Window(project)
    try:
        assert window.collect().data['engine']['backend']=='Fixture extension not installed'
        assert window.runtime_panel.summary.textFormat()==Qt.PlainText
        assert window.model_fields['engine.'].status.textFormat()==Qt.PlainText
        assert all(label.textFormat()==Qt.PlainText for label in window.findChildren(QLabel))
    finally:
        window.close();app.processEvents()


@pytest.mark.skipif(os.name!='nt',reason='Windows junction semantics')
def test_folder_scan_skips_windows_junction(project,tmp_path):
    import subprocess
    from app.adapters.files import source_files
    inside=tmp_path/'input';outside=tmp_path/'outside';inside.mkdir();outside.mkdir()
    (inside/'public.txt').write_text('Original demo',encoding='utf-8')
    (outside/'private.txt').write_text('Synthetic outside fixture',encoding='utf-8')
    link=inside/'junction'
    # Every path is a pytest-owned temporary directory; cmd mklink only creates.
    result=subprocess.run(['cmd.exe','/d','/c','mklink','/J',str(link),str(outside)],capture_output=True)
    assert result.returncode==0,result.stderr.decode(errors='replace')
    try:
        project.data.update(inputs=[],input_folder=str(inside),format='TXT')
        assert source_files(project)==[(inside/'public.txt').resolve()]
    finally:os.rmdir(link)  # removes junction only, never its target


def test_desktop_error_does_not_include_private_exception_text(tmp_path,monkeypatch):
    from app import desktop
    import app.gui.main
    def fail(*args,**kwargs):raise ValueError('SYNTHETIC_PRIVATE_MESSAGE')
    monkeypatch.setattr(app.gui.main,'main',fail)
    ready=tmp_path/'ready.json';error=tmp_path/'error.json'
    assert desktop.main(['--ready-file',str(ready),'--error-file',str(error),'--nonce','test'])==1
    assert not ready.exists() and 'SYNTHETIC_PRIVATE_MESSAGE' not in error.read_text()
    assert json.loads(error.read_text())['type']=='ValueError'


def test_rag_index_cli_and_gui_use_single_owner_lock(project,monkeypatch):
    from app.cli import main
    from app.gui.main import Window
    from PySide6.QtWidgets import QApplication
    (project.root/'reference.txt').write_text('Original fixture reference',encoding='utf-8')
    project.data['rag'].update(enabled=True,documents=[{'path':'reference.txt'}]);project.save()
    assert main(['--project',str(project.path),'index'])==0
    app=QApplication.instance() or QApplication([]);window=Window(project)
    try:
        monkeypatch.setattr(window,'ensure_project',lambda:project)
        executed=[]
        monkeypatch.setattr(window,'start_job',lambda task:executed.append(task(lambda event:None)))
        window.rebuild_index()
        assert executed[0]['chunks']>0
    finally:window.close();app.processEvents()
