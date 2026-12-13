"""Explicit, inspectable settings; loading a project never applies a preset."""
import copy
from app.core.config import defaults

NAMES=['General','Game Translation','Technical Document','UI / Short Text','Strict Structural','Custom']

def preset(name,current=None):
    if name not in NAMES:raise ValueError('Unknown validator preset')
    if name=='Custom':return copy.deepcopy(current or defaults()['validators'])
    value=defaults()['validators']
    value['enabled'].append('source_syntax')
    if name in {'Game Translation','Technical Document','Strict Structural'}:value['enabled'].append('quantities')
    if name=='Game Translation':value['enabled']+=['json']
    if name=='UI / Short Text':
        value.update(max_chars=80,max_lines=2)
        value['enabled']+=['length','lines']
    if name=='Strict Structural':
        value['enabled']+=['json','lines']
        value['preserve_newlines']=True
        value['severities']={'placeholders':'CRITICAL','tags':'CRITICAL','escapes':'CRITICAL'}
    value['preset']=name
    return value

def describe(settings,rows=()):
    from app.validators.engine import RULES
    return [{'rule':key,'enabled':True if key=='ids' else key in settings['enabled'],'severity':'mandatory' if key=='ids' else settings.get('severities',{}).get(key,'WARNING' if key in {'unchanged','tag_text'} else 'ERROR'),
             'settings':{k:settings.get(k) for k in {'length':['max_chars','min_chars'],'lines':['max_lines','preserve_newlines'],'numbers':['number_mode'],'comparisons':['comparison_mode'],'tags':['tag_scope']}.get(key,[])},
             'scope':'mandatory response integrity; not a quality rule' if key=='ids' else 'all translation units','affected':sum(any(i['rule']==key for i in r.get('issues',[])) for r in rows)} for key in RULES]
