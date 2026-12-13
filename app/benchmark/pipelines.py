"""Pipeline-level repeated experiments; external review stops at offline export."""
import copy,csv,html,io,json,statistics,time
from pathlib import Path
from app.core.config import Project,write_json,digest,write_bytes
from app.core.pipeline import run
from app.core.revalidation import import_results
from app.core.terminology import adherence
from app.backends.capabilities import DEDICATED,profile
from app.rag.knowledge import KnowledgeBase
from app.storage.database import Store
from app.reviewers.service import review_online,export_request
from app.validators.engine import validate,blocking
from app.vendor.brigand.local_runtime import GPU,StateLock

RECIPES={'F1':('chat','context',None,None),'F2':('dedicated','native',None,None),
 'F3':('dedicated','context',None,None),'F4':('dedicated','context','F3','local'),
 'F5':('chat','context','F1','offline'),'F6':('dedicated','context','F3','offline')}

def build(project,engines,label,folder):
    kind,mode,origin,review=RECIPES[label]
    if kind not in engines:raise ValueError('Missing explicitly configured engine: '+kind)
    engine=copy.deepcopy(engines[kind]);cap=profile(engine)
    if kind=='dedicated' and cap['kind']!='dedicated_translation':raise ValueError('Dedicated pipeline requires a dedicated backend')
    if kind=='chat' and cap['kind']!='chat':raise ValueError('Chat pipeline requires a Chat backend')
    data=project.relocated_data();fresh=Project.new(Path(folder)/'project.json')
    data.update(project_id=fresh.data['project_id'],name=label,state_folder='state',output_folder='output',engine=engine,validation_enforced=True)
    data['permissions']={'external_enabled':False,'paid_enabled':False}
    data['rag']['enabled']=label!='F2'
    data['terminology']['enabled']=True
    if kind=='dedicated':
        data['engine'].update(batch_size=1,concurrency=1,protect_syntax=True)
        data['engine']['plamo']['mode']=mode
    data['reviewer'].update(backend='Local LLM' if review=='local' else 'Codex CLI (JSON)' if review=='offline' else 'disabled',
        protocol='doscoi-review-v3',mode='all',full_review_enabled=True,max_repairs=1,
        external_enabled=False,paid_enabled=False,engine=copy.deepcopy(engines['chat']))
    return Project(data,fresh.path)

def statistics_for(values):
    values=[v for v in values if isinstance(v,(int,float)) and not isinstance(v,bool)]
    return {'n':len(values),'mean':statistics.mean(values) if values else None,'median':statistics.median(values) if values else None,
        'stdev_sample':statistics.stdev(values) if len(values)>1 else None,'minimum':min(values) if values else None,'maximum':max(values) if values else None}

def aggregate(records):
    metrics=['translation_seconds','review_seconds','total_seconds','source_items_per_second','source_characters_per_second',
        'vram_peak_mib','ram_used_bytes','translation_success_rate','mechanical_pass_rate','terminology_adherence',
        'major_semantic_errors','minor_semantic_errors','naturalness','reviewer_detection_rate','repair_success_rate','new_errors',
        'external_items_sent','api_cost','prompt_tokens','completion_tokens']
    return [{'pipeline':label,'trials':len([r for r in records if r['pipeline']==label]),
        'states':[r['status'] for r in records if r['pipeline']==label],
        'statistics':{key:statistics_for([r.get(key) for r in records if r['pipeline']==label and r['status']=='completed']) for key in metrics}}
        for label in RECIPES if any(r['pipeline']==label for r in records)]

def export_comparison(records,folder):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    value={'schema':'doscoi-pipeline-comparison-v1','runs':records,'summary':aggregate(records),
      'notes':['Risk scores are priorities, never probabilities.','Machine validation is not semantic accuracy.',
       'Tokenizers differ; token totals alone do not compare translation efficiency.',
       'Reviewer proposals are not automatically adopted. Semantic/repair ratings remain null without explicit assessment.',
       'GPU/RAM measure the whole device/system, not isolated model allocation. External review is export-only.']}
    write_json(folder/'pipelines.json',value)
    fields=['pipeline','trial','status','translation_seconds','review_seconds','total_seconds','source_items_per_second','source_characters_per_second',
        'translation_success_rate','mechanical_pass_rate','terminology_adherence','vram_peak_mib','ram_used_bytes','prompt_tokens','completion_tokens','external_items_sent','api_cost','major_semantic_errors','minor_semantic_errors','naturalness','reviewer_detection_rate','repair_success_rate','new_errors']
    stream=io.StringIO(newline='');writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
    def cell(value):
        text='' if value is None else str(value)
        return "'"+text if text.startswith(('=','+','-','@','\t','\r')) else text
    writer.writerows({k:cell(r.get(k)) for k in fields} for r in records)
    write_bytes(folder/'pipelines.csv',stream.getvalue().encode('utf-8-sig'))
    esc=lambda v:html.escape(str(v))
    page='<!doctype html><html lang="ja"><meta charset="utf-8"><title>Pipeline comparison</title><style>body{font:14px/1.7 system-ui;margin:25px}td,th{border:1px solid #aaa;padding:9px;vertical-align:top}table{border-collapse:collapse}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style><h1>Pipeline comparison</h1><p>'+esc(' '.join(value['notes']))+'</p>'
    for group in value['summary']:page+='<h2>'+esc(group['pipeline'])+'</h2><pre>'+esc(json.dumps(group,ensure_ascii=False,indent=2))+'</pre>'
    page+='<table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in fields)+'</tr>'
    for row in records:page+='<tr>'+''.join('<td>'+esc(row.get(k))+'</td>' for k in fields)+'</tr>'
    write_bytes(folder/'pipelines.html',(page+'</table></html>').encode('utf-8'))
    return value

