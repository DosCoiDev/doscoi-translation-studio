"""Editable model IDs with asynchronous, context-bound read-only discovery."""
import copy,json
from PySide6.QtCore import Qt,Signal,QTimer
from PySide6.QtWidgets import QWidget,QComboBox,QVBoxLayout,QHBoxLayout,QLabel,QStyledItemDelegate,QToolButton
from app.backends.catalog import fetch_models,configured_models
from app.backends.capabilities import profile

STATES={'loaded':'Loaded','installed':'Installed','installed_unknown':'Installed / load state unknown','advertised':'Listed by server','configured':'Configured / unverified','cached':'Cached list / current state unverified'}

class NamedChoice(QComboBox):
    """Human labels in Qt, stable identifiers at the existing Python binding boundary."""
    def __init__(self,tr,options):
        super().__init__();self.tr_label=tr;self.options=list(options)
        for value,label in self.options:self.addItem(tr(label),value)
    def currentText(self):return self.currentData() or ''
    def setCurrentText(self,value):
        n=self.findData(value)
        if n<0:n=self.findText(value)
        if n>=0:self.setCurrentIndex(n)
    def retranslate(self):
        old=self.blockSignals(True)
        for n,(_,label) in enumerate(self.options):self.setItemText(n,self.tr_label(label))
        self.blockSignals(old)
    def wheelEvent(self,event):event.ignore()

class ModelDelegate(QStyledItemDelegate):
    def __init__(self,combo):super().__init__(combo);self.combo=combo
    def initStyleOption(self,option,index):
        super().initStyleOption(option,index)
        row=index.data(Qt.UserRole) or {}
        if row.get('state') in STATES:option.text+='  ·  '+self.combo.tr_label(STATES[row['state']])

class ModelCombo(QComboBox):
    textChanged=Signal(str)
    def __init__(self,tr):
        super().__init__();self.tr_label=tr;self.setEditable(True);self.setInsertPolicy(QComboBox.NoInsert)
        self.setItemDelegate(ModelDelegate(self));self.setMinimumContentsLength(20)
        self.currentTextChanged.connect(self.textChanged.emit)
    def text(self):return self.currentText()
    def setText(self,value):self.setCurrentText(str(value))
    def wheelEvent(self,event):event.ignore()
    def replace_models(self,rows):
        current=self.currentText();old=self.blockSignals(True);self.clear()
        for row in rows:self.addItem(row['id'],copy.deepcopy(row))
        self.setCurrentIndex(-1);self.setEditText(current);self.blockSignals(old)
        self.retranslate()
    def retranslate(self):
        self.lineEdit().setPlaceholderText(self.tr_label('Select or type any model ID'))
        for n in range(self.count()):
            row=self.itemData(n) or {};label=self.tr_label(STATES.get(row.get('state'),'Unverified'))
            self.setItemData(n,label,Qt.ToolTipRole);self.setItemData(n,label,Qt.AccessibleDescriptionRole)
        self.view().viewport().update()

