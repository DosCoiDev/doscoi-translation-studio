"""Atomic source-bound import for validation-only and review-only workflows."""
import hashlib
from pathlib import Path
from app.core.config import write_json
from app.adapters.files import adapter_for
from app.storage.database import Store
from app.core.revalidation import claim_state,apply
from app.vendor.brigand.local_runtime import StateLock
def export_template(project,path):
    rows=adapter_for(project).extract(project)
    packet={'protocol':'doscoi-existing-translations-v1','project_id':project.data['project_id'],
      'items':[{'id':r['id'],'source':r['source'],'source_sha256':hashlib.sha256(r['source'].encode()).hexdigest(),
       'file_sha256':r['file_sha256'],'translation':''} for r in rows]}
    target=Path(path).resolve()
    protected={project.path}|{Path(r['path']).resolve() for r in rows}|{project.resolve(d['path']) for d in project.data['rag']['documents']}
    if target in protected or target.is_relative_to(project.state):raise ValueError('Template cannot overwrite inputs, project or state')
    write_json(target,packet);return packet
def import_translations(project,payload):
    if set(payload)!={'protocol','project_id','items'} or payload['protocol']!='doscoi-existing-translations-v1' or payload['project_id']!=project.data['project_id']:
        raise ValueError('Existing translation project/protocol mismatch')
    rows=adapter_for(project).extract(project);known={r['id']:r for r in rows};prepared=[];seen=set()
    for item in payload['items']:
        if set(item)!={'id','source','source_sha256','file_sha256','translation'}:raise ValueError('Invalid existing translation shape')
        ident=item['id'];row=known.get(ident)
        if not row or ident in seen or item['source']!=row['source'] or item['source_sha256']!=hashlib.sha256(row['source'].encode()).hexdigest() or item['file_sha256']!=row['file_sha256']:
            raise ValueError('Existing translation source/ID/hash mismatch')
        if not isinstance(item['translation'],str) or not item['translation'].strip():raise ValueError('Existing translation must be nonempty text')
        prepared.append((row,item['translation']));seen.add(ident)
    if seen!=set(known):raise ValueError('Complete source coverage required')
    with StateLock(project.state):
        db=Store(project.state)
        try:
            claim_state(project,db)
            with db.transaction():
                db.prepare(rows,project.fingerprint())
                for row,text in prepared:
                    db.update(row['id'],event='existing_translation_import',translation=text,local_translation=text,
                     translation_state='IMPORTED',translation_model='user-supplied existing translation',state='REVIEW_REQUIRED',
                     approval_state='UNAPPROVED',semantic_state='UNREVIEWED',suggestion='')
                result=apply(project,db)
            return {**result,'imported':len(prepared),'llm_calls':0,'human_approved':0}
        finally:db.close()
