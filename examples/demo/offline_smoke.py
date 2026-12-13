"""Deterministic original demo fixture: no LLM, model download, or network."""
from pathlib import Path
import argparse,json,re,sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from app.core.config import Project,write_json
from app.backends.registry import register_backend
from app.core.pipeline import run,export
from app.core.profiles import export_profile
from app.core.revalidation import revalidate
from app.rag.knowledge import KnowledgeBase
from app.storage.database import Store

class OfflineFixture:
    calls=0
    def __init__(self,settings,permissions=None):pass
    def models(self):return ['demo-fixture-not-an-llm']
    def complete(self,messages,schema=None):
        OfflineFixture.calls+=1;packet=json.loads(messages[1]['content'].split('\n')[-1]);translations=[]
        for row in packet['units']:
            source=row['source']
            if source.startswith('Welcome'):
                markers=re.findall(r'__DC_[0-9a-f]{8}_\d+__',source);name=markers[0] if markers else '{name}';text='中継局へようこそ、'+name+'。'
            elif source.startswith('Deliver'):text='標識灯へ電源セルを3個届けてください。'
            elif source.startswith('Keep'):text='9時までハッチを閉じておいてください。'
            else:raise ValueError('Fixture only supports its original three demo lines')
            translations.append({'id':row['id'],'source_sha256':row['source_sha256'],'translation':text})
        return json.dumps({'request_id':packet['request_id'],'translations':translations},ensure_ascii=False),{'prompt_tokens':0,'completion_tokens':0}

def register():
    register_backend('Offline Demo Fixture',OfflineFixture)

def exercise(folder):
    folder=Path(folder)
    if folder.exists():raise ValueError('Choose a new output folder; existing results are preserved')
    register();project=Project.load(Path(__file__).with_name('project.json')).duplicate(folder/'project.json')
    project.data['engine'].update(backend='Offline Demo Fixture',endpoint='http://127.0.0.1:1',model='demo-fixture-not-an-llm');project.save()
    result={'mode':'deterministic original fixture, not an LLM or quality benchmark','RAG':KnowledgeBase(project).rebuild(),'run':run(project)}
    result['revalidation']=revalidate(project)
    write_json(folder/'pipeline-profile.json',export_profile(project,'Original relay example',False))
    result['export']=export(project)
    before=OfflineFixture.calls;result['resume']=run(project);result['resume_added_fixture_calls']=OfflineFixture.calls-before
    saved=Project.load(project.path);assert saved.data==project.data
    db=Store(project.state,read_only=True)
    try:result['rows']=[{k:r[k] for k in ['id','source','translation','state','approval_state','translation_model']} for r in db.rows()]
    finally:db.close()
    assert result['run']['passed']==3 and result['resume_added_fixture_calls']==0
    assert all(r['approval_state']=='UNAPPROVED' for r in result['rows'])
    result['fixture_calls']=OfflineFixture.calls;result['model_inference_requests']=0;result['status']='PASS';write_json(folder/'result.json',result)
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);args=parser.parse_args()
    value=exercise(args.output);print(json.dumps({k:v for k,v in value.items() if k!='rows'},ensure_ascii=False))