class ModelField(QWidget):
    def __init__(self,window,prefix):
        super().__init__();self.window=window;self.prefix=prefix;self.cache={};self.jobs=[];self.serial=0;self.key=None;self.rows=[];self.closing=False;self.message='';self.detail='';self.busy=False
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);row=QHBoxLayout()
        self.combo=ModelCombo(window.tr);row.addWidget(self.combo,1)
        self.choose_button=QToolButton();self.choose_button.setText('▾');self.choose_button.clicked.connect(self.combo.showPopup);row.addWidget(self.choose_button)
        self.refresh_button=window.button('Refresh models',self.refresh);row.addWidget(self.refresh_button);layout.addLayout(row)
        self.status=QLabel();self.status.setWordWrap(True);layout.addWidget(self.status)
        self.status.setTextFormat(Qt.PlainText)
        self.capability=QLabel();self.capability.setWordWrap(True)
        if prefix!='engine.':layout.addWidget(self.capability)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(lambda:self.refresh(manual=False))
        self.combo.currentTextChanged.connect(self.selection_changed)
        self.retranslate()
    def context(self):
        engine=self.window.engine_settings(self.prefix)
        prefix='permissions.' if self.prefix=='engine.' else 'reviewer.'
        permissions={key:self.window.bindings[prefix+key][0].isChecked() for key in ['external_enabled','paid_enabled']}
        # Model text is deliberately excluded: typing while a request is in flight must survive.
        native={key:engine.get('plamo',{}).get(key) for key in ['model_path','model_sha256']}
        key=json.dumps([str(self.window.project.path),engine['backend'],engine['endpoint'],engine['api_key_env'],permissions,native,engine.get('runtime',{}).get('alias','')],sort_keys=True)
        return key,engine,permissions
    def reset(self):
        self.serial+=1;self.key=None;self.cache.clear();self.rows=[];self.message='';self.detail='';self.busy=False
        self.context_changed(auto=False)
    def context_changed(self,auto=True):
        if self.closing or getattr(self.window,'_loading_widgets',False):return
        try:key,engine,_=self.context()
        except (ValueError,KeyError,TypeError):return
        if key!=self.key:
            self.serial+=1;self.key=key;self.busy=False;self.message='';self.detail=''
            self.rows=[{**row,'state':'cached'} for row in self.cache[key]] if key in self.cache else configured_models(engine)
            self.combo.replace_models(self.rows);self.refresh_button.setEnabled(True)
        self.selection_changed()
        if auto and self.isVisible():self.timer.start(250)
    def showEvent(self,event):
        super().showEvent(event);self.context_changed()
    def refresh(self,manual=True):
        if self.closing or getattr(self.window,'_loading_widgets',False):return
        try:
            if self.prefix=='engine.' and self.window.session_key.text():
                if not manual:return
                self.window.collect()  # Existing explicit session-key handling; never saves the key.
            key,engine,permissions=self.context()
        except (ValueError,KeyError,TypeError) as error:
            self.failed(str(error));return
        if key!=self.key:self.context_changed(auto=False)
        if self.busy:return
        self.timer.stop();self.serial+=1;serial=self.serial;self.busy=True;self.message='Fetching model list…';self.detail='';self.refresh_button.setEnabled(False);self.selection_changed()
        from app.gui.main import Job
        job=Job(lambda emit:fetch_models(engine,permissions));self.jobs.append(job)
        def current():
            if self.closing or serial!=self.serial:return False
            try:return self.context()[0]==key
            except (ValueError,KeyError,TypeError):return False
        def done(result):
            if not current():return
            self.rows=result['models'];self.cache[key]=copy.deepcopy(self.rows);self.combo.replace_models(self.rows)
            self.message='Model list updated; selection does not load a model';self.detail=result.get('warning','');self.busy=False;self.refresh_button.setEnabled(True);self.selection_changed()
        def failed(message):
            if current():self.failed(message)
        job.result.connect(done);job.error.connect(failed)
        def finished():
            if job in self.jobs:self.jobs.remove(job)
            if serial==self.serial and self.busy and not self.closing:
                self.busy=False;self.message='';self.refresh_button.setEnabled(True);self.context_changed(auto=False)
            job.deleteLater()
        job.finished.connect(finished);job.start()
    def failed(self,message):
        self.rows=[{**row,'state':'cached'} for row in self.rows];self.combo.replace_models(self.rows)
        if self.key is not None:self.cache[self.key]=copy.deepcopy(self.rows)
        self.busy=False;self.message='Model list unavailable; manual entry remains available';self.detail=str(message);self.refresh_button.setEnabled(True);self.selection_changed()
    def selection_changed(self):
        if getattr(self.window,'_loading_widgets',False):return
        self.choose_button.setEnabled(self.combo.count()>0)
        row=next((r for r in self.rows if r['id']==self.combo.text()),None)
        state=self.window.tr(STATES[row['state']]) if row else self.window.tr('Unverified / manual model ID')
        text=self.window.tr(self.message or 'Refresh models to discover available IDs; manual entry is always available')+'\n'+self.window.tr('Selected model status')+': '+state
        if self.detail:text+='\n'+self.detail
        self.status.setText(text)
        if self.prefix!='engine.':
            try:
                cap=profile(self.window.engine_settings(self.prefix));value={True:'Supported',False:'Unsupported',None:'Unverified'}[cap.get('review')]
                self.capability.setText(self.window.tr('Reviewer capability')+': '+self.window.tr(value));self.capability.setToolTip(cap.get('evidence',''))
            except (KeyError,TypeError,ValueError):pass
    def retranslate(self):
        self.choose_button.setAccessibleName(self.window.tr('Open model choices'));self.choose_button.setToolTip(self.window.tr('Open model choices'))
        self.combo.retranslate();self.selection_changed()
    def suspend(self):self.closing=True;self.serial+=1;self.timer.stop()
    def resume(self):
        self.closing=False;self.busy=False;self.refresh_button.setEnabled(True)
        if self.message=='Fetching model list…':self.message=''
        self.selection_changed()
