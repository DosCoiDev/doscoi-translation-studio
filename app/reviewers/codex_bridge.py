"""Fail-closed Codex integration. Local help inspection and offline data only.

No exec call or model invocation exists until read isolation has a verified contract.
"""
import os,subprocess,shutil
from pathlib import Path

REASON='OS-level file-read isolation is not verified. read-only prevents writes but does not restrict all reads. Use offline v3 JSON export/import.'

def native_cli():
    direct=shutil.which('codex.exe')
    if direct:return Path(direct)
    root=Path(os.environ.get('APPDATA',''))/'npm/node_modules/@openai/codex'
    candidate=root/'node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe'
    return candidate if candidate.is_file() else None

def inspect(executable=None):
    path=Path(executable) if executable else native_cli()
    result={'cli_found':bool(path and path.is_file()),'automatic_execution_enabled':False,'reason':REASON,
            'auth_status':'not checked; no authentication file read','remaining_quota':None,'quota_display':'N/A',
            'external_calls':0,'usage_notice':'A real Codex review may consume account quota; this inspection makes no review call.'}
    if not result['cli_found']:return result
    if path.suffix.lower()!='.exe':raise ValueError('Only an explicitly selected native executable is accepted for local inspection')
    # Static help/version commands only. No auth, project data, exec or inherited secrets.
    env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','PATHEXT'}}
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    records={}
    for name,args in [('version',['--version']),('help',['exec','--help'])]:
        proc=subprocess.run([str(path),*args],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=15,
                            env=env,creationflags=flags,shell=False)
        records[name]=proc.stdout[:32000]
        if proc.returncode:records[name+'_error']='Local help command failed; no review started'
    result.update(executable=str(path),**records)
    result['official_interface_flags']={flag:flag in records.get('help','') for flag in ['--output-schema','--output-last-message','--ephemeral','--ignore-user-config','--sandbox']}
    return result

def start(*args,**kwargs):raise PermissionError(REASON)
