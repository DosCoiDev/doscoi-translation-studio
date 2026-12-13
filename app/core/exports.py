from __future__ import annotations
import csv
import html
import io
import json
from pathlib import Path
import uuid

from app.adapters.files import adapter_for,source_files
from app.core.config import canonical,digest,write_json,write_bytes
from app.core.terminology import lookup
from app.storage.database import Store
from app.validators.engine import validate,blocking
from app.vendor.brigand.local_runtime import StateLock

DRAFT_WARNING='この出力には未承認の翻訳や検証違反が含まれています。本番環境への適用は推奨されません。'
UNSAFE={'placeholders','tags','controls','escapes','output_format','json','protection','source_syntax','brigand','brigand_layout','type'}


def rows_for(project,store):
    fresh=adapter_for(project).extract(project)
    known={r['id']:r for r in store.rows()}
    result=[]
    for packet in fresh:
        row=known.get(packet['id'])
        if not row or row['source']!=packet['source'] or row['file_sha256']!=packet['file_sha256']:
            raise ValueError('Source changed or not prepared. Extract/import before exporting.')
        issues=validate(packet,row['translation'],project.data) if row['translation'] else []
        result.append({**row,'current_validation':issues,'source_sha256':digest(row['source']),
            'term_hits':lookup(project.data,row,row.get('references')),'history':store.history(row['id'])})
    return result


def protect_destination(project,base,targets):
    protected=set(source_files(project))|{project.path}
    protected|={project.resolve(d['path']) for d in project.data['rag']['documents']}
    if any(base==p.parent for p in protected if p is not None):
        raise ValueError('Output base must be separate from a source/reference/project folder; refusing to overwrite inputs')
    for target in targets:
        target=target.resolve()
        if target in protected or target.is_relative_to(project.state) or not target.is_relative_to(base):
            raise ValueError('Export would overwrite a protected input/state/project')
        from app.core.destinations import guard_artifact
        guard_artifact(project,target)


def review_payload(project,rows):
    return {'protocol':'doscoi-review-export-v1','export_id':uuid.uuid4().hex,'project_id':project.data.get('project_id',''),
            'validation_fingerprint':project.validation_fingerprint(),'warning':'Mechanical validation does not certify semantic quality.',
            'rows':[{**{k:r.get(k) for k in ('id','source','source_sha256','translation','local_translation','model_output','suggestion',
                         'translation_model','review_model','state','translation_state','validation_state','semantic_state','approval_state','history')},
                     'issues':r['current_validation'],'references':r['references'],'term_hits':r['term_hits'],
                     'severity':max((i['severity'] for i in r['current_validation']),key=lambda s:{'INFO':0,'WARNING':1,'ERROR':2,'CRITICAL':3}[s],default='PASS'),
                     'suggested_translation':r['suggestion'],'review_comment':''} for r in rows]}


def write_review(folder,payload,prefix='review'):
    folder.mkdir(parents=True,exist_ok=True)
    write_json(folder/(prefix+'.json'),payload)
    fields=['id','source','translation','local_translation','model_output','issues','severity','suggested_translation','references',
            'term_hits','translation_model','review_model','translation_state','approval_state','validation_state','semantic_state','history','source_sha256']
    stream=io.StringIO(newline='');writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
    def cell(value):
        text=json.dumps(value,ensure_ascii=False) if isinstance(value,(dict,list)) else str(value or '')
        return "'"+text if text.startswith(('=','+','-','@','\t','\r')) else text
    writer.writerows({key:cell(row.get(key)) for key in fields} for row in payload['rows'])
    write_bytes(folder/(prefix+'.csv'),stream.getvalue().encode('utf-8-sig'))
    esc=lambda value:html.escape(str(value))
    page='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>DosCoi Review</title><style>body{font:15px/1.6 system-ui;background:#121720;color:#e5edf4;margin:25px}article{border:1px solid #35485f;padding:18px;margin:18px 0}section{display:grid;grid-template-columns:1fr 1fr;gap:18px}pre{white-space:pre-wrap;overflow-wrap:anywhere}summary{color:#79d9c4;cursor:pointer}</style><h1>DosCoi · Review Export</h1>'''
    page+='<p>'+esc(payload.get('warning',''))+'</p>'
    for row in payload['rows']:
        page+='<article><h2>'+esc(row['id'])+' · '+esc(row['severity'])+'</h2><section><pre>'+esc(row['source'])+'</pre><pre>'+esc(row['translation'])+'</pre></section>'
        for key in fields[3:]:
            value=row.get(key)
            page+='<details><summary>'+esc(key)+'</summary><pre>'+esc(json.dumps(value,ensure_ascii=False,indent=2) if isinstance(value,(dict,list)) else value)+'</pre></details>'
        page+='</article>'
    write_bytes(folder/(prefix+'.html'),(page+'</html>').encode('utf-8'))
    return [str(folder/(prefix+'.'+suffix)) for suffix in ('json','csv','html')]


