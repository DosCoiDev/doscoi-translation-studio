import os,json,inspect,time
from pathlib import Path
import pytest
RECORDS={}
def pytest_configure(config):config.addinivalue_line('markers','conformance(test_id, mode): Executed middleware conformance evidence')
@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item,call):
    outcome=yield;report=outcome.get_result();marker=item.get_closest_marker('conformance')
    if not marker:return
    ident=marker.args[0]+('['+item.callspec.id+']' if hasattr(item,'callspec') else '')
    rec=RECORDS.setdefault(ident,{'test_id':ident,'mode':marker.args[1],'purpose':inspect.getdoc(item.obj) or item.name,
     'procedure':'Execute '+item.nodeid,'expected':'All source-bound assertions in this test must hold',
     'evidence':item.nodeid,'status':'BLOCKED','actual':'Not completed','remaining':None,'duration_seconds':0})
    rec['duration_seconds']+=report.duration
    if report.failed:rec.update(status='FAIL',actual=str(report.longrepr),remaining='Failed assertion or setup error')
    elif report.skipped:rec.update(status='BLOCKED',actual=str(report.longrepr),remaining='Not executed; excluded from PASS')
    elif report.when=='call':rec.update(status='PASS',actual='All assertions passed')
def pytest_sessionfinish(session,exitstatus):
    path=os.environ.get('DOSCOI_CONFORMANCE_REPORT')
    if path:
        target=Path(path);target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(json.dumps({'suite':'Middleware Conformance 0.1.4','exit_status':exitstatus,'cases':list(RECORDS.values())},ensure_ascii=False,indent=2),encoding='utf-8')
