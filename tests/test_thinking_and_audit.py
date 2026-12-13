import json
from pathlib import Path
import pytest
from app.backends.http import TranslationBackend
from app.core.pipeline import run
from app.core.config import defaults
from app.storage.database import Store


def test_thinking_is_never_parsed_as_translation():
    backend=TranslationBackend(defaults()['engine'])
    assert backend.final_content('<think>not final JSON</think>{"ok":true}','separate reasoning')=='{"ok":true}'
    assert backend.last_diagnostics['thinking_present']
    with pytest.raises(ValueError,match='thinking'):
        backend.final_content('<think>unfinished')
    with pytest.raises(ValueError):
        backend.final_content('', '{"translations":[]}')


def test_truncated_response_still_records_usage_and_wire_data(project,monkeypatch):
    monkeypatch.setenv('DOSCOI_API_KEY','TEST_SECRET_NEVER_IN_AUDIT')
    project.data['engine'].update(backend='Ollama',endpoint='http://127.0.0.1:11434',retries=0)
    class Backend(TranslationBackend):
        def __init__(self,*args):
            super().__init__(*args)
            class Response:
                def __enter__(self):return self
                def __exit__(self,*args):pass
                def read(self,*args):
                    return json.dumps({'message':{'content':'{','thinking':'synthetic trace'},'done_reason':'length','prompt_eval_count':18,'eval_count':2048}).encode()
            class Opener:
                def open(self,request,timeout):
                    assert request.get_header('Authorization')=='Bearer TEST_SECRET_NEVER_IN_AUDIT'
                    assert json.loads(request.data)['think'] is False
                    return Response()
            self.http.opener=Opener()
    result=run(project,backend_factory=Backend)
    assert result['failed']==1 and result['tokens_measured']['completion_tokens']==2048
    manifests=list(project.state.glob('runs/*/manifest.json'))
    assert len(manifests)==1
    assert json.loads(manifests[0].read_text(encoding='utf-8'))['effective_settings']['validators']==project.data['validators']
    files=list(project.state.glob('runs/*/requests/*.json'))
    assert {p.name.split('.')[-2] for p in files}=={'prepared','request','response','result'}
    assert all('TEST_SECRET_NEVER_IN_AUDIT' not in p.read_text(encoding='utf-8') for p in files)
    db=Store(project.state)
    request=db.request_history(db.rows()[0]['id'])[0]
    assert request['status']=='FAILED' and request['diagnostics']['thinking_present']
    db.close()