def export_results(project,mode='validated',confirm_draft=False,destination=None):
    if mode not in {'validated','draft','review'}:raise ValueError('Unknown export mode')
    if mode=='draft' and not confirm_draft:raise PermissionError(DRAFT_WARNING+' 明示確認が必要です。')
    base=Path(destination).resolve() if destination else project.resolve(project.data['output_folder'])
    with StateLock(project.state):
        store=Store(project.state)
        try:
            from app.core.revalidation import claim_state,adopt_legacy
            claim_state(project,store)
            adopt_legacy(project,store)
            fingerprint=store.db.execute("SELECT value FROM meta WHERE key='project_fingerprint'").fetchone()
            if mode=='validated' and (not fingerprint or fingerprint[0]!=project.fingerprint()):
                raise ValueError('Generation context changed. Prepare/revalidate before validated export.')
            rows=rows_for(project,store)
            folder=base/({'validated':'validated','draft':'DRAFT','review':'reviews'}[mode])
            report_folder=base/'reports'
            review=review_payload(project,rows)
            if mode=='draft':review['warning']=DRAFT_WARNING
            targets=[folder/(prefix+suffix) for prefix in ('review','DRAFT-review') for suffix in ('.json','.csv','.html')]
            protect_destination(project,base,targets+[report_folder/(mode+'_validation_report.json')])
            if mode=='review':
                files=write_review(folder,review)
                with store.transaction():store.db.execute('INSERT INTO review_exports VALUES (?,?,?)',(review['export_id'],canonical(review),'pending'))
                return {'mode':mode,'files':files,'total':len(rows),'export_id':review['export_id'],'approved_changed':False}
            allowed={}
            for row in rows:
                if mode=='validated':
                    state_ok=row['state'] in {'PASSED','APPROVED'}
                    if project.data['adapter']=='brigand':state_ok=row['state']=='APPROVED'
                    if state_ok and row.get('validation_state')!='UNCHECKED' and row['translation'] and not blocking(row['current_validation']) and row.get('semantic_state') not in {'REVISE','HUMAN_REVIEW_REQUIRED','FAILED'}:
                        allowed[row['id']]=row['translation']
                elif row['translation']:allowed[row['id']]=row['translation']
            if mode=='validated' and not allowed:raise ValueError('No validated translations available to export')
            unsafe=mode=='draft' and (project.data['adapter']=='brigand' or any(i['severity'] in {'ERROR','CRITICAL'} and i['rule'] in UNSAFE for r in rows for i in r['current_validation']))
            files=[]
            if not unsafe:
                groups={}
                for row in rows:groups.setdefault(Path(row['path']),[]).append(row)
                prepared=[]
                for source,group in groups.items():
                    name=source.name
                    if sum(p.name.casefold()==name.casefold() for p in groups)>1:name=source.stem+'-'+digest(str(source))[:8]+source.suffix
                    target=folder/name
                    protect_destination(project,base,[target])
                    try:raw=adapter_for(project).render(source,group,allowed)
                    except (ValueError,UnicodeError):
                        if mode!='draft':raise
                        unsafe=True;prepared=[];break
                    prepared.append((target,raw))
                if not unsafe:
                    folder.mkdir(parents=True,exist_ok=True)
                    for target,raw in prepared:
                        write_bytes(target,raw)
                        files.append(str(target))
            if mode=='draft':files+=write_review(folder,review,'DRAFT-review')
            report={'mode':mode,'warning':DRAFT_WARNING if mode=='draft' else review['warning'],
                    'translated':len(allowed),'total':len(rows),'unresolved_preserved_as_source':len(rows)-len(allowed),
                    'native_format_written':not unsafe,'fallback_to_review':unsafe,'approved_changed':False,
                    'validation_fingerprint':project.validation_fingerprint(),
                    'rows':[{k:r.get(k) for k in ('id','source','translation','current_validation','state','approval_state','semantic_state')} for r in rows]}
            path=report_folder/(mode+'_validation_report.json');protect_destination(project,base,[path]);write_json(path,report)
            return {**{k:v for k,v in report.items() if k!='rows'},'files':files+[str(path)]}
        finally:store.close()


def import_review(project,payload):
    if payload.get('protocol')!='doscoi-review-export-v1':raise ValueError('Unknown review export protocol')
    with StateLock(project.state):
        store=Store(project.state)
        try:
            from app.core.revalidation import claim_state
            claim_state(project,store)
            rows_for(project,store)
            record=store.db.execute('SELECT * FROM review_exports WHERE export_id=?',(payload.get('export_id'),)).fetchone()
            if not record or record['status']!='pending':raise ValueError('Unknown or consumed review export')
            original=json.loads(record['payload']);expected={r['id']:r for r in original['rows']}
            if payload.get('project_id')!=original['project_id'] or payload.get('validation_fingerprint')!=original['validation_fingerprint']:raise ValueError('Review project/settings mismatch')
            rows=payload.get('rows',[])
            if len(rows)!=len(expected) or {r['id'] for r in rows}!=set(expected):raise ValueError('Review IDs differ')
            prepared=[]
            for row in rows:
                old=expected[row['id']];current=store.get(row['id'])
                if current['translation']!=old['translation'] or row.get('source_sha256')!=digest(current['source']) or row.get('source')!=current['source'] or row.get('translation')!=current['translation']:
                    raise ValueError('Stale or mismatched review source/translation')
                if row.get('approval_state')!=old.get('approval_state'):raise ValueError('Review file cannot change approval status')
                suggestion=row.get('suggested_translation','')
                if not isinstance(suggestion,str):raise ValueError('Suggestion must be text')
                if suggestion and suggestion!=current['translation']:
                    prepared.append((current,suggestion,validate(current,suggestion,project.data),row.get('review_comment','')))
            with store.transaction():
                for row,suggestion,issues,comment in prepared:
                    store.update(row['id'],event='review_file_suggestion_revalidated',suggestion=suggestion,semantic_state='HUMAN_REVIEW_REQUIRED',
                        state='REVIEW_REQUIRED',reason=canonical({'comment':comment,'suggestion_validation':issues}),review_model='manual file import')
                store.db.execute("UPDATE review_exports SET status='imported' WHERE export_id=?",(payload['export_id'],))
            return {'suggestions':len(prepared),'approved_changed':False,'revalidated':True}
        finally:store.close()
