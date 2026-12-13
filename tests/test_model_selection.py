"""0.1.6 read-only model discovery and Qt selection/persistence contracts."""
import copy,json,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from unittest.mock import Mock
import pytest
from PySide6.QtCore import QTimer,Qt
from PySide6.QtWidgets import QApplication,QComboBox
from app.backends.catalog import fetch_models
from app.core.config import Project
from app.core.profiles import export_profile
from app.gui.main import Window

def pump(app,predicate,timeout=6):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        app.processEvents()
        if predicate():return
        time.sleep(.01)
    raise AssertionError('Qt operation deadline')

@pytest.fixture
def wire():
    calls=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            calls.append(('GET',self.path));code=200
            if self.path=='/api/tags':body={'models':[{'name':'qwen3:8b'},{'name':'arbitrary-model:latest'}]}
            elif self.path=='/api/ps':body={'models':[{'name':'qwen3:8b'}]}
            elif self.path=='/v1/models':body={'data':[{'id':'server-alias-A'},{'id':'server-alias-B'}]}
            else:code=404;body={'error':'model listing unsupported'}
            data=json.dumps(body).encode();self.send_response(code);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        def do_POST(self):calls.append(('POST',self.path));self.send_error(405)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    yield 'http://127.0.0.1:'+str(server.server_port),calls
    server.shutdown();server.server_close();thread.join(timeout=3)

@pytest.fixture
def window(project):
    project.data['engine'].update(backend='Ollama',endpoint='http://127.0.0.1:11434',model='saved-qwen:8b')
    project.data['reviewer']['engine'].update(backend='Ollama',endpoint='http://127.0.0.1:11434',model='independent-reviewer:8b')
    app=QApplication.instance() or QApplication([]);w=Window(project)
    for panel in w.runtime_panels:panel.timer.stop()
    yield app,w
    for field in w.model_fields.values():field.timer.stop()
    w.close();pump(app,lambda:w._runtime_exit_confirmed)

def switch(w,prefix,backend):
    combo=w.bindings[prefix+'backend'][0];combo.setCurrentText(backend);combo.activated.emit(combo.currentIndex())

def test_ollama_catalog_is_read_only_and_distinguishes_loaded(project,wire):
    endpoint,calls=wire;e=copy.deepcopy(project.data['engine']);e.update(backend='Ollama',endpoint=endpoint)
    result=fetch_models(e,project.data['permissions'])
    assert result['models']==[{'id':'qwen3:8b','state':'loaded'},{'id':'arbitrary-model:latest','state':'installed'}]
    assert calls==[('GET','/api/tags'),('GET','/api/ps')]

@pytest.mark.parametrize('backend',['Strata','OpenAI compatible','llama.cpp','Custom endpoint'])
def test_existing_compatible_backend_model_api(project,wire,backend):
    endpoint,calls=wire;e=copy.deepcopy(project.data['engine']);e.update(backend=backend,endpoint=endpoint+'/v1')
    result=fetch_models(e,project.data['permissions'])
    assert [r['id'] for r in result['models']]==['server-alias-A','server-alias-B']
    assert all(r['state']=='advertised' for r in result['models']) and calls==[('GET','/v1/models')]

def test_native_configured_alias_survives_offline_listing(project,monkeypatch):
    e=copy.deepcopy(project.data['engine']);e.update(backend='PLaMo Dedicated Backend',model='user-native-alias');e['runtime']['alias']='another-configured-alias'
    class Offline:
        def models(self):raise ConnectionError('native server offline')
    monkeypatch.setattr('app.backends.catalog.translation_backend',lambda *a:Offline())
    result=fetch_models(e,project.data['permissions'])
    assert result['models']==[{'id':'user-native-alias','state':'configured'},{'id':'another-configured-alias','state':'configured'}]
    assert 'offline' in result['warning'] and not result['loaded_observed']

def test_installed_models_remain_usable_when_loaded_status_is_unavailable(project,monkeypatch):
    e=copy.deepcopy(project.data['engine']);e['backend']='Ollama'
    class Backend:
        http=Mock()
        def models(self):return ['installed-only:8b']
    Backend.http.call.side_effect=RuntimeError('loaded status unavailable')
    monkeypatch.setattr('app.backends.catalog.translation_backend',lambda *a:Backend())
    result=fetch_models(e,project.data['permissions'])
    assert result['models']==[{'id':'installed-only:8b','state':'installed_unknown'}]
    assert not result['loaded_observed'] and result['warning']

