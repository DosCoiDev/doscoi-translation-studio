"""0.1.5: real CPU child lifecycle + explicit fault injection (no GPU models)."""
import copy,json,socket,sys,threading,time,uuid
from pathlib import Path
from unittest.mock import patch
import psutil,pytest
from app.runtimes.specs import defaults,validate,DRIVERS,LlamaCpp,export_profile,import_profile
from app.runtimes.connection import bind,model_operation
from app.runtimes.manager import RuntimeManager,OwnershipError,BusyError,usage_lease,memory_warning
from app.runtimes.preflight import engine_check,PreflightError
from app.core.pipeline import run
from app.storage.database import Store

class FixtureDriver:
    test_only=True
    def command(self,cfg):
        validate(cfg)
        return [sys._base_executable,'-u',str(Path(__file__).with_name('runtime_server_fixture.py')),'--port',str(cfg['port']),'--alias',cfg['alias'],'--scenario',cfg.get('scenario','ready')]

@pytest.fixture
def runtime(tmp_path,monkeypatch,project):
    monkeypatch.setitem(DRIVERS,'fixture',FixtureDriver())
    model=tmp_path/'dummy.gguf';model.write_bytes(b'fixture-only')
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    cfg={**defaults(),'mode':'studio_managed','kind':'fixture','executable':sys._base_executable,'model_file':str(model),'alias':'fixture-model','port':port,'context_size':16384,'startup_timeout':2,'stop_timeout':2}
    engine=copy.deepcopy(project.data['engine']);engine['backend']='OpenAI Compatible';engine=bind(engine,cfg)
    manager=RuntimeManager(tmp_path.parent/('r'+uuid.uuid4().hex[:8]))
    yield manager,cfg,engine
    for process in manager.processes.values():
        if process.poll() is None:process.terminate();process.wait(timeout=5)

@pytest.mark.parametrize('field',['executable','model_file'])
def test_missing_file(runtime,field):
    m,c,e=runtime;c[field]+='.missing'
    with pytest.raises(ValueError,match='File not found'):m.start(c,e)
    assert not m.processes

def test_literal_arguments_and_unsupported_options(runtime):
    m,c,e=runtime
    info={'options':['--model','--host','--port','--alias','--ctx-size','--gpu-layers','--parallel','--batch-size','--flash-attn','--jinja','--prefill-assistant','--custom']}
    c['extra_args']=['--custom','a space; & $(literal)']
    assert LlamaCpp().command(c,info)[-1]=='a space; & $(literal)'
    for value in ['--unknown','--host=0.0.0.0','--model-url=http://remote','--api-key=secret']:
        c['extra_args']=[value]
        with pytest.raises(ValueError):LlamaCpp().command(c,info)
    with pytest.raises(ValueError,match='document option'):LlamaCpp().command({**c,'extra_args':[]},{'options':[]})

def test_port_conflict_never_kills_listener(runtime):
    m,c,e=runtime
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',c['port']));listener.listen()
        with pytest.raises(RuntimeError,match='occupied'):m.start(c,e)
        assert listener.getsockname()[1]==c['port'] and not m.processes

@pytest.mark.parametrize('scenario',['timeout','load-failure','crash','wrong-model'])
def test_start_failure_logs_and_cleanup(runtime,scenario):
    m,c,e=runtime;c.update(scenario=scenario,startup_timeout=.7 if scenario in {'timeout','crash'} else 4)
    with pytest.raises((RuntimeError,TimeoutError)):m.start(c,e)
    record=m.records()[m.key(c)]
    assert record['state']=='ERROR' and record['last_error']
    if scenario=='load-failure':assert 'loading' in record['last_error']
    if scenario=='wrong-model':assert 'model ID' in record['last_error']
    assert m.processes[m.key(c)].poll() is not None
    assert 'fixture startup' in m.logs(m.key(c))

