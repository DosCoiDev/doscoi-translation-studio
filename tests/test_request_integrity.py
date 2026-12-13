import copy
import json
import threading
import time
from pathlib import Path

import pytest
from app.core.config import Project,defaults,digest,write_json
from app.core.pipeline import run
from app.core.protocol import request_for,protect,restore
from app.backends.http import decode_translations,TranslationBackend
from app.storage.database import Store
from app.adapters.files import adapter_for
from app.core.glossary import load_tsv


def reply(packet,text_for):
    return json.dumps({'request_id':packet['request_id'],'translations':[
        {'id':r['id'],'source_sha256':r['source_sha256'],'translation':text_for(r)} for r in reversed(packet['units'])]})


def test_out_of_order_parallel_batches_remain_source_bound(project):
    write_json(project.root/'source.json',{f'k{i}':f'Entry {i} {{name}}' for i in range(12)})
    project.data['engine'].update(batch_size=2,concurrency=8)
    instances=[]
    class Backend:
        def __init__(self,*args):
            instances.append(self)
        def complete(self,messages,schema):
            packet=json.loads(messages[1]['content'].split('\n')[-1])
            first=int(packet['units'][0]['source'].split()[1])
            time.sleep((12-first)*.004)
            return reply(packet,lambda r:r['source'].replace('Entry','項目')),{'prompt_tokens':20,'completion_tokens':10}
    metrics=run(project,backend_factory=Backend)
    assert metrics['passed']==12 and len(instances)==6
    db=Store(project.state)
    for row in db.rows():
        assert row['translation']==row['source'].replace('Entry','項目')
        records=db.request_history(row['id'])
        assert len(records)==1 and records[0]['status']=='DECODED'
        assert records[0]['source_hashes'][row['id']]==digest(row['source'])
    assert db.db.execute('SELECT COUNT(DISTINCT request_id) FROM requests').fetchone()[0]==6
    db.close()


def test_request_and_source_hash_mismatch_rejected(project):
    row=adapter_for(project).extract(project)[0]
    request=request_for(project,[row],{row['id']:[]})
    packet=json.loads(request['messages'][1]['content'].split('\n')[-1])
    response=json.loads(reply(packet,lambda r:r['source']))
    response['request_id']='a-different-request'
    with pytest.raises(ValueError,match='request_id'):
        decode_translations(json.dumps(response),[row],request['request_id'],request['source_sha256'])
    response['request_id']=request['request_id']
    response['translations'][0]['source_sha256']='wrong-source'
    with pytest.raises(ValueError,match='source hash'):
        decode_translations(json.dumps(response),[row],request['request_id'],request['source_sha256'])


def test_neighbors_are_opt_in_and_references_not_targets(project):
    row={'id':'target','source':'Translate this sentence.','context_before':['NEIGHBOR SHOULD NOT BE SENT'],'context_after':['OTHER NEIGHBOR']}
    request=request_for(project,[row],{'target':[{'text':'REFERENCE_ONLY'}]})
    assert 'NEIGHBOR SHOULD NOT BE SENT' not in json.dumps(request['messages'])
    assert 'reference_data_not_translation_targets' in request['messages'][1]['content']
    project.data['engine']['include_neighbors']=True
    assert 'NEIGHBOR SHOULD NOT BE SENT' in json.dumps(request_for(project,[row],{'target':[]})['messages'])


def test_protection_roundtrip_does_not_guess_or_accept_foreign_markers():
    source='<b>Keep {name}</b>\\nLevel >= 2000'
    text,masks=protect(source)
    assert restore(text.replace('Keep','保持'),masks)==source.replace('Keep','保持')
    with pytest.raises(ValueError):
        restore(text+'__DC_ffffffff_99__',masks)
    with pytest.raises(ValueError):
        restore(text+next(iter(masks)),masks)
    with pytest.raises(ValueError):
        restore('構文を紛失',masks)


def test_literal_escape_is_owned_by_python_not_model(project):
    row={'id':'escape','source':'Signal lost.\\nAwait orders.'}
    request=request_for(project,[row],{'escape':[]})
    reply={'request_id':request['request_id'],'translations':[{'id':'escape','source_sha256':digest(row['source']),
        'translation':{'text_0':'信号喪失。','text_1':'命令を待て。'}}]}
    decoded=decode_translations(json.dumps(reply),[row],request['request_id'],request['source_sha256'],request['segment_layouts'])
    assert decoded['escape']=='信号喪失。\\n命令を待て。'
    assert '\n' not in decoded['escape']
    reply['translations'][0]['translation']['text_0']='勝手な改行\n'
    with pytest.raises(ValueError,match='gaps'):
        decode_translations(json.dumps(reply),[row],request['request_id'],request['source_sha256'],request['segment_layouts'])


def test_unchanged_seven_character_limit_requires_human_review(project,fake_backend):
    project.data['validators']['max_chars']=7
    project.data['validators']['enabled'].append('length')
    frozen=copy.deepcopy(project.data['validators'])
    result=run(project,backend_factory=fake_backend)
    assert project.data['validators']==frozen
    assert result['passed']==0 and result['review_required']==1 and fake_backend.calls==1
    assert result['progress_percent']==100 and result['validation_pass_percent']==0
    db=Store(project.state)
    row=db.rows()[0]
    assert len(row['translation'])>7 and {i['rule'] for i in row['issues']}=={'length'}
    db.close()


def test_sqlite_packet_cannot_override_database_id(project):
    from app.core.pipeline import prepare
    prepare(project)
    db=Store(project.state)
    row=db.rows()[0]
    packet=json.loads(db.db.execute('SELECT packet FROM units').fetchone()[0])
    packet['id']='foreign-id'
    db.db.execute('UPDATE units SET packet=?',(json.dumps(packet),))
    db.db.commit()
    with pytest.raises(ValueError,match='ID differs'):
        db.get(row['id'])
    db.close()


def test_txt_roundtrip_preserves_bom_empty_lines_and_all_line_endings(project):
    path=project.root/'source.txt'
    raw=b'\xef\xbb\xbfAlpha\r\n\r\nBeta\nGamma\rLast'
    path.write_bytes(raw)
    project.data['inputs']=['source.txt']
    adapter=adapter_for(project)
    rows=adapter.extract(project)
    assert [r['location'][0] for r in rows]==[0,2,3,4]
    assert adapter.render(path,rows,{})==raw
    translated=adapter.render(path,rows,{rows[0]['id']:'アルファ'})
    assert translated==b'\xef\xbb\xbf'+'アルファ'.encode()+b'\r\n\r\nBeta\nGamma\rLast'
    with pytest.raises(ValueError,match='physical newlines'):
        adapter.render(path,rows,{rows[0]['id']:'行1\n行2'})


def test_glossary_import_is_explicit_and_keeps_literal_terms(project,tmp_path):
    path=tmp_path/'glossary.txt'
    path.write_text('# comment\nstar\t星\nname\t名称\n',encoding='utf-8')
    assert load_tsv(path)=={'star':'星','name':'名称'}
    assert project.data['glossary']=={}
