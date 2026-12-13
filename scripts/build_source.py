"""Reviewed source-only export. Never package arbitrary project/private folders."""
from pathlib import Path
import argparse,hashlib,json,os,stat,zipfile
ROOT_FILES={'README.md','README.en.md','README.ja.md','.gitattributes','LICENSE','THIRD_PARTY_NOTICES.md','SECURITY.md','CONTRIBUTING.md','CHANGELOG.md','.gitignore','pyproject.toml','requirements.txt','requirements-dev.txt','requirements-bootstrap.txt','launch.ps1','Setup.bat','DosCoi Translation Studio.bat'}
TREES=['app','configs','presets','tests','LICENSES','.github','scripts','examples/demo','examples/middleware','examples/quality','examples/runtime']
DOCS={'ARCHITECTURE.md','EXTENDING.md','QUICK_START.md','QUICK_START.en.md','SECURITY_AND_FORMATS.md','DEPENDENCIES.md','dependencies.json','RELEASE_NOTES_0.2.0.md','RELEASE_NOTES_0.2.0.ja.md','RELEASE_VALIDATION.md'}
EXCLUDED={'.venv','private','Project','state','translated','__pycache__','.pytest_cache','.git'}
SUFFIXES={'.py','.json','.md','.txt','.tsv','.csv','.yaml','.yml','.svg','.ico','.png','.bat','.ps1','.toml',''}
def linked(path):
    info=path.lstat()
    return path.is_symlink() or bool(getattr(info,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0x400))
def selected(root):
    root=Path(root).resolve();paths={root/name for name in ROOT_FILES if (root/name).is_file()}
    paths.update(root/'docs'/name for name in DOCS if (root/'docs'/name).is_file())
    for tree in TREES+['docs/images']:
        folder=root/tree
        if not folder.is_dir() or linked(folder):continue
        for current,dirs,names in os.walk(folder,followlinks=False):
            dirs[:]=[d for d in dirs if d not in EXCLUDED and not linked(Path(current)/d)]
            for name in names:
                p=Path(current)/name
                allowed=p.suffix.lower() in SUFFIXES or name.upper().startswith(('LICENSE','COPYING','NOTICE','AUTHORS'))
                if not linked(p) and allowed and not name.startswith('.env'):paths.add(p)
    result={}
    for p in sorted(paths):
        if linked(p):raise ValueError('Refused linked export input')
        rel=p.relative_to(root).as_posix()
        if any(part in EXCLUDED for part in Path(rel).parts):raise ValueError('Excluded export input')
        if p.stat().st_size>12*1024*1024:raise ValueError('Unexpected oversized source file')
        result[rel]=p.read_bytes()
    return result
def build(root,destination):
    destination=Path(destination)
    if destination.exists():raise ValueError('Choose a new destination; existing archives are preserved')
    files=selected(root)
    manifest={name:hashlib.sha256(raw).hexdigest() for name,raw in files.items()}
    files['SOURCE_MANIFEST.json']=(json.dumps({'format':'source-only allowlist v1','files':manifest},ensure_ascii=True,indent=2)+'\n').encode()
    destination.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(destination,'x',zipfile.ZIP_DEFLATED) as archive:
        for name,raw in sorted(files.items()):archive.writestr('DosCoi-Translation-Studio/'+name,raw)
    return {'files':len(files),'sha256':hashlib.sha256(destination.read_bytes()).hexdigest(),'bytes':destination.stat().st_size}
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('destination',type=Path);args=parser.parse_args()
    print(json.dumps(build(Path(__file__).resolve().parents[1],args.destination),indent=2))