def test_start_cancel(runtime):
    m,c,e=runtime;c['scenario']='timeout';cancel=threading.Event();cancel.set()
    with pytest.raises(InterruptedError):m.start(c,e,cancel=cancel)
    assert m.records()[m.key(c)]['state']=='CANCELLED'
    assert m.processes[m.key(c)].poll() is not None

def test_start_stop_and_recover_after_app_exit(runtime):
    m,c,e=runtime;result=m.start(c,e);ident=result['runtime']['id']
    assert result['connection']['verified']
    recovered=RuntimeManager(m.root)
    assert recovered.session!=m.session and recovered.identity(recovered.records()[ident])
    assert recovered.status(c,e)['readiness']=='READY'
    recovered.stop(ident,confirmed=True)
    assert recovered.records()[ident]['state']=='STOPPED'

def test_abnormal_exit_detected(runtime):
    m,c,e=runtime;m.start(c,e);child=m.processes[m.key(c)];child.terminate();child.wait(timeout=3)
    state=m.status(c,e)
    assert state['server_state']=='ERROR' and not state['usable'] and state['owner']=='UNKNOWN_OR_EXITED'

def test_busy_translation_and_shared_reviewer_refuse_stop(runtime):
    m,c,e=runtime;m.start(c,e);ident=m.key(c)
    with usage_lease([e,{**e,'model':'reviewer'}],root=m.root):
        with pytest.raises(BusyError):m.stop(ident,confirmed=True)
        assert m.identity(m.records()[ident])
    m.stop(ident,confirmed=True)

def test_external_and_pid_reuse_refuse_signal(runtime):
    m,c,e=runtime
    with pytest.raises(OwnershipError):m.stop('external',confirmed=True)
    m.start(c,e);ident=m.key(c);original=m.records()[ident]
    for field,value in [('create_time',0),('owner_token','forged'),('command_hash','forged'),('process_exe','wrong')]:
        forged={**original,field:value};m._save_record(ident,forged)
        with patch.object(psutil.Process,'terminate') as signal:
            with pytest.raises(OwnershipError):m.stop(ident,confirmed=True)
            signal.assert_not_called()
    m._save_record(ident,original);m.stop(ident,confirmed=True)

def test_stop_fault_restores_error_and_retry(runtime):
    m,c,e=runtime;m.start(c,e);ident=m.key(c)
    with patch.object(psutil.Process,'terminate',side_effect=psutil.AccessDenied()):
        with pytest.raises(psutil.AccessDenied):m.stop(ident,confirmed=True)
    assert m.records()[ident]['state']=='ERROR' and 'Stop failed' in m.records()[ident]['last_error']
    assert m.identity(m.records()[ident]);m.stop(ident,confirmed=True)

@pytest.mark.parametrize('field,value',[('endpoint','http://127.0.0.1:1/v1'),('model','wrong')])
def test_endpoint_model_mismatch(runtime,field,value):
    m,c,e=runtime;m.start(c,e);bad={**e,field:value}
    with pytest.raises(ValueError,match='match'):engine_check(bad,{},m)
    assert not m.status(c,bad)['usable']

def test_vram_warning_is_estimate_and_no_changes(runtime):
    m,c,e=runtime;original=copy.deepcopy(c)
    assert 'not a precise' in memory_warning(c,{'gpu':{'free_mib':0}})
    assert memory_warning(c,{'gpu':None})=='' and c==original

def test_runtime_profile_private_local_and_shareable(runtime):
    m,c,e=runtime;c['extra_args']=['--custom','local path'];c['chat_template']='private/template'
    assert import_profile(export_profile(c,'local',False))==c
    public=export_profile(c,'public',True);p=import_profile(public)
    assert p['executable']==p['model_file']==p['chat_template']=='' and not p['extra_args']
    assert 'api_key' not in json.dumps(public)
    with pytest.raises(ValueError):import_profile({**public,'runtime':{'password':'no'}})

