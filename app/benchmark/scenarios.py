"""One-factor local QA comparisons. Gold translations are never loaded here."""
import copy
import time
from pathlib import Path
from app.core.config import Project,write_json,digest
from app.core.pipeline import run
from app.backends.http import is_local
from app.rag.knowledge import KnowledgeBase
from app.storage.database import Store
from app.core.terminology import adherence
from app.benchmark.lab import snapshot,compare,export_report

CONDITIONS={
 'A':{'rag':False,'terms':False,'validator':False,'reviewer':False},
 'B':{'rag':True,'terms':False,'validator':False,'reviewer':False},
 'C':{'rag':True,'terms':True,'validator':False,'reviewer':False},
 'D':{'rag':True,'terms':True,'validator':True,'reviewer':False},
 'E':{'rag':True,'terms':True,'validator':True,'reviewer':True}}

def scenario_project(project,label,folder):
    condition=CONDITIONS[label];data=project.relocated_data()
    fresh=Project.new(Path(folder)/label/'project.json')
    data.update(project_id=fresh.data['project_id'],state_folder=str(fresh.root/'state'),output_folder=str(fresh.root/'output'),name='Benchmark '+label)
    data['rag']['enabled']=condition['rag'];data['terminology']['enabled']=condition['terms']
    data['validation_enforced']=condition['validator']
    data['reviewer']['backend']=data['reviewer']['backend'] if condition['reviewer'] else 'disabled'
    return Project(data,fresh.path)

def run_scenarios(project,folder,labels=None,control=None,emit=lambda event:None):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    results=[];runs=[]
    for label in labels or CONDITIONS:
        if control and control.stop.is_set():break
        candidate=scenario_project(project,label,folder)
        record={'scenario':label,'conditions':CONDITIONS[label],'project':str(candidate.path)}
        if label=='E' and candidate.data['reviewer']['backend'] in {'disabled','manual','Codex CLI (JSON)'}:
            record.update(status='not_run',reason='No explicitly configured online reviewer');runs.append(record);continue
        # External reviewers still use the regular explicit transfer/billing gates.
        if label=='E' and not is_local(candidate.data['reviewer']['engine'].get('endpoint','')) and not all(candidate.data['reviewer'].get(k,False) for k in ['external_enabled','paid_enabled']):
            record.update(status='not_run',reason='External reviewer not approved');runs.append(record);continue
        if candidate.path.exists():
            existing=Project.load(candidate.path)
            candidate=existing # resume the saved conditions, never silently replace them
        else:candidate.save()
        write_json(candidate.root/'conditions.json',{'condition':record,'effective_settings':candidate.data,'generation_fingerprint':candidate.fingerprint(),'validation_fingerprint':candidate.validation_fingerprint()})
        if candidate.data['rag']['enabled']:KnowledgeBase(candidate).rebuild()
        started=time.perf_counter()
        if label=='E' and (folder/'D/project.json').exists():
            from app.core.revalidation import import_results
            from app.reviewers.service import review_online
            from app.vendor.brigand.local_runtime import StateLock
            origin=Project.load(folder/'D/project.json')
            if not (candidate.state/'studio.sqlite3').exists():import_results(candidate,origin.state/'studio.sqlite3')
            with StateLock(candidate.state):
                store=Store(candidate.state)
                try:
                    review_online(candidate,store,store.rows(),emit)
                    metrics=store.metrics()
                finally:store.close()
            record['translation_origin']='D; unchanged translations, reviewer proposals only'
        else:metrics=run(candidate,control,emit)
        result=snapshot(candidate,label)
        # Apply one common QA/term rubric, even for conditions without enforcement.
        common=adherence(project.data,result['rows'])
        record.update(status='completed',wall_seconds=time.perf_counter()-started,metrics=metrics,terminology=common,
            semantic_major_errors=None,omissions=None,repair_success_rate=None,new_errors_from_repair=None,
            semantic_assessment='not independently rated',api_cost=0 if is_local(candidate.data['engine']['endpoint']) else metrics.get('api_cost_estimated'))
        write_json(candidate.root/'result.json',record)
        runs.append(record);results.append(result)
        write_json(folder/'scenarios.json',runs)
    if len(results)>=2:export_report(compare(project,results),folder/'comparison')
    write_json(folder/'scenarios.json',runs)
    return {'runs':runs,'candidates':results,'report':str(folder/'scenarios.json')}