def test_external_permissions_checked_before_backend_api(project,monkeypatch):
    e=copy.deepcopy(project.data['engine']);e.update(endpoint='https://example.test/v1',backend='OpenAI compatible')
    factory=Mock();monkeypatch.setattr('app.backends.catalog.translation_backend',factory)
    with pytest.raises(PermissionError):fetch_models(e,{'external_enabled':False,'paid_enabled':False})
    with pytest.raises(PermissionError):fetch_models(e,{'external_enabled':True,'paid_enabled':False})
    factory.assert_not_called()

def test_dropdown_qwen_selection_does_not_change_runtime_or_other_stages(window,wire):
    app,w=window;endpoint,calls=wire;w.bindings['engine.endpoint'][0].setText(endpoint)
    before=w.collect().data;field=w.model_fields['engine.'];field.refresh();pump(app,lambda:not field.jobs)
    combo=w.bindings['engine.model'][0]
    assert isinstance(combo,QComboBox) and combo.isEditable() and combo.text()=='saved-qwen:8b'
    combo.setCurrentIndex(combo.findText('qwen3:8b'));after=w.collect().data
    assert after['engine']['model']=='qwen3:8b' and combo.lineEdit().text()=='qwen3:8b'
    assert combo.itemData(combo.currentIndex())['state']=='loaded'
    for key in ['rag','terminology','validators','reviewer']:assert after[key]==before[key]
    assert after['engine']['runtime']==before['engine']['runtime'] and all(method=='GET' for method,_ in calls)
    assert 'qwen3:8b' in w.capability_info.toPlainText()

def test_backend_roundtrip_and_independent_reviewer_persist_after_reopen(window):
    app,w=window;primary=w.bindings['engine.model'][0];primary.setText('qwen-picked:8b')
    switch(w,'engine.','PLaMo Dedicated Backend');w.bindings['engine.model'][0].setText('native-custom-alias')
    assert not w.plamo_detect_button.isHidden() and not w.plamo_check_button.isHidden()
    switch(w,'engine.','Ollama');assert primary.text()=='qwen-picked:8b'
    assert w.plamo_detect_button.isHidden() and w.plamo_check_button.isHidden()
    switch(w,'reviewer.engine.','OpenAI compatible');w.bindings['reviewer.engine.model'][0].setText('custom-reviewer')
    switch(w,'reviewer.engine.','Ollama');assert w.bindings['reviewer.engine.model'][0].text()=='independent-reviewer:8b'
    assert primary.text()=='qwen-picked:8b'
    saved=w.collect();saved.save();reopened=Window(Project.load(saved.path))
    try:
        assert reopened.bindings['engine.model'][0].text()=='qwen-picked:8b'
        switch(reopened,'engine.','PLaMo Dedicated Backend');assert reopened.bindings['engine.model'][0].text()=='native-custom-alias'
        switch(reopened,'engine.','Ollama');assert reopened.bindings['engine.model'][0].text()=='qwen-picked:8b'
        switch(reopened,'reviewer.engine.','OpenAI compatible');assert reopened.bindings['reviewer.engine.model'][0].text()=='custom-reviewer'
    finally:reopened.close();pump(app,lambda:reopened._runtime_exit_confirmed)

def test_manual_id_survives_failed_list_and_previous_items_remain(window,monkeypatch):
    app,w=window;field=w.model_fields['engine.']
    monkeypatch.setattr('app.gui.model_selection.fetch_models',lambda *a:{'models':[{'id':'old-server-id','state':'installed'}]})
    field.refresh();pump(app,lambda:not field.jobs)
    def fail(*a):raise RuntimeError('HTTP 404 unsupported model list')
    monkeypatch.setattr('app.gui.model_selection.fetch_models',fail)
    field.combo.setText('user/arbitrary-model:custom');field.refresh();pump(app,lambda:not field.jobs)
    assert field.combo.text()=='user/arbitrary-model:custom' and field.combo.findText('old-server-id')>=0
    assert field.combo.isEnabled() and field.combo.isEditable() and 'HTTP 404' in field.status.text()
    assert field.rows[0]['state']=='cached'
    assert w.collect().data['engine']['model']=='user/arbitrary-model:custom'

def test_popup_state_labels_do_not_become_model_id(window,monkeypatch):
    from PySide6.QtWidgets import QStyleOptionViewItem
    app,w=window;field=w.model_fields['engine.']
    monkeypatch.setattr('app.gui.model_selection.fetch_models',lambda *a:{'models':[{'id':'provider-custom-id','state':'loaded'}]})
    field.refresh();pump(app,lambda:not field.jobs)
    w.show();w.nav.setCurrentRow(3);app.processEvents();field.timer.stop()
    field.choose_button.click();app.processEvents()
    assert field.combo.view().isVisible()
    option=QStyleOptionViewItem();field.combo.itemDelegate().initStyleOption(option,field.combo.model().index(0,0))
    assert 'ロード済み' in option.text
    field.combo.setCurrentIndex(0);field.combo.hidePopup()
    assert field.combo.text()=='provider-custom-id' and w.collect().data['engine']['model']=='provider-custom-id'

