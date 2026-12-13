import json,copy
from pathlib import Path
import pytest
from app.core.pipeline import run
from app.core.config import Project
from app.benchmark import pipelines
from app.storage.database import Store

def test_repeated_pipeline_stats_and_offline_codex_reuse(project,fake_backend,tmp_path,monkeypatch):
    (project.root/'reference.txt').write_text('Crystals are stored in the western tower.',encoding='utf-8')
    project.data['rag']['documents']=[{'path':'reference.txt','enabled':True}]
    engines={'chat':project.data['engine']}
    monkeypatch.setattr(pipelines,'run',lambda p,c,e:run(p,c,e,backend_factory=fake_backend))
    folder=tmp_path/'bench'
    result=pipelines.run_pipelines(project,engines,folder,3,['F1','F5'])
    assert fake_backend.calls==3
    assert [r['status'] for r in result['runs']].count('completed')==3
    assert [r['status'] for r in result['runs']].count('exported_not_run')==3
    for trial in range(1,4):
        one=Project.load(folder/f'trial-{trial}/F1/project.json');five=Project.load(folder/f'trial-{trial}/F5/project.json')
        d1=Store(one.state);d5=Store(five.state)
        assert d1.rows()[0]['translation']==d5.rows()[0]['translation']
        assert d5.metrics()['approved']==0 and d5.metrics()['request_seconds_measured']==0
        assert d1.rows()[0]['id']==d5.rows()[0]['id']
        d1.close();d5.close()
        req=json.loads((five.root/'codex-request.json').read_text(encoding='utf-8'))
        assert req['protocol']=='doscoi-review-v3' and req['project_id']==five.data['project_id']
    assert result['summary'][0]['statistics']['total_seconds']['n']==3
    assert result['summary'][0]['statistics']['major_semantic_errors']['n']==0
    assert all((folder/('pipelines.'+ext)).exists() for ext in ['json','csv','html'])
    pipelines.run_pipelines(project,engines,folder,3,['F1','F5'])
    assert fake_backend.calls==3 # complete trials resume without any generation/review

def test_changed_benchmark_conditions_cannot_silently_resume(project,fake_backend,tmp_path,monkeypatch):
    (project.root/'reference.txt').write_text('Crystals are stored in the western tower.',encoding='utf-8')
    project.data['rag']['documents']=[{'path':'reference.txt','enabled':True}]
    monkeypatch.setattr(pipelines,'run',lambda p,c,e:run(p,c,e,backend_factory=fake_backend))
    folder=tmp_path/'bench';engines={'chat':copy.deepcopy(project.data['engine'])}
    pipelines.run_pipelines(project,engines,folder,1,['F1'])
    engines['chat']['temperature']=.5
    with pytest.raises(ValueError,match='conditions changed'):pipelines.run_pipelines(project,engines,folder,1,['F1'])

def test_statistics_do_not_turn_unknowns_into_zero():
    result=pipelines.statistics_for([1,2,3,None])
    assert result['mean']==2 and result['median']==2 and result['stdev_sample']==1 and result['n']==3
    assert pipelines.statistics_for([None])['mean'] is None

def test_generic_unit_swaps_are_not_hidden_by_equal_digit_multisets():
    from app.validators.quantity_support import errors
    assert errors('Use 8 meters of wire.','8センチメートルの針金を使う。')
    assert errors('Add 2 liters for 3 kilograms.','3リットルを2キログラムに加える。')
    assert not errors('Use 8 meters of wire.','8メートルの針金を使う。')

def test_final_dataset_is_frozen_and_not_a_translation_input_by_default():
    root=Path(__file__).parents[1]/'examples/quality/v1'
    manifest=json.loads((root/'manifest.json').read_text(encoding='utf-8'))
    import hashlib
    for name,expected in manifest['files'].items():assert hashlib.sha256((root/name).read_bytes()).hexdigest()==expected
    dev=json.loads((root/'development/source.json').read_text(encoding='utf-8'))
    final=json.loads((root/'final/source.json').read_text(encoding='utf-8'))
    assert len(dev)==26 and len(final)==52 and not ({r['text'] for r in dev}&{r['text'] for r in final})
    assert all(set(r)=={'id','text'} for r in dev+final)

def test_evaluation_only_assets_cannot_leak_via_folder_or_rag(project):
    from app.adapters.files import source_files
    from app.rag.knowledge import KnowledgeBase
    path=project.root/'evaluation-only-references.json';path.write_text('[{"reference":"must not be sent"}]',encoding='utf-8')
    project.data['input_folder']=str(project.root)
    assert path not in source_files(project)
    project.data['inputs']=[str(path)]
    with pytest.raises(ValueError,match='Evaluation-only'):source_files(project)
    project.data['inputs']=['source.json'];project.data['rag']['documents']=[{'path':str(path),'enabled':True}]
    with pytest.raises(ValueError,match='Evaluation-only'):KnowledgeBase(project).rebuild()
