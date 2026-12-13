"""Windowed entry point used by launch.ps1; reuses the existing GUI main."""
import argparse,json,os,sys,tempfile,traceback
from pathlib import Path

def atomic_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='.startup-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=True)
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)

def main(argv=None):
    parser=argparse.ArgumentParser();parser.add_argument('--ready-file',required=True);parser.add_argument('--error-file',required=True);parser.add_argument('--nonce',required=True);parser.add_argument('--project')
    args=parser.parse_args(argv)
    try:
        from app.gui.main import main as gui_main
        def ready():atomic_json(args.ready_file,{'nonce':args.nonce,'pid':os.getpid(),'executable':sys.executable,'cwd':str(Path.cwd())})
        return gui_main([args.project] if args.project else [],on_ready=ready)
    except Exception as error:
        # Private config/parser errors can contain private text or credentials.
        # Only record exception type and stack locations, not its arbitrary message.
        missing=isinstance(error,(ImportError,ModuleNotFoundError))
        help_text='Run Setup.bat again / Setup.batを再実行してください。' if missing else 'Check the selected project and startup log / プロジェクト設定と起動ログを確認してください。'
        frames=[{'file':Path(f.filename).name,'line':f.lineno,'function':f.name} for f in traceback.extract_tb(error.__traceback__)]
        atomic_json(args.error_file,{'type':type(error).__name__,'help':help_text,'frames':frames})
        return 1

if __name__=='__main__':raise SystemExit(main())