def run_pipelines(project,engines,folder,repeats=3,labels=None,control=None,emit=lambda v:None):
    if project.data['adapter']=='brigand':raise PermissionError('Pipeline benchmark is restricted to independent generic projects')
    if not 1<=repeats<=3:raise ValueError('Choose 1–3 trials')
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True);records=[]
    requested=set(labels or RECIPES)
    for label in list(requested):
        if RECIPES[label][2]:requested.add(RECIPES[label][2])
    selected=[label for label in RECIPES if label in requested]
    common=project.data
    for trial in range(1,repeats+1):
        for label in selected:
            if control and control.stop.is_set():return export_comparison(records,folder)
            directory=folder/f'trial-{trial}'/label;candidate=build(project,engines,label,directory)
            signature=digest({'base':project.fingerprint(),'engines':engines,'label':label,'trial':trial})
            record_path=directory/'run-record.json'
            if record_path.exists():
                record=json.loads(record_path.read_text(encoding='utf-8'))
                if record['condition_signature']!=signature:raise ValueError('Saved benchmark conditions changed; use a new folder')
                if record['status'] in {'completed','exported_not_run'}:
                    records.append(record);continue
            if candidate.path.exists():candidate=Project.load(candidate.path)
            else:candidate.save()
            write_json(directory/'conditions.json',{'condition_signature':signature,'settings':candidate.data,'capabilities':profile(candidate.data['engine'])})
            kind,mode,origin,review=RECIPES[label]
            record={'pipeline':label,'trial':trial,'project':str(candidate.path),'condition_signature':signature,
                    'external_items_sent':0,'api_cost':0,'major_semantic_errors':None,'minor_semantic_errors':None,
                    'naturalness':None,'reviewer_detection_rate':None,'repair_success_rate':None,'new_errors':None}
            origin_record=None;started=time.perf_counter();review_seconds=0;gpu_samples=[]
            if origin:
                source=Project.load(folder/f'trial-{trial}'/origin/'project.json')
                origin_record=json.loads((source.root/'run-record.json').read_text(encoding='utf-8'))
                if not (candidate.state/'studio.sqlite3').exists():import_results(candidate,source.state/'studio.sqlite3')
                record['translation_origin']=str(source.path);record['translations_regenerated']=False
                with StateLock(candidate.state):
                    store=Store(candidate.state)
                    try:
                        if review=='offline':
                            exported=export_request(candidate,store,directory/'codex-request.json')
                            record.update(status='exported_not_run',review_items=exported['items'],reason='External AI not authorized. Automatic Codex isolation is unverified.',translation_seconds=origin_record.get('translation_seconds'),review_seconds=None,total_seconds=None)
                        else:
                            clock=time.perf_counter()
                            with GPU() as gpu:review_online(candidate,store,store.rows(),emit,control=control)
                            gpu_samples=gpu.samples;review_seconds=time.perf_counter()-clock
                        rows=store.rows();metrics=store.metrics()
                    finally:store.close()
            else:
                if candidate.data['rag']['enabled']:KnowledgeBase(candidate).rebuild()
                run(candidate,control,emit)
                store=Store(candidate.state,read_only=True)
                try:rows=store.rows();metrics=store.metrics()
                finally:store.close()
            elapsed=time.perf_counter()-started
            if review!='offline':
                trans_seconds=origin_record['translation_seconds'] if origin_record else elapsed
                total=trans_seconds+review_seconds
                token=metrics.get('tokens_measured') or {}
                prior=(origin_record or {}).get('tokens_reported',{}) if review else {}
                token={key:token.get(key,0)+prior.get(key,0) for key in ['prompt_tokens','completion_tokens']}
                peak=metrics['telemetry'].get('vram_peak_mib')
                if gpu_samples:peak=max(s['used_mib'] for s in gpu_samples)
                try:
                    import psutil
                    ram=psutil.virtual_memory().used
                except ImportError:ram=None
                record.update(status='completed' if not control or not control.stop.is_set() else 'stopped',translation_seconds=trans_seconds,
                    review_seconds=review_seconds,total_seconds=total,source_items_per_second=len(rows)/total if total else None,
                    source_characters_per_second=sum(len(r['source']) for r in rows)/total if total else None,
                    translation_success_rate=sum(bool(r['translation']) for r in rows)/len(rows) if rows else None,
                    mechanical_pass_rate=sum(bool(r['translation']) and not blocking(validate(r,r['translation'],common)) for r in rows)/len(rows) if rows else None,
                    terminology_adherence=adherence(common,rows)['rate'],vram_peak_mib=peak,
                    ram_used_bytes=ram,
                    tokens_reported=token,prompt_tokens=token['prompt_tokens'],completion_tokens=token['completion_tokens'],metrics=metrics)
            write_json(directory/'rows.json',rows);write_json(record_path,record);records.append(record);export_comparison(records,folder)
    return export_comparison(records,folder)