def test_preflight_preserves_existing_translation_and_retry(project,fake_backend,monkeypatch):
    run(project,backend_factory=fake_backend)
    store=Store(project.state);row=store.rows()[0];store.update(row['id'],state='APPROVED',approval_state='APPROVED');store.close()
    path=project.state/'studio.sqlite3';before=path.read_bytes();calls=[]
    def unavailable(*args,**kwargs):calls.append('probe');raise ConnectionError('server is offline')
    monkeypatch.setattr('app.runtimes.preflight.probe',unavailable)
    with pytest.raises(PreflightError) as failure:run(project)
    assert path.read_bytes()==before and calls==['probe']
    assert failure.value.report['individual_translation_requests']==0
    assert Path(failure.value.report['audit_path']).is_file()
    monkeypatch.setattr('app.runtimes.preflight.probe',lambda *a,**k:{'usable':True,'verified':True})
    assert run(project,backend_factory=fake_backend)['passed']==1
    store=Store(project.state);assert store.rows()[0]['state']=='APPROVED' and store.rows()[0]['approval_state']=='APPROVED';store.close()

def test_model_management_explicit_local_only(project):
    e=project.data['engine']
    with pytest.raises(ValueError,match='Backend Managed'):model_operation(e,'unload',True)
    e['runtime']['mode']='backend_managed'
    e['backend']='Ollama'
    with pytest.raises(PermissionError):model_operation(e,'unload')
    e['endpoint']='https://example.test'
    with pytest.raises(ValueError,match='local Ollama'):model_operation(e,'unload',True)

def pump(app,predicate,timeout=10):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        app.processEvents()
        if predicate():return
        time.sleep(.01)
    raise AssertionError('Qt operation deadline')

def test_gui_preview_start_ready_stop(runtime,project,monkeypatch):
    from PySide6.QtWidgets import QApplication,QMessageBox,QGroupBox
    from app.gui.main import Window
    m,c,e=runtime
    app=QApplication.instance() or QApplication([]);project.data['engine']=e
    window=Window(project);window.runtime_manager=m
    for panel in window.runtime_panels:panel.manager=m;panel.timer.stop()
    panel=window.runtime_panel;errors=[]
    window.error=lambda msg:errors.append(msg)
    monkeypatch.setattr(QMessageBox,'question',lambda *a,**k:QMessageBox.Yes)
    for group in panel.findChildren(QGroupBox):
        if group.isCheckable():group.setChecked(True)
    # Registered fixture driver is test-only, so it is not offered as a normal GUI runtime kind.
    original=panel.engine
    panel.engine=lambda:(original()[0],{**original()[1],'runtime':c})
    panel.start()
    pump(app,lambda:m.key(c) in m.records() and m.records()[m.key(c)]['state']=='RUNNING' and not window.job.isRunning())
    pump(app,lambda:panel.selected_id()==m.key(c))
    assert panel.command_view.toPlainText() and not errors
    panel.stop();pump(app,lambda:not window.job.isRunning())
    assert m.records()[m.key(c)]['state']=='STOPPED' and not errors
    window.close();app.processEvents()

def test_gui_external_cloud_actions_disabled_initially(project):
    from PySide6.QtWidgets import QApplication
    from app.gui.main import Window
    project.data['engine'].update(backend='OpenAI Compatible',endpoint='https://example.test/v1')
    app=QApplication.instance() or QApplication([]);window=Window(project);panel=window.runtime_panel
    for p in window.runtime_panels:p.timer.stop()
    assert not panel.buttons['Start server'].isEnabled()
    assert not panel.buttons['Load model'].isEnabled() and not panel.buttons['Unload model'].isEnabled()
    assert not panel.buttons['Stop Studio process'].isEnabled()
    window.close();app.processEvents()

