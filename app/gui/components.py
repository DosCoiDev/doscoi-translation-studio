"""Editable terminology table; metadata stays separate from visible strings."""
import copy
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTableWidgetItem,QStyledItemDelegate,QComboBox
class Choices(QStyledItemDelegate):
    def __init__(self,values,parent=None):super().__init__(parent);self.values=values
    def createEditor(self,parent,option,index):
        editor=QComboBox(parent);editor.addItems(self.values);return editor
    def setEditorData(self,editor,index):editor.setCurrentText(index.data() or '')
    def setModelData(self,editor,model,index):model.setData(index,editor.currentText())
def term_row(table,entry,collection='Project terms',priority=0,collection_enabled=True):
    n=table.rowCount();table.insertRow(n)
    for col,value in enumerate([entry.get('enabled',True),collection_enabled,collection,priority,entry.get('source',''),entry.get('target',''),entry.get('category','Mandatory'),', '.join(entry.get('context_keywords',[])) if isinstance(entry.get('context_keywords',[]),list) else entry.get('context_keywords',''),entry.get('evidence','')]):
        item=QTableWidgetItem(str(value))
        if col in [0,1]:item.setFlags(Qt.ItemIsEnabled|Qt.ItemIsSelectable|Qt.ItemIsUserCheckable);item.setCheckState(Qt.Checked if value else Qt.Unchecked)
        table.setItem(n,col,item)
    table.item(n,0).setData(Qt.UserRole,copy.deepcopy(entry))
def load_terms(table,data):
    table.setRowCount(0)
    for s,t in data['glossary'].items():term_row(table,{'source':s,'target':t},'Legacy glossary')
    for e in data['terminology']['entries']:term_row(table,e,priority=e.get('priority',0))
    for g in data['terminology'].get('collections',[]):
        for e in g['entries']:term_row(table,e,g['name'],g.get('priority',0),g.get('enabled',True))
def collect_terms(table,data):
    legacy={};entries=[];groups={}
    for n in range(table.rowCount()):
        val=lambda c:table.item(n,c).text()
        enabled=table.item(n,0).checkState()==Qt.Checked;active=table.item(n,1).checkState()==Qt.Checked
        e=copy.deepcopy(table.item(n,0).data(Qt.UserRole) or {})
        e.update(source=val(4),target=val(5),category=val(6))
        if not e['target']:raise ValueError('Term target is required')
        if not enabled or 'enabled' in e:e['enabled']=enabled
        if val(7) or 'context_keywords' in e:e['context_keywords']=[x.strip() for x in val(7).split(',') if x.strip()]
        if val(8) or 'evidence' in e:e['evidence']=val(8)
        priority=float(val(3));name=val(2)
        if name=='Legacy glossary' and active and enabled and e['category']=='Mandatory' and priority==0:legacy[e['source']]=e['target']
        elif name in {'Project terms','Legacy glossary'}:
            if priority or 'priority' in e:e['priority']=priority
            if not active:e['enabled']=False
            entries.append(e)
        else:
            if name in groups and (groups[name]['priority']!=priority or groups[name]['enabled']!=active):raise ValueError('Glossary rows must share the same collection priority/enabled setting')
            groups.setdefault(name,{'name':name,'priority':priority,'enabled':active,'entries':[]})['entries'].append(e)
    data['glossary']=legacy;data['terminology']['entries']=entries
    if groups or 'collections' in data['terminology']:data['terminology']['collections']=list(groups.values())