def test_typing_and_event_loop_remain_responsive_during_model_fetch(window,monkeypatch):
    app,w=window;field=w.model_fields['engine.'];release=threading.Event();started=threading.Event()
    def slow(*a):started.set();release.wait(3);return {'models':[{'id':'server-model','state':'advertised'}]}
    monkeypatch.setattr('app.gui.model_selection.fetch_models',slow)
    ticks=[];timer=QTimer();timer.timeout.connect(lambda:ticks.append(1));timer.start(10)
    try:
        field.refresh();pump(app,lambda:started.is_set() and len(ticks)>=3)
        w.bindings['engine.input_cost_per_million'][0].setText('editing an unrelated field')
        field.combo.setText('typed-during-query');release.set();pump(app,lambda:not field.jobs)
        assert len(ticks)>=3 and field.combo.text()=='typed-during-query'
        assert field.combo.findText('server-model')>=0 and field.refresh_button.isEnabled()
    finally:release.set();timer.stop();w.bindings['engine.input_cost_per_million'][0].setText('')

def test_stale_endpoint_result_is_not_applied(window,monkeypatch):
    app,w=window;field=w.model_fields['engine.'];release=threading.Event();started=threading.Event()
    def fetch(engine,*a):
        if engine['endpoint'].endswith(':11434'):started.set();release.wait(3);name='old-endpoint-model'
        else:name='new-endpoint-model'
        return {'models':[{'id':name,'state':'advertised'}]}
    monkeypatch.setattr('app.gui.model_selection.fetch_models',fetch)
    try:
        field.refresh();pump(app,started.is_set)
        w.bindings['engine.endpoint'][0].setText('http://127.0.0.1:11435');field.refresh()
        pump(app,lambda:field.combo.findText('new-endpoint-model')>=0);release.set();pump(app,lambda:not field.jobs)
        assert field.combo.findText('old-endpoint-model')==-1
    finally:release.set()

def test_reviewer_uses_its_own_permission_and_selection(window,monkeypatch):
    app,w=window;w.bindings['permissions.external_enabled'][0].setChecked(True);w.bindings['permissions.paid_enabled'][0].setChecked(True)
    w.bindings['reviewer.engine.endpoint'][0].setText('https://example.test/v1')
    factory=Mock();monkeypatch.setattr('app.backends.catalog.translation_backend',factory)
    field=w.model_fields['reviewer.engine.'];field.refresh();pump(app,lambda:not field.jobs)
    factory.assert_not_called();assert field.combo.text()=='independent-reviewer:8b'
    assert 'PermissionError' in field.status.text() and w.bindings['engine.model'][0].text()=='saved-qwen:8b'

def test_friendly_runtime_modes_keep_stable_config_and_retranslate(window):
    app,w=window;mode=w.bindings['engine.runtime.mode'][0];mode.setCurrentText('studio_managed')
    assert mode.currentText()=='studio_managed' and 'Studioで' in QComboBox.currentText(mode)
    before=w.collect().data['engine']['runtime'];w.change_language(1)
    assert QComboBox.currentText(mode)=='Studio managed server' and w.collect().data['engine']['runtime']==before
    reviewer=w.bindings['reviewer.engine.runtime.mode'][0];reviewer.setCurrentText('backend_managed')
    assert QComboBox.currentText(reviewer)=='Backend managed model' and w.collect().data['reviewer']['engine']['runtime']['mode']=='backend_managed'
    w.change_language(0);assert 'Backend側' in QComboBox.currentText(reviewer)

def test_ui_history_does_not_invalidate_generation_or_leak_through_profile(window):
    app,w=window;before=w.project.fingerprint();w.reviewer_engine_connections['Custom endpoint']={'backend':'Custom endpoint','model':'private-cached-reviewer','endpoint':'http://127.0.0.1:34567'}
    after=w.collect();assert after.fingerprint()==before
    assert 'private-cached-reviewer' not in json.dumps(export_profile(after,'public',True))

def test_closing_during_fetch_waits_without_destroying_worker(window,monkeypatch):
    app,w=window;release=threading.Event();started=threading.Event()
    def fetch(*a):started.set();release.wait(3);return {'models':[]}
    monkeypatch.setattr('app.gui.model_selection.fetch_models',fetch)
    try:
        field=w.model_fields['engine.'];field.refresh();pump(app,started.is_set)
        w.close();assert not w._runtime_exit_confirmed
        release.set();pump(app,lambda:w._runtime_exit_confirmed)
        assert not field.jobs
    finally:release.set()
