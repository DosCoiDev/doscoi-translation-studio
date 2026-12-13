"""Offline revalidation never constructs a translation or reviewer backend."""
import json
from pathlib import Path
from app.adapters.files import adapter_for
from app.core.config import Project,canonical,digest,file_digest
from app.core.terminology import lookup
from app.validators.engine import validate,blocking
from app.storage.database import Store
from app.vendor.brigand.local_runtime import StateLock


def claim_state(project,store):
    ident=project.data.get('project_id','')
    owner=store.meta('owner_project_id',None)
    if owner is not None and owner!=ident:raise ValueError('State folder belongs to another project')
    if owner is None and ident:
        if store.rows():raise ValueError('Existing legacy state cannot be adopted by a new project; import results into an independent folder')
        store.set_meta('owner_project_id',ident)
    store.set_meta('risk_settings',{key:project.data[key] for key in ['reviewer','rag','terminology','glossary','instructions']})


def legacy_hash(raw,root):
    value=json.loads(json.dumps(raw))
    for key in ('name','ui_language','output_folder','state_folder','permissions'):value.pop(key,None)
    if value['reviewer']['backend'] in {'disabled','manual','Codex CLI (JSON)'}:value['reviewer']['engine']={}
    for doc in value['rag']['documents']:
        if doc.get('enabled',True):doc['content_sha256']=file_digest((root/doc['path']).resolve())
    return digest({'version':'doscoi-core-v3-bound-source-gaps','project':value})


def adopt_legacy(project,store):
    """Only retain a legacy generation after verifying its immutable manifest and inputs."""
    previous=store.db.execute("SELECT value FROM meta WHERE key='project_fingerprint'").fetchone()
    current=project.fingerprint()
    if not previous or previous[0]==current:return False
    for path in sorted(project.state.glob('runs/*/manifest.json'),reverse=True):
        manifest=json.loads(path.read_text(encoding='utf-8'))
        if manifest.get('project_fingerprint')!=previous[0]:continue
        raw=manifest.get('effective_settings',{})
        try:
            legacy=Project(raw,manifest.get('project_file') or project.path)
            if legacy_hash(raw,legacy.root)!=previous[0] or legacy.fingerprint()!=current:continue
            fresh={r['id']:r for r in adapter_for(project).extract(project)}
            if any(r['id'] not in fresh or r['source']!=fresh[r['id']]['source'] or r['file_sha256']!=fresh[r['id']]['file_sha256'] for r in store.rows()):continue
        except (ValueError,OSError,KeyError):continue
        with store.transaction():
            for row in store.rows():
                packet=json.loads(store.db.execute('SELECT packet FROM units WHERE id=?',(row['id'],)).fetchone()[0])
                store._history(row['id'],'legacy_generation_context_verified',row)
                store.db.execute('UPDATE units SET fingerprint=? WHERE id=?',(digest([current,packet]),row['id']))
            aliases=store.meta('attempt_fingerprint_aliases',[])
            store.set_meta('attempt_fingerprint_aliases',list(set(aliases+[previous[0]])))
            store.db.execute("UPDATE meta SET value=? WHERE key='project_fingerprint'",(current,))
        return True
    return False


def apply(project,store,mode='all',ids=None):
    chosen=set(ids or [])
    if mode not in {'all','violations','selected'}:raise ValueError('Unknown revalidation scope')
    rows=store.rows()
    fresh={r['id']:r for r in adapter_for(project).extract(project)}
    if any(r['id'] not in fresh or r['source']!=fresh[r['id']]['source'] or r['file_sha256']!=fresh[r['id']]['file_sha256'] for r in rows):
        raise ValueError('Source changed; extract/prepare before revalidation')
    results=[]
    for row in rows:
        if not row['translation']:continue
        if mode=='selected' and row['id'] not in chosen:continue
        if mode=='violations' and not row['issues']:continue
        issues=validate(row,row['translation'],project.data)
        from app.validators.engine import validation_state
        mechanical=validation_state(project.data,issues)
        semantic=row.get('semantic_state','UNREVIEWED')
        approved=row.get('approval_state','UNAPPROVED')=='APPROVED' or row['state']=='APPROVED'
        if blocking(issues):state='REVIEW_REQUIRED';approved=False
        elif approved:state='APPROVED'
        elif semantic in {'REVISE','HUMAN_REVIEW_REQUIRED','FAILED'}:state='REVIEW_REQUIRED'
        else:state='PASSED'
        store.update(row['id'],event='offline_revalidation',issues=issues,state=state,validation_state=mechanical,
            validation_fingerprint=project.validation_fingerprint(),approval_state='APPROVED' if approved else 'UNAPPROVED',
            term_hits=lookup(project.data,row,row.get('references')))
        results.append({'id':row['id'],'before_issues':row['issues'],'after_issues':issues,'validation_state':mechanical})
    store.set_meta('current_validation_fingerprint',project.validation_fingerprint())
    return {'revalidated':len(results),'llm_calls':0,'results':results,'metrics':store.metrics()}


def revalidate(project,mode='all',ids=None):
    project.validate()
    with StateLock(project.state):
        store=Store(project.state)
        try:
            claim_state(project,store)
            adopt_legacy(project,store)
            return apply(project,store,mode,ids)
        finally:store.close()


def import_results(project,path):
    """Explicit source/hash-bound import into an independent project, without generation."""
    old=Store(Path(path).parent,read_only=True)
    try:
        rows=old.rows();history={r['id']:old.history(r['id']) for r in rows}
        for row in rows:
            if row.get('model_output'):continue
            for request in reversed(old.request_history(row['id'])):
                path=Path(request['audit_path']+'.response.json')
                if path.exists():
                    response=json.loads(path.read_text(encoding='utf-8'))
                    row['model_output']=response.get('body',{}).get('message',{}).get('content','')
                    if row['model_output']:break
    finally:old.close()
    fresh={r['id']:r for r in adapter_for(project).extract(project)}
    eligible=[r for r in rows if r['id'] in fresh and r['source']==fresh[r['id']]['source'] and r['file_sha256']==fresh[r['id']]['file_sha256']]
    if not eligible:raise ValueError('No source/hash-matching translations to import')
    with StateLock(project.state):
        store=Store(project.state)
        try:
            claim_state(project,store)
            store.prepare(list(fresh.values()),project.fingerprint())
            with store.transaction():
                for row in eligible:
                    store._history(row['id'],'imported_original_history',{'origin':str(path),'history':history[row['id']]})
                    store.update(row['id'],event='source_bound_import',translation=row['translation'],local_translation=row['local_translation'],
                        suggestion=row['suggestion'],references=row['references'],state='REVIEW_REQUIRED',approval_state='UNAPPROVED',
                        review_model=row.get('review_model',''),semantic_state=row.get('semantic_state','UNREVIEWED'),reason=row.get('reason',''),
                        translation_model=row.get('translation_model','') or 'legacy recorded model',model_output=row.get('model_output',''))
                result=apply(project,store)
            return {'imported':len(eligible),'llm_calls':0,**result}
        finally:store.close()
