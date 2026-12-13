"""Runtime UI only; lifecycle and ownership live outside the translation core."""
import copy,json,os,shutil,subprocess,threading
from pathlib import Path
from PySide6.QtCore import QTimer,Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QGroupBox,QFormLayout,QPushButton,QComboBox,QPlainTextEdit,QFileDialog,QMessageBox,QApplication
from app.runtimes.manager import RuntimeManager,resources,memory_warning
from app.runtimes.specs import defaults,DRIVERS,export_profile,import_profile,file_hash
from app.runtimes.connection import bind,protocol
from app.backends.http import is_local
from app.backends.registry import specification
from app.core.config import write_json
from app.core.destinations import guard_artifact

def details_group(window,layout,title):
    group=QGroupBox(window.tr(title));group.setCheckable(True);group.setChecked(False)
    window.localized_titles.append((group,title))
    outer=QVBoxLayout(group);content=QWidget();inner=QVBoxLayout(content);outer.addWidget(content);content.setVisible(False)
    group.toggled.connect(content.setVisible)
    if hasattr(layout,'addRow'):layout.addRow(group)
    else:layout.addWidget(group)
    return inner

class RuntimePanel(QWidget):
    def __init__(self,window,prefix):
        super().__init__();self.window=window;self.prefix=prefix;self.manager=window.runtime_manager;self.probe_job=None;self.operation='';self.last_error='';self.current_status={};self._closing=False
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        form=window.group(layout,'Runtime Management')
        window.field(form,'Management mode',prefix+'runtime.mode','named_choice',[('external','External runtime (connect only)'),('studio_managed','Studio managed server'),('backend_managed','Backend managed model')])
        window.field(form,'Runtime kind',prefix+'runtime.kind','named_choice',[('llama.cpp','llama.cpp server'),('ollama','Ollama server'),('external','External / registered runtime')]+[(k,k) for k,v in DRIVERS.items() if k!='llama.cpp' and not getattr(v,'test_only',False)])
        self.summary=QLabel(window.tr('Runtime not checked'));self.summary.setWordWrap(True);form.addRow(self.summary)
        self.summary.setTextFormat(Qt.PlainText)
        self.hardware=QLabel('GPU / VRAM / RAM: N/A');self.hardware.setWordWrap(True);form.addRow(self.hardware)
        row=QHBoxLayout();self.buttons={}
        actions=[('Detect runtime',self.detect),('Check connection',self.check_now),('Start server',self.start),('Stop Studio process',self.stop),('Restart Studio process',self.restart),('Cancel startup',self.cancel),('Load model',lambda:self.model('load')),('Unload model',lambda:self.model('unload'))]
        # Two rows keep ordinary actions visible on laptop displays.
        for n,(title,fn) in enumerate(actions):
            if n==4:layout.addLayout(row);row=QHBoxLayout()
            button=window.button(title,fn);row.addWidget(button);self.buttons[title]=button
        layout.addLayout(row)
        self.instances=QComboBox();self.instances.currentIndexChanged.connect(lambda *_:self.update_actions());layout.addWidget(window.label('Studio-owned runtime instances'));layout.addWidget(self.instances)
        advanced=details_group(window,layout,'Runtime settings / command / logs')
        form=window.group(advanced,'Runtime settings')
        for title,key in [('Runtime executable','executable'),('Runtime model file','model_file')]:
            field=window.field(form,title,prefix+'runtime.'+key)
            form.addRow(window.button('Browse '+key,lambda k=key,f=field:self.browse(k,f)))
        for title,key in [('Host','host'),('Model alias','alias'),('Chat template','chat_template')]:window.field(form,title,prefix+'runtime.'+key)
        for title,key,bounds in [('Port','port',(1,65535)),('Context size','context_size',(256,2000000)),('GPU layers','gpu_layers',(0,9999)),('Parallel slots','parallel',(1,64)),('Threads (0 = runtime default)','threads',(0,512)),('Runtime batch size','batch_size',(1,32768)),('Startup timeout','startup_timeout',(1,1800)),('Stop timeout','stop_timeout',(1,120))]:window.field(form,title,prefix+'runtime.'+key,'int',bounds=bounds)
        window.field(form,'Flash attention','flash_attention' if False else prefix+'runtime.flash_attention','choice',['on','off','auto'])
        window.field(form,'Use Jinja',prefix+'runtime.jinja','bool');window.field(form,'Prefill assistant',prefix+'runtime.prefill_assistant','bool')
        window.field(form,'Additional arguments (one literal argument per line)',prefix+'runtime.extra_args','args')
        window.field(form,'On Studio exit',prefix+'runtime.exit_policy','named_choice',[('ask','Ask when closing Studio'),('stop','Stop Studio-owned runtime on exit'),('keep','Keep runtime running after exit')])
        window.field(form,'Allow responding external API without model listing',prefix+'runtime.allow_unverified_models','bool')
        window.row_buttons(advanced,[('Preview command',self.preview),('Copy command',self.copy_command),('Use runtime connection',self.use_connection),('Show runtime logs',self.show_logs),('Save Runtime Profile',self.save_profile),('Load Runtime Profile',self.load_profile)])
        self.command_view=QPlainTextEdit();self.command_view.setReadOnly(True);self.command_view.setMaximumHeight(120);advanced.addWidget(self.command_view)
        self.detail=QPlainTextEdit();self.detail.setReadOnly(True);self.detail.setMinimumHeight(140);advanced.addWidget(self.detail)
        self.log_view=QPlainTextEdit();self.log_view.setReadOnly(True);self.log_view.setMinimumHeight(140);advanced.addWidget(self.log_view)
        window.bindings[prefix+'runtime.mode'][0].currentTextChanged.connect(lambda *_:self.update_actions())
        self.timer=QTimer(self);self.timer.timeout.connect(self.check_now);self.timer.start(5000)
    def engine(self):
        p=self.window.collect();return p,self.window.get_path(p.data,self.prefix.rstrip('.'))
    def config(self):return self.engine()[1]['runtime']
    def set_config(self,config):
        for key,value in {**defaults(),**config}.items():
            path=self.prefix+'runtime.'+key
            if path not in self.window.bindings:continue
            widget,kind=self.window.bindings[path]
            if kind=='bool':widget.setChecked(bool(value))
            elif kind in {'int','float'}:widget.setValue(value)
            elif kind=='choice':widget.setCurrentText(str(value))
            elif kind in {'args','lines'}:widget.setPlainText('\n'.join(value))
            else:widget.setText(str(value))
    def selected_id(self):return self.instances.currentData()
    def update_actions(self):
        if not hasattr(self,'instances'):return
        try:p,e=self.engine();cfg=e['runtime']
        except Exception:return
        running=self.window.job is not None and self.window.job.isRunning()
        managed=cfg['mode']=='studio_managed' and cfg['kind'] in DRIVERS and protocol(e)!='ollama'
        self.buttons['Start server'].setEnabled(managed and not running)
        self.buttons['Start server'].setToolTip(self.window.tr('External runtime is not started or stopped by Studio') if not managed else self.window.tr('Preview and confirm before starting a Studio-owned process'))
        model=cfg['mode']=='backend_managed' and protocol(e)=='ollama' and is_local(e['endpoint'])
        for key in ['Load model','Unload model']:
            self.buttons[key].setEnabled(model and not running);self.buttons[key].setToolTip(self.window.tr('Only local Ollama model management is supported; its server is retained'))
        ident=self.selected_id();record=self.manager.records().get(ident) if ident else None
        owned=bool(record and self.manager.identity(record))
        for key in ['Stop Studio process','Restart Studio process']:
            self.buttons[key].setEnabled(owned and not running);self.buttons[key].setToolTip(self.window.tr('Only a verified Studio-owned process can be stopped; active translation/review blocks stopping'))
        self.buttons['Cancel startup'].setEnabled(self.operation=='STARTING')
    def browse(self,key,field):
        self.window.ensure_idle();path,_=QFileDialog.getOpenFileName(self,self.window.tr('Browse '+key),'','Executable (*.exe)' if key=='executable' else 'GGUF (*.gguf)')
        if path:field.setText(path)
    def detect(self):
        self.window.ensure_idle();p,e=self.engine();cfg=e['runtime'];found={}
        detector=specification(e['backend']).get('runtime_detect')
        if callable(detector):found=detector()
        executable=cfg['executable'] or found.get('runner') or shutil.which('llama-server') or ''
        model=cfg['model_file'] or found.get('model_path') or e.get('plamo',{}).get('model_path','')
        cfg.update(executable=executable,model_file=model,alias=cfg['alias'] or e['model'])
        cfg.update(specification(e['backend']).get('runtime_hints',{}));self.set_config(cfg)
        detected=Path(executable).is_file() and Path(model).is_file()
        self.summary.setText(self.window.tr('Files detected; this action does not start the server. Check connection or start.' if detected else 'Runtime files not detected. Select existing executable and model files.'))
        self.detail.setPlainText(json.dumps({'executable_detected':Path(executable).is_file(),'model_file_detected':Path(model).is_file(),'model_load_performed':False,'configuration':cfg},ensure_ascii=False,indent=2));self.update_actions()
    def _permissions(self,p):return p.data['permissions'] if self.prefix=='engine.' else {k:p.data['reviewer'][k] for k in ['external_enabled','paid_enabled']}
    def check_now(self):
        if self._closing or (self.probe_job is not None and self.probe_job.isRunning()) or getattr(self.window,'_loading_widgets',False):return
        try:p,e=self.engine();cfg=copy.deepcopy(e['runtime'])
        except Exception:return
        from app.gui.main import Job
        self.probe_job=Job(lambda emit:self.manager.status(cfg,e,self._permissions(p)))
        def done(state):
            try:current=self.engine()[1]
            except Exception:return
            if current['endpoint']==e['endpoint'] and current['model']==e['model']:self.display(state)
        self.probe_job.result.connect(done);self.probe_job.error.connect(self.operation_error);self.probe_job.finished.connect(lambda:self.update_actions());self.probe_job.start()
    def display(self,state):
        if self._closing:return
        self.current_status=state;error=state.get('last_error') or state.get('error') or self.last_error
        usable=state.get('usable',False)
        next_action='Ready to translate' if usable else 'Start the configured server or check endpoint/model settings'
        text=(f"{self.window.tr('Model file')}: {self.window.tr('Detected') if state.get('model_file_detected') else self.window.tr('Not configured / remote model')}\n"
          f"{self.window.tr('Server')}: {state.get('server_state','UNKNOWN')} · {self.window.tr('Connection')}: {state.get('connection_state','UNKNOWN')}\n"
          f"{self.window.tr('Model')}: {state.get('model','')} / {state.get('model_state','UNKNOWN')} · PID: {state.get('pid') or 'N/A'} · {self.window.tr('Owner')}: {state.get('owner','EXTERNAL')}\n"
          f"{self.window.tr('Next action')}: {self.window.tr(next_action)}")
        if error:text+='\n'+self.window.tr('Last error')+': '+error
        if state.get('warning'):text+='\n'+state['warning']
        self.summary.setText(text)
        hw=state.get('resources',{});gpu=hw.get('gpu')
        self.hardware.setText((f"GPU {gpu['name']} · {gpu['utilization']}% · VRAM {gpu['used_mib']}/{gpu['total_mib']} MiB · Free {gpu['free_mib']} MiB" if gpu else 'GPU / VRAM: N/A')+' · RAM '+(f"{hw['ram_used_bytes']/1024**3:.1f}/{hw['ram_total_bytes']/1024**3:.1f} GiB" if hw.get('ram_total_bytes') else 'N/A'))
        self.detail.setPlainText(json.dumps(state,ensure_ascii=False,indent=2));self.refresh_instances();self.update_actions()
    def refresh_instances(self,select=None):
        old=select or self.selected_id();self.instances.blockSignals(True);self.instances.clear();self.instances.addItem(self.window.tr('Select a Studio-owned runtime'),None)
        for ident,record in self.manager.records().items():self.instances.addItem(f"{record.get('model_alias','')} · PID {record.get('pid')} · {record.get('state')} · {record.get('origin')}",ident)
        n=self.instances.findData(old)
        if n>=0:self.instances.setCurrentIndex(n)
        self.instances.blockSignals(False)
    def operation_error(self,message):
        self.operation='';self.last_error=str(message);self.summary.setText(self.window.tr('Runtime operation failed')+': '+str(message));self.window.note(str(message));self.refresh_instances();self.update_actions()
    def preview(self,then_start=False):
        self.window.ensure_idle();p,e=self.engine();cfg=copy.deepcopy(e['runtime'])
        if cfg['mode']!='studio_managed':raise ValueError('Select Studio Managed mode to preview a launch command')
        if QMessageBox.question(self,self.window.tr('Inspect runtime executable'),self.window.tr('Run --version and --help on the selected executable?')+'\n'+cfg['executable'],QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        def task(emit):
            args=self.manager.command(cfg);return {'args':args,'model_sha256':file_hash(cfg['model_file']),'resources':resources()}
        def done(result):
            self.command_view.setPlainText(json.dumps(result['args'],ensure_ascii=False,indent=2)+'\n\n& '+' '.join("'"+arg.replace("'","''")+"'" for arg in result['args']))
            self._command_args=result['args'];self.detail.setPlainText(json.dumps(result,ensure_ascii=False,indent=2))
            if then_start:self._confirm_start(cfg,e,p,result)
        self.window.start_job(task,done,on_error=self.operation_error)
    def start(self):self.preview(True)
    def _confirm_start(self,cfg,e,p,inspection):
        warning=memory_warning(cfg,inspection['resources'])
        question=self.window.tr('Start this Studio-owned process and apply its endpoint/model connection?')+'\n'+self.command_view.toPlainText()+('\n'+warning if warning else '')
        # Let the inspection worker finish before beginning the lifecycle worker.
        def begin():
            if self.window.job is not None and self.window.job.isRunning():QTimer.singleShot(20,begin);return
            if QMessageBox.question(self,self.window.tr('Start server'),question,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
            bound=bind(e,cfg,inspection['model_sha256']);self.operation='STARTING';self._start_cancel=threading.Event();self.update_actions()
            def task(emit):
                if self.manager.command(cfg)!=inspection['args']:raise ValueError('Executable/options changed; preview the command again')
                return self.manager.start(cfg,bound,self._permissions(p),emit,cancel=self._start_cancel)
            def done(result):
                self.operation='';self.last_error='';self.refresh_instances(result['runtime']['id'])
                if self.engine()[1]['backend']==e['backend'] and self.config()==cfg:self.apply_binding(bound)
                self.check_now();self.window.on_result({'runtime_started':result['runtime']['id']})
            self.window.start_job(task,done,on_error=self.operation_error)
        QTimer.singleShot(0,begin)
    def apply_binding(self,engine):
        def leaves(data,path=''):
            for key,value in data.items():
                name=path+key
                if isinstance(value,dict):yield from leaves(value,name+'.')
                else:yield name,value
        current=self.engine()[1]
        for name,value in leaves(engine):
            path=self.prefix+name
            if path not in self.window.bindings or self.window.get_path(current,name)==value:continue
            widget,kind=self.window.bindings[path]
            if kind=='bool':widget.setChecked(bool(value))
            elif kind in {'int','float'}:widget.setValue(value)
            elif kind=='choice':widget.setCurrentText(str(value))
            elif kind in {'args','lines'}:widget.setPlainText('\n'.join(value))
            elif kind in {'json','multiline'}:widget.setPlainText(json.dumps(value,ensure_ascii=False) if kind=='json' else str(value))
            else:widget.setText('' if value is None else str(value))
        self.window.note(self.window.tr('Runtime connection applied; RAG, terminology, validators and reviewer retained.'))
    def use_connection(self):
        self.window.ensure_idle();p,e=self.engine();cfg=e['runtime']
        if cfg['mode']!='studio_managed':raise ValueError('External/backend-managed connections use their explicitly configured endpoint')
        def done(sha):
            if self.config()==cfg:self.apply_binding(bind(e,cfg,sha))
        self.window.start_job(lambda emit:file_hash(cfg['model_file']),done,on_error=self.operation_error)
    def copy_command(self):
        if not self.command_view.toPlainText():raise ValueError('Preview a command first')
        QApplication.clipboard().setText(self.command_view.toPlainText())
    def cancel(self):
        if hasattr(self,'_start_cancel'):self._start_cancel.set()
        self.manager.cancel_start();self.window.note(self.window.tr('Runtime startup cancellation requested'))
    def stop(self):
        self.window.ensure_idle();ident=self.selected_id();record=self.manager.records().get(ident)
        if not record:raise ValueError('Select a Studio-owned runtime')
        warning='\nTranslation and Reviewer may share this server. Active Studio operations prevent stopping.'
        if QMessageBox.question(self,self.window.tr('Stop Studio process'),f"{record['model_alias']} · PID {record['pid']} · {record['origin']}"+warning,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        self.window.start_job(lambda emit:self.manager.stop(ident,confirmed=True),lambda result:(self.window.on_result(result),self.check_now()),on_error=self.operation_error)
    def restart(self):
        self.window.ensure_idle();ident=self.selected_id();record=self.manager.records().get(ident)
        if not record:raise ValueError('Select a Studio-owned runtime')
        if record['id']!=self.manager.key(self.config()):raise ValueError('Selected process differs from current runtime settings; load its profile before restarting')
        p,e=self.engine();cfg=self.config();bound=bind(e,cfg,record['model_sha256'])
        if QMessageBox.question(self,self.window.tr('Restart Studio process'),f"{record['model_alias']} · PID {record['pid']}",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        self.operation='STARTING';self._start_cancel=threading.Event();self.update_actions()
        def done(result):self.operation='';self.refresh_instances(result['runtime']['id']);self.check_now()
        self.window.start_job(lambda emit:self.manager.restart(cfg,bound,True,permissions=self._permissions(p),emit=emit,cancel=self._start_cancel),done,on_error=self.operation_error)
    def model(self,operation):
        self.window.ensure_idle();p,e=self.engine()
        text=f"{operation}: {e['model']}\n{e['endpoint']}\n"+self.window.tr('Other applications may use this model. The Ollama server will not be stopped.')
        if QMessageBox.question(self,self.window.tr('Confirm target model'),text,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        self.operation='MODEL_LOADING' if operation=='load' else 'MODEL_UNLOADING'
        self.summary.setText(self.operation+' · '+e['model'])
        def done(result):
            self.operation='';self.last_error='';self.window.on_result(result);self.check_now()
        self.window.start_job(lambda emit:self.manager.model_operation(e,operation,confirmed=True),done,on_error=self.operation_error);self.update_actions()
    def show_logs(self):
        self.window.ensure_idle();ident=self.selected_id()
        if not ident:raise ValueError('Select a runtime log record')
        self.log_view.setPlainText(self.manager.logs(ident))
    def save_profile(self):
        p,e=self.engine();path,_=QFileDialog.getSaveFileName(self,self.window.tr('Save Runtime Profile'),'runtime.json','JSON (*.json)')
        if not path:return
        choice=QMessageBox.question(self,self.window.tr('Shareable Runtime Profile'),self.window.tr('Omit local executable/model paths and extra arguments?'),QMessageBox.Yes|QMessageBox.No|QMessageBox.Cancel,QMessageBox.Yes)
        if choice!=QMessageBox.Cancel:write_json(guard_artifact(p,path),export_profile(e['runtime'],Path(path).stem,choice==QMessageBox.Yes))
    def load_profile(self):
        self.window.ensure_idle();path,_=QFileDialog.getOpenFileName(self,self.window.tr('Load Runtime Profile'),'','JSON (*.json)')
        if path:self.set_config(import_profile(json.loads(Path(path).read_text(encoding='utf-8-sig'))));self.update_actions()