def test_gui_missing_detection_does_not_claim_files_ready(project,monkeypatch):
    from PySide6.QtWidgets import QApplication
    from app.gui.main import Window
    project.data['ui_language']='en'
    app=QApplication.instance() or QApplication([]);window=Window(project)
    for panel in window.runtime_panels:panel.timer.stop()
    monkeypatch.setattr('app.backends.plamo.detect',lambda:{'detected':False})
    window.detect_plamo()
    assert 'not detected' in window.connection_status.text()
    window.runtime_panel.detect()
    assert 'not detected' in window.runtime_panel.summary.text()
    assert not window.runtime_manager.records()
    window.show();app.processEvents()
    assert not window.inspector.isVisible() and not window.overview_info.isVisible()
    window.close();app.processEvents()

@pytest.mark.parametrize('policy',['stop','keep'])
def test_gui_exit_policy_owned_only(runtime,project,policy):
    from PySide6.QtWidgets import QApplication
    from app.gui.main import Window
    m,c,e=runtime;c['exit_policy']=policy;m.start(c,e);ident=m.key(c)
    app=QApplication.instance() or QApplication([]);window=Window(project);window.runtime_manager=m
    for panel in window.runtime_panels:panel.manager=m;panel.timer.stop()
    window.close()
    if policy=='stop':
        pump(app,lambda:window._runtime_exit_confirmed)
        assert not m.identity(m.records()[ident])
    else:
        assert m.identity(m.records()[ident]);RuntimeManager(m.root).stop(ident,confirmed=True)
    app.processEvents()

def test_runtime_observations_remain_readable_during_model_operation(runtime):
    from app.vendor.brigand.local_runtime import StateLock
    m,c,e=runtime
    with StateLock(m.root):assert m.records()=={}

def test_os_launch_failure_has_record_and_log(runtime):
    m,c,e=runtime
    with patch('app.runtimes.manager.subprocess.Popen',side_effect=OSError('invalid executable')):
        with pytest.raises(OSError):m.start(c,e)
    assert m.records()[m.key(c)]['state']=='ERROR'
    assert 'invalid executable' in m.logs(m.key(c)) and not m.processes

@pytest.fixture
def ollama_wire(project):
    from http.server import BaseHTTPRequestHandler,HTTPServer
    calls=[];loaded=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def answer(self,body):
            data=json.dumps(body).encode();self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        def do_GET(self):
            calls.append(('GET',self.path,None))
            self.answer({'models':[{'name':'installed:8b'}] if self.path=='/api/tags' else [{'name':name} for name in loaded]})
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));calls.append(('POST',self.path,body))
            if body['keep_alive']==0:loaded.clear()
            else:loaded.append(body['model'])
            self.answer({'done':True})
    server=HTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    e=copy.deepcopy(project.data['engine']);e.update(backend='Ollama',model='installed:8b',endpoint='http://127.0.0.1:'+str(server.server_port));e['runtime']['mode']='backend_managed'
    yield e,calls,loaded
    server.shutdown();server.server_close();thread.join(timeout=3)

def test_ollama_official_load_unload_wire_and_confirmation(ollama_wire):
    e,calls,loaded=ollama_wire;m=RuntimeManager()
    with pytest.raises(PermissionError):m.model_operation(e,'load')
    assert not calls
    assert m.model_operation(e,'load',True)['state']['model_state']=='LOADED'
    with usage_lease([e]):
        with pytest.raises(BusyError):m.model_operation(e,'unload',True)
    assert loaded==['installed:8b']
    assert m.model_operation(e,'unload',True)['server_stopped'] is False
    posts=[r for r in calls if r[0]=='POST']
    assert [r[1] for r in posts]==['/api/generate','/api/generate']
    assert posts[0][2]=={'model':'installed:8b','prompt':'','stream':False,'keep_alive':'10m','options':{'num_ctx':e['context_length']}}
    assert posts[1][2]['keep_alive']==0
    assert not loaded and not m.records()

def test_ollama_missing_model_never_downloads(ollama_wire):
    e,calls,loaded=ollama_wire;e['model']='not-installed:8b'
    with pytest.raises(ValueError,match='not installed'):model_operation(e,'load',True)
    assert all(c[0]=='GET' for c in calls)

