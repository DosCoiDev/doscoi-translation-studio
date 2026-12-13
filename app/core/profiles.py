"""Reusable allowlisted Project JSON subsets; never carry state or permissions."""
import copy
from pathlib import Path
from app.core.config import Project,defaults,merge
FIELDS=('engine','rag','glossary','terminology','validators','reviewer','validation_enforced','output_policy','style','instructions')
def export_profile(project,name,shareable=True):
    data={k:copy.deepcopy(project.data[k]) for k in FIELDS}
    if shareable:
        data['glossary']={};data['terminology']['entries']=[]
        data['rag']['documents']=[];data['rag']['embedding_endpoint']=defaults()['rag']['embedding_endpoint']
        data['style']=defaults()['style'];data['instructions']=''
        data['terminology'].pop('collections',None)
        for key in ['forbidden','proper_names','variants','custom']:data['validators'][key]=copy.deepcopy(defaults()['validators'][key])
        for engine in [data['engine'],data['reviewer']['engine']]:
            engine.pop('runtime',None)
            engine.pop('endpoint',None);engine.pop('model_revision',None);engine.pop('api_key_env',None)
            engine.pop('system_prompt',None);engine.pop('user_template',None)
            if 'plamo' in engine:
                engine['plamo'].pop('model_path',None);engine['plamo'].pop('runner',None)
    data['reviewer'].update(external_enabled=False,paid_enabled=False,full_review_enabled=False)
    data['reviewer'].pop('risk_history_source_hashes',None)
    return {'schema_version':1,'pipeline_profile':True,'name':name,'shareable':shareable,**data}
def apply_profile(project,payload):
    allowed=set(FIELDS)|{'schema_version','pipeline_profile','name','shareable'}
    if set(payload)-allowed or payload.get('schema_version')!=1 or payload.get('pipeline_profile') is not True:
        raise ValueError('Expected allowlisted Pipeline Profile Project JSON')
    data=copy.deepcopy(project.data)
    for k in FIELDS:
        if k in payload:data[k]=merge(defaults()[k],payload[k]) if isinstance(defaults()[k],dict) else copy.deepcopy(payload[k])
    data['reviewer'].update(external_enabled=False,paid_enabled=False,full_review_enabled=False)
    candidate=Project(data,project.path)
    return candidate,missing_resources(candidate)
def missing_resources(project):
    missing=[];d=project.data
    if not d['engine']['model']:missing.append('Translation model ID is missing')
    for doc in d['rag']['documents']:
        if doc.get('enabled',True) and not project.resolve(doc['path']).is_file():missing.append('Missing reference: '+doc['path'])
    if d['rag']['enabled'] and not any(x.get('enabled',True) for x in d['rag']['documents']):missing.append('RAG enabled but no active documents; add local references')
    if d['engine']['backend']=='PLaMo Dedicated Backend' and not Path(d['engine']['plamo']['model_path']).is_file():missing.append('Select an existing local GGUF and verified SHA256')
    return missing