def test_failed_items_retry_after_connection_restored(project,fake_backend,monkeypatch):
    class Broken(fake_backend):
        def complete(self,*args):raise ConnectionError('in-flight failure')
    assert run(project,backend_factory=Broken)['failed']==1
    before=(project.state/'studio.sqlite3').read_bytes()
    monkeypatch.setattr('app.runtimes.preflight.probe',lambda *a,**k:{'usable':False,'error':'offline'})
    with pytest.raises(PreflightError):run(project,retry_failed=True)
    assert (project.state/'studio.sqlite3').read_bytes()==before
    assert run(project,retry_failed=True,backend_factory=fake_backend)['passed']==1

def test_reviewer_preflight_failure_before_primary_requests(project,monkeypatch):
    from app.runtimes.preflight import check
    project.data['reviewer'].update(backend='Local LLM',mode='all',engine={**project.data['engine'],'model':'reviewer'})
    def probe(engine,*args):
        if engine['model']=='reviewer':raise ConnectionError('reviewer offline')
        return {'usable':True,'verified':True}
    monkeypatch.setattr('app.runtimes.preflight.probe',probe)
    with pytest.raises(PreflightError) as failure:check(project)
    assert failure.value.report['individual_translation_requests']==0
    assert any(c['name']=='Reviewer runtime' and c['status']=='FAIL' for c in failure.value.report['checks'])
    assert not (project.state/'studio.sqlite3').exists()

def test_gui_runtime_profile_save_restore(runtime,project,tmp_path,monkeypatch):
    from PySide6.QtWidgets import QApplication,QFileDialog,QMessageBox
    from app.gui.main import Window
    m,c,e=runtime;app=QApplication.instance() or QApplication([]);window=Window(project)
    for p in window.runtime_panels:p.timer.stop()
    panel=window.runtime_panel;c['kind']='llama.cpp';panel.set_config(c)
    path=tmp_path/'runtime-profile.json'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a,**k:(str(path),''))
    monkeypatch.setattr(QMessageBox,'question',lambda *a,**k:QMessageBox.No)
    panel.save_profile();panel.set_config(defaults())
    monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *a,**k:(str(path),''))
    panel.load_profile()
    assert panel.config()==c
    window.close();app.processEvents()

def test_twelve_units_offline_make_zero_generation_requests(project,monkeypatch):
    from app.core.config import write_json
    from app.core.pipeline import prepare
    from app.backends.http import TranslationBackend
    write_json(project.root/'source.json',[f'Check relay terminal {n}.' for n in range(12)])
    assert prepare(project)['total']==12
    store=Store(project.state)
    for row in store.rows():store.update(row['id'],state='FAILED',reason='Preserved previous in-flight failure')
    row=store.rows()[0];store.update(row['id'],translation='端末0を確認する。',local_translation='端末0を確認する。',state='APPROVED',approval_state='APPROVED');store.close()
    before=(project.state/'studio.sqlite3').read_bytes()
    def offline(*a,**k):raise ConnectionError('server is offline')
    monkeypatch.setattr('app.runtimes.preflight.probe',offline)
    with patch.object(TranslationBackend,'complete') as complete:
        with pytest.raises(PreflightError) as failure:run(project,retry_failed=True)
        complete.assert_not_called()
    assert (project.state/'studio.sqlite3').read_bytes()==before
    assert failure.value.report['individual_translation_requests']==0

@pytest.mark.parametrize('allowed',[True,False])
def test_external_model_listing_unavailable_stays_unverified(project,monkeypatch,allowed):
    from app.runtimes.connection import probe
    e=project.data['engine'];e['backend']='OpenAI compatible';e['runtime']['allow_unverified_models']=allowed
    class NoList:
        def models(self):raise RuntimeError('HTTP 404: no model listing')
    monkeypatch.setattr('app.runtimes.connection.translation_backend',lambda *a:NoList())
    result=probe(e)
    assert result['usable'] is allowed and not result['verified']
    assert result['model_state']=='UNKNOWN' and result['warning']
